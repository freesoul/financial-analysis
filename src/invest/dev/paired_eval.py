"""Frozen paired-issuer evaluation for AI routing / prompt changes (docs/ai_optimization.md §2.3).

Compares a *baseline* and a *candidate* run over the same frozen issuers and reports, per issuer and
in aggregate:

- p50/p95 issuer runtime (over issuers with a recorded runtime),
- total cost (EUR) and AI calls, and
- cost per accepted evidence item, and
- material findings detected / missed against **explicit stable labels**.

Ground-truth discipline
-----------------------
Material-finding labels come from a separate labels artifact supplied by the caller. They are never
derived from the baseline run: this module refuses a labels artifact whose declared source is the
baseline (or the candidate), and it refuses to compare a paired ticker that has no labels entry.
An explicit empty label list for a ticker is valid ("no material findings expected") and is distinguished
from a missing entry. Baseline-vs-candidate differences are reported as diagnostics only
(``candidate_regressions_vs_baseline`` / ``candidate_improvements_vs_baseline``); recall is always
measured against the labels, not against the baseline.

Measured vs synthetic discipline
--------------------------------
Every side must declare its kind explicitly — ``"measured"`` (values extracted from a frozen recorded
artifact) or ``"synthetic"`` (invented numbers, e.g. unit-test fixtures). The kind is never inferred:
a run manifest must declare it, and a frozen ``analyze`` report must be passed with an explicit kind
(the CLI ``--baseline-kind`` / ``--candidate-kind`` flags). Mixing kinds across sides is refused unless
``allow_mixed_kinds`` is passed, in which case the result is flagged
(``provenance.mixed_kinds``) and a warning is emitted. Synthetic results are flagged
(``provenance.any_synthetic``) and must not be presented as measured savings.

Inputs
------
Two input forms are accepted for each side:

1. A run manifest (schema ``paired_eval_run_v1``)::

       {"schema": "paired_eval_run_v1", "kind": "measured", "label": "terra-baseline",
        "config": {"provider": "openai", "model": "gpt-6.1-terra", "reasoning_effort": null},
        "runs": [{"ticker": "NFLX", "runtime_seconds": 42.0, "cost_eur": 0.31, "ai_calls": 17,
                   "accepted_evidence_count": 120, "collected_evidence_count": 144,
                   "material_finding_ids": ["NFLX-MAT-001"]}]}

   ``config`` routing, when present, is validated with the existing provider helpers
   (``resolve_ai_config`` / ``normalize_reasoning_effort`` / ``parse_ai_task_routes``) — the same
   routing resolution used by ``eval-role`` — but no dotenv is loaded and no live call is made.

2. A frozen ``analyze`` report (or a single-company cache document). Per-issuer values are extracted
   from documented fields only (see ``_extract_report_runs``); a whole-run duration/cost is attributed
   to an issuer only when the report contains exactly one issuer. Missing values stay missing
   (``None`` with coverage counts) and are never zero-filled. Red-flag findings count as detected only
   when their status is positive (``warning``/``serious``/``critical``/…): a ``clear`` or ``unknown``
   rule evaluation is not a detected material finding. Explicit ``material_finding_ids`` lists are
   authoritative regardless of status.

Labels artifact (schema ``paired_eval_labels_v1``)::

    {"schema": "paired_eval_labels_v1", "labels_source": "manual_review_of_filing_2026-12-20",
     "issuers": {"NFLX": [{"id": "NFLX-MAT-001", "title": "…", "match": ["ACC_ACCRUALS"]}]}}

A label is detected in a run when the label id or any of its ``match`` identifiers (finding id and/or
stable rule id) is present in the run's detected finding identifiers. ``match`` exists because volatile
finding ids (hash suffixes) are not stable identifiers across runs; rule ids are.

Percentiles use linear interpolation between closest ranks (the NumPy default method); ``n`` is always
reported alongside p50/p95.

Accepted-evidence discipline
----------------------------
The cost-per-accepted denominator uses **explicit accepted counts only**: a manifest
``accepted_evidence_count``/``accepted_count``, or a frozen report's explicit
``evaluation``/result-level ``accepted_evidence_count``/``accepted_count``. Collected registry
inventory — ``evidence_summary.total_records`` or ``len(results[].evidence)`` in a frozen report,
or a manifest ``collected_evidence_count``/``evidence_count`` — is exposed separately as
``collected_evidence_count``/``collected_evidence_inventory`` and is **never** substituted as
accepted evidence. When no explicit accepted count is recorded, accepted totals and
cost-per-accepted stay ``None`` with coverage counts and a warning; nothing is manufactured.

Live comparison is deliberately not executed here. ``build_live_comparison_hint`` only formats the
existing capped single-role command (``scripts/dev.py eval-role … --live``, at most one budget-capped
call per invocation via ``role_eval.run_role``). By default it only default-suggests a bounded
extraction/classification role (``classification_analyst``, see ``BOUNDED_LIVE_HINT_ROLES``); any
other role (e.g. broad company-research roles) is accepted only as the caller's explicit selection
and is flagged ``explicit_user_selected`` — never presented as a tool default. With no explicit role,
no hint is produced at all. This module makes no live calls and changes no default model.

CLI example (offline, zero AI spend)::

    python scripts/dev.py eval-paired \
        --baseline .cache/invest/dev/paired/baseline_nflx.json \
        --candidate .cache/invest/dev/paired/candidate_nflx.json \
        --labels .cache/invest/dev/paired/labels.json \
        --baseline-kind measured --candidate-kind measured \
        --live-role classification_analyst --live-report .cache/invest/dev/paired/candidate_nflx.json
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

LABELS_SCHEMA = "paired_eval_labels_v1"
RUN_SCHEMA = "paired_eval_run_v1"
RESULT_SCHEMA = "paired_eval_result_v1"

KINDS = ("measured", "synthetic")

# Bounded extraction/classification roles that live comparison may default-suggest. Only
# ``classification_analyst`` qualifies here: it is the bounded classification role rebuildable from a
# frozen report by ``eval-role``. Bounded extraction roles reached via captured prompt files (and all
# broad company-research roles) remain available only as explicit user selections, flagged as such.
BOUNDED_LIVE_HINT_ROLES = frozenset({"classification_analyst"})

_ID_RE = re.compile(r"^[A-Z0-9][A-Z0-9_-]{1,63}$")

# Red-flag statuses that mean the rule actually found something. ``clear``/``unknown``/
# ``not_applicable``/``informational`` findings are evaluations, not detections.
POSITIVE_FINDING_STATUSES = frozenset({"warning", "serious", "critical", "flagged", "present", "confirmed", "actionable", "material", "detected", "found", "positive"})

_FORBIDDEN_LABEL_SOURCES = frozenset(
    {
        "baseline",
        "candidate",
        "baseline_findings",
        "candidate_findings",
        "baseline_output",
        "candidate_output",
        "derived_from_baseline",
        "derived_from_candidate",
    }
)

_MANIFEST_RUN_FIELDS = frozenset(
    {
        "ticker",
        "runtime_seconds",
        "duration_seconds",
        "cost_eur",
        "estimated_cost_eur",
        "ai_calls",
        "calls",
        "accepted_evidence_count",
        "accepted_count",
        "collected_evidence_count",
        "evidence_count",
        "material_finding_ids",
        "finding_ids",
        "detected_finding_ids",
        "as_of",
    }
)
_MANIFEST_TOP_FIELDS = frozenset({"schema", "kind", "label", "config", "runs", "note", "as_of"})
_LABEL_FIELDS = frozenset({"id", "title", "description", "match", "matches", "rule_id", "finding_id"})
_CONFIG_FIELDS = frozenset({"provider", "model", "reasoning_effort", "task_routes"})


class PairedEvalError(ValueError):
    """Raised when paired-evaluation inputs are missing, inconsistent, or not comparable."""


@dataclass(frozen=True)
class MaterialLabel:
    """One explicit, stable material-finding label for one issuer."""

    issuer: str
    id: str
    matchers: tuple[str, ...]


@dataclass(frozen=True)
class LabelSet:
    """Validated labels artifact."""

    source: str
    by_ticker: dict[str, tuple[MaterialLabel, ...]]


@dataclass(frozen=True)
class RunRecord:
    """Per-issuer metrics extracted from one side of a paired comparison."""

    ticker: str
    runtime_seconds: float | None
    cost_eur: float | None
    ai_calls: int | None
    accepted_evidence_count: int | None
    collected_evidence_count: int | None
    finding_ids: frozenset[str]
    as_of: str | None
    field_sources: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class RunSide:
    """One validated side (baseline or candidate) of a paired comparison."""

    kind: str
    label: str | None
    config: dict[str, Any]
    source_schema: str
    runs: tuple[RunRecord, ...]

    @property
    def by_ticker(self) -> dict[str, RunRecord]:
        """Index runs by ticker (uniqueness is enforced at parse time)."""
        return {run.ticker: run for run in self.runs}


# ---------------------------------------------------------------------------
# Small validation helpers
# ---------------------------------------------------------------------------


def _norm_text(value: Any) -> str:
    return str(value).strip().upper() if value is not None else ""


def _validate_kind(value: Any, *, where: str) -> str:
    kind = str(value or "").strip().lower()
    if kind not in KINDS:
        raise PairedEvalError(f"{where}: kind must be explicitly 'measured' or 'synthetic' (got {value!r}); kind is never inferred")
    return kind


def _validate_number(value: Any, *, field: str, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PairedEvalError(f"{where}: {field} must be a number (got {type(value).__name__}: {value!r})")
    number = float(value)
    if not math.isfinite(number):
        raise PairedEvalError(f"{where}: {field} must be finite (got {value!r})")
    if number < 0:
        raise PairedEvalError(f"{where}: {field} must be >= 0 (got {value!r})")
    return number


def _validate_count(value: Any, *, field: str, where: str) -> int:
    if isinstance(value, bool):
        raise PairedEvalError(f"{where}: {field} must be a non-negative integer (got {value!r})")
    if isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            raise PairedEvalError(f"{where}: {field} must be a non-negative integer (got {value!r})")
        value = int(value)
    if not isinstance(value, int):
        raise PairedEvalError(f"{where}: {field} must be a non-negative integer (got {type(value).__name__}: {value!r})")
    if value < 0:
        raise PairedEvalError(f"{where}: {field} must be >= 0 (got {value!r})")
    return int(value)


def _validate_id(value: Any, *, field: str, where: str) -> str:
    identifier = _norm_text(value)
    if not _ID_RE.match(identifier):
        raise PairedEvalError(f"{where}: {field} {value!r} is not a stable identifier (expected [A-Z0-9][A-Z0-9_-]{{1,63}} after upper-casing)")
    return identifier


def _resolve_field(
    sources: list[tuple[str, Any]],
    *,
    validator: Any,
    field: str,
    where: str,
) -> tuple[Any | None, str | None]:
    """Return the first present field value (validated) and its source name.

    A present-but-invalid value is an error, never silently skipped in favour of a later source.
    """
    for source_name, value in sources:
        if value is not None:
            return validator(value, field=field, where=where), source_name
    return None, None


def _id_list(value: Any, *, field: str, where: str) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        raise PairedEvalError(f"{where}: {field} must be a list of identifiers (got {type(value).__name__})")
    return [_validate_id(item, field=field, where=where) for item in value]


def _round(value: float | None) -> float | None:
    return round(value, 6) if value is not None else None


# ---------------------------------------------------------------------------
# Percentiles
# ---------------------------------------------------------------------------


def percentile(values: list[float], p: float) -> float | None:
    """Percentile by linear interpolation between closest ranks (NumPy default); ``None`` if empty."""
    if not values:
        return None
    if not (0.0 <= p <= 100.0):
        raise PairedEvalError(f"percentile p must be within [0, 100] (got {p!r})")
    ordered = sorted(values)
    rank = (p / 100.0) * (len(ordered) - 1)
    low = math.floor(rank)
    high = math.ceil(rank)
    if low == high:
        return float(ordered[int(rank)])
    fraction = rank - low
    return float(ordered[low] + (ordered[high] - ordered[low]) * fraction)


def _percentile_summary(values: list[float]) -> dict[str, Any]:
    if not values:
        return {"p50": None, "p95": None, "n": 0, "min": None, "max": None, "mean": None}
    return {
        "p50": _round(percentile(values, 50)),
        "p95": _round(percentile(values, 95)),
        "n": len(values),
        "min": _round(min(values)),
        "max": _round(max(values)),
        "mean": _round(sum(values) / len(values)),
    }


# ---------------------------------------------------------------------------
# Labels
# ---------------------------------------------------------------------------


def parse_labels(data: Any) -> LabelSet:
    """Validate a labels artifact dict. Baseline-derived label sources are refused."""
    if not isinstance(data, dict):
        raise PairedEvalError(f"labels artifact must be a JSON object (got {type(data).__name__})")
    schema = data.get("schema")
    if schema is not None and schema != LABELS_SCHEMA:
        raise PairedEvalError(f"labels artifact: unsupported schema {schema!r} (expected {LABELS_SCHEMA!r})")
    source_raw = data.get("labels_source")
    if not isinstance(source_raw, str) or not source_raw.strip():
        raise PairedEvalError("labels artifact: 'labels_source' is required (declare how the material-finding labels were established)")
    source = source_raw.strip()
    normalized_source = source.lower().replace(" ", "_")
    if normalized_source in _FORBIDDEN_LABEL_SOURCES or normalized_source.startswith(("baseline:", "candidate:", "derived_from_baseline", "derived_from_candidate", "from_baseline", "from_candidate")):
        raise PairedEvalError(
            f"labels artifact: labels_source {source_raw!r} derives ground truth from a run side; material-finding labels must be established independently of the baseline/candidate"
        )
    issuers = data.get("issuers", data.get("labels"))
    if not isinstance(issuers, dict) or not issuers:
        raise PairedEvalError("labels artifact: 'issuers' must be a non-empty object mapping ticker -> label list (an empty list per ticker is allowed)")
    by_ticker: dict[str, tuple[MaterialLabel, ...]] = {}
    for raw_ticker, entries in issuers.items():
        ticker = _norm_text(raw_ticker)
        if not ticker:
            raise PairedEvalError("labels artifact: issuer keys must be non-empty tickers")
        if ticker in by_ticker:
            raise PairedEvalError(f"labels artifact: duplicate issuer {ticker!r} after normalisation")
        if not isinstance(entries, list):
            raise PairedEvalError(f"labels artifact: issuers[{raw_ticker!r}] must be a list (use [] for 'no material findings expected')")
        labels: list[MaterialLabel] = []
        seen: set[str] = set()
        for entry in entries:
            if isinstance(entry, str):
                entry = {"id": entry}
            if not isinstance(entry, dict):
                raise PairedEvalError(f"labels artifact: label entry for {ticker} must be an object or id string (got {type(entry).__name__})")
            unknown = set(entry) - _LABEL_FIELDS
            if unknown:
                raise PairedEvalError(f"labels artifact: label entry for {ticker} has unknown field(s) {sorted(unknown)}; allowed: {sorted(_LABEL_FIELDS)}")
            label_id = _validate_id(entry.get("id"), field="label id", where=f"labels artifact ({ticker})")
            if label_id in seen:
                raise PairedEvalError(f"labels artifact: duplicate label id {label_id!r} for {ticker}")
            seen.add(label_id)
            matchers: list[str] = [label_id]
            matchers.extend(_id_list(entry.get("match", entry.get("matches")), field="match", where=f"labels artifact ({ticker}:{label_id})"))
            if entry.get("rule_id") is not None:
                matchers.append(_validate_id(entry["rule_id"], field="rule_id", where=f"labels artifact ({ticker}:{label_id})"))
            if entry.get("finding_id") is not None:
                matchers.append(_validate_id(entry["finding_id"], field="finding_id", where=f"labels artifact ({ticker}:{label_id})"))
            labels.append(MaterialLabel(issuer=ticker, id=label_id, matchers=tuple(dict.fromkeys(matchers))))
        by_ticker[ticker] = tuple(labels)
    return LabelSet(source=source, by_ticker=by_ticker)


def load_labels(path: Path | str) -> LabelSet:
    """Load and validate a labels artifact from disk."""
    return parse_labels(_read_json(Path(path), where="labels artifact"))


# ---------------------------------------------------------------------------
# Run sides: manifests and frozen analyze reports
# ---------------------------------------------------------------------------


def _read_json(path: Path, *, where: str) -> Any:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise PairedEvalError(f"{where}: cannot read {path}: {exc}") from exc
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise PairedEvalError(f"{where}: invalid JSON in {path}: {exc}") from exc


def _resolve_routing(config: Any, *, where: str) -> dict[str, Any]:
    """Validate declared routing with the existing provider helpers (no dotenv, no live call)."""
    if config is None:
        return {}
    if not isinstance(config, dict):
        raise PairedEvalError(f"{where}: config must be an object with any of {sorted(_CONFIG_FIELDS)}")
    unknown = set(config) - _CONFIG_FIELDS
    if unknown:
        raise PairedEvalError(f"{where}: config has unknown field(s) {sorted(unknown)}; allowed: {sorted(_CONFIG_FIELDS)}")
    from ..ai.provider import normalize_reasoning_effort, parse_ai_task_routes, resolve_ai_config  # pylint: disable=import-outside-toplevel

    resolved: dict[str, Any] = {"provider": None, "model": None, "reasoning_effort": None, "task_routes": []}
    provider = config.get("provider")
    model = config.get("model")
    if provider is not None and (not isinstance(provider, str) or not provider.strip()):
        raise PairedEvalError(f"{where}: config.provider must be a non-empty string")
    if model is not None and (not isinstance(model, str) or not model.strip()):
        raise PairedEvalError(f"{where}: config.model must be a non-empty string")
    if provider is not None or model is not None:
        try:
            ai_config = resolve_ai_config(provider.strip() if isinstance(provider, str) else None, model=model.strip() if isinstance(model, str) else None)
        except ValueError as exc:
            raise PairedEvalError(f"{where}: invalid config routing: {exc}") from exc
        resolved["provider"] = ai_config.provider
        resolved["model"] = ai_config.model
    if "reasoning_effort" in config:
        try:
            resolved["reasoning_effort"] = normalize_reasoning_effort(config.get("reasoning_effort"), source="config.reasoning_effort")
        except ValueError as exc:
            raise PairedEvalError(f"{where}: invalid config routing: {exc}") from exc
    routes_raw = config.get("task_routes")
    if routes_raw is not None:
        if isinstance(routes_raw, dict):
            routes_raw = json.dumps(routes_raw)
        if not isinstance(routes_raw, str):
            raise PairedEvalError(f"{where}: config.task_routes must be a JSON string or object")
        try:
            resolved["task_routes"] = sorted(parse_ai_task_routes(routes_raw))
        except ValueError as exc:
            raise PairedEvalError(f"{where}: invalid config routing: {exc}") from exc
    return resolved


def _aliased(run: dict, canonical: str, aliases: tuple[str, ...], *, where: str, field: str) -> Any:
    """Fetch a canonical field or one of its aliases; conflicting duplicates are an error."""
    present = [(key, run[key]) for key in (canonical, *aliases) if key in run and run[key] is not None]
    if not present:
        return None
    values = {value for _, value in present}
    if len(values) > 1:
        raise PairedEvalError(f"{where}: conflicting values for {field} via fields {[key for key, _ in present]}")
    return present[0][1]


def _parse_manifest(data: dict, *, kind: str | None, label: str | None, where: str) -> RunSide:
    if data.get("schema") != RUN_SCHEMA:
        raise PairedEvalError(f"{where}: unsupported run schema {data.get('schema')!r} (expected {RUN_SCHEMA!r})")
    unknown_top = set(data) - _MANIFEST_TOP_FIELDS
    if unknown_top:
        raise PairedEvalError(f"{where}: manifest has unknown top-level field(s) {sorted(unknown_top)}; allowed: {sorted(_MANIFEST_TOP_FIELDS)}")
    declared_kind = data.get("kind")
    if declared_kind is not None:
        manifest_kind = _validate_kind(declared_kind, where=where)
        if kind is not None and _validate_kind(kind, where=where) != manifest_kind:
            raise PairedEvalError(f"{where}: declared kind {declared_kind!r} conflicts with explicitly supplied kind {kind!r}")
        effective_kind = manifest_kind
    else:
        effective_kind = _validate_kind(kind, where=where)
    runs_raw = data.get("runs")
    if not isinstance(runs_raw, list) or not runs_raw:
        raise PairedEvalError(f"{where}: manifest 'runs' must be a non-empty list")
    records: list[RunRecord] = []
    seen_tickers: set[str] = set()
    for index, run in enumerate(runs_raw):
        run_where = f"{where} runs[{index}]"
        if not isinstance(run, dict):
            raise PairedEvalError(f"{run_where}: each run must be an object")
        unknown = set(run) - _MANIFEST_RUN_FIELDS
        if unknown:
            raise PairedEvalError(f"{run_where}: unknown field(s) {sorted(unknown)}; allowed: {sorted(_MANIFEST_RUN_FIELDS)}")
        ticker = _norm_text(run.get("ticker"))
        if not ticker:
            raise PairedEvalError(f"{run_where}: 'ticker' is required")
        if ticker in seen_tickers:
            raise PairedEvalError(f"{where}: duplicate ticker {ticker!r} in runs")
        seen_tickers.add(ticker)
        run_where = f"{where} runs[{index}] ({ticker})"
        runtime_raw = _aliased(run, "runtime_seconds", ("duration_seconds",), where=run_where, field="runtime_seconds")
        cost_raw = _aliased(run, "cost_eur", ("estimated_cost_eur",), where=run_where, field="cost_eur")
        calls_raw = _aliased(run, "ai_calls", ("calls",), where=run_where, field="ai_calls")
        accepted_raw = _aliased(run, "accepted_evidence_count", ("accepted_count",), where=run_where, field="accepted_evidence_count")
        collected_raw = _aliased(run, "collected_evidence_count", ("evidence_count",), where=run_where, field="collected_evidence_count")
        sources: dict[str, str] = {}
        runtime = cost = None
        calls = accepted = collected = None
        if runtime_raw is not None:
            runtime = _validate_number(runtime_raw, field="runtime_seconds", where=run_where)
            sources["runtime_seconds"] = "runtime_seconds" if "runtime_seconds" in run else "duration_seconds"
        if cost_raw is not None:
            cost = _validate_number(cost_raw, field="cost_eur", where=run_where)
            sources["cost_eur"] = "cost_eur" if "cost_eur" in run else "estimated_cost_eur"
        if calls_raw is not None:
            calls = _validate_count(calls_raw, field="ai_calls", where=run_where)
            sources["ai_calls"] = "ai_calls" if "ai_calls" in run else "calls"
        if accepted_raw is not None:
            accepted = _validate_count(accepted_raw, field="accepted_evidence_count", where=run_where)
            sources["accepted_evidence_count"] = next(key for key in ("accepted_evidence_count", "accepted_count") if key in run)
        if collected_raw is not None:
            collected = _validate_count(collected_raw, field="collected_evidence_count", where=run_where)
            sources["collected_evidence_count"] = next(key for key in ("collected_evidence_count", "evidence_count") if key in run)
        finding_ids: set[str] = set()
        for key in ("material_finding_ids", "finding_ids", "detected_finding_ids"):
            if key in run:
                finding_ids.update(_id_list(run[key], field=key, where=run_where))
                sources["finding_ids"] = key
        as_of = run.get("as_of", data.get("as_of"))
        if as_of is not None and (not isinstance(as_of, str) or not as_of.strip()):
            raise PairedEvalError(f"{run_where}: as_of must be a non-empty string when present")
        records.append(
            RunRecord(
                ticker=ticker,
                runtime_seconds=runtime,
                cost_eur=cost,
                ai_calls=calls,
                accepted_evidence_count=accepted,
                collected_evidence_count=collected,
                finding_ids=frozenset(finding_ids),
                as_of=str(as_of).strip() if as_of is not None else None,
                field_sources=tuple(sorted(sources.items())),
            )
        )
    return RunSide(
        kind=effective_kind,
        label=label or (str(data["label"]) if isinstance(data.get("label"), str) and data["label"].strip() else None),
        config=_resolve_routing(data.get("config"), where=where),
        source_schema=RUN_SCHEMA,
        runs=tuple(records),
    )


def _finding_ids_from_list(findings: Any, *, where: str, require_positive_status: bool) -> set[str]:
    """Extract detected finding identifiers, honouring positive-status semantics when required."""
    found: set[str] = set()
    if not isinstance(findings, list):
        return found
    for entry in findings:
        if isinstance(entry, str):
            if entry.strip():
                found.add(_norm_text(entry))
            continue
        if not isinstance(entry, dict):
            continue
        status = str(entry.get("status") or "").strip().lower()
        if require_positive_status:
            if status not in POSITIVE_FINDING_STATUSES:
                continue
        elif "status" in entry and status not in POSITIVE_FINDING_STATUSES:
            continue
        for key in ("finding_id", "rule_id", "id"):
            value = entry.get(key)
            if isinstance(value, str) and value.strip():
                found.add(_norm_text(value))
    return found


def _extract_report_runs(data: dict, *, kind: str | None, label: str | None, where: str) -> RunSide:
    """Extract per-issuer runs from a frozen analyze report dict.

    Field provenance (first present wins, present-but-invalid is an error):
    runtime  ``evaluation.runtime_seconds`` → ``result.runtime_seconds`` → single-issuer
             ``ai_efficiency.duration_seconds``; cost ``evaluation.cost_eur`` → ``result.cost_eur``
             → ``results[].ai_usage.estimated_cost_eur`` → single-issuer top-level totals;
    calls likewise from ``ai_usage.calls``; accepted evidence only from explicit
             ``evaluation``/result-level ``accepted_evidence_count``/``accepted_count``.
             ``evidence_summary.total_records`` and ``len(evidence)`` are collected registry
             inventory (see orchestrator ``evidence_summary`` construction) — exposed separately
             as ``collected_evidence_count`` and never used as the accepted denominator.
    Whole-run totals are attributed to an issuer only for single-issuer reports; for multi-issuer
    reports the per-issuer value stays ``None`` rather than being divided by a guessed share.
    """
    effective_kind = _validate_kind(kind, where=where)
    report = data
    if "results" not in report and isinstance(report.get("ticker"), str) and "financial_package" in report:
        # Mirror invest.dev.replay.load_analysis_report for single-company cache documents.
        report = {"as_of": report.get("as_of"), "results": [report]}
    results = report.get("results")
    if not isinstance(results, list) or not results:
        raise PairedEvalError(f"{where}: frozen report must contain a non-empty 'results' list")
    single = len(results) == 1
    efficiency = report.get("ai_efficiency") if isinstance(report.get("ai_efficiency"), dict) else {}
    usage_total = report.get("ai_usage_total") if isinstance(report.get("ai_usage_total"), dict) else {}
    records: list[RunRecord] = []
    seen_tickers: set[str] = set()
    for index, result in enumerate(results):
        result_where = f"{where} results[{index}]"
        if not isinstance(result, dict):
            raise PairedEvalError(f"{result_where}: each result must be an object")
        ticker = _norm_text(result.get("ticker"))
        if not ticker:
            raise PairedEvalError(f"{result_where}: 'ticker' is required")
        if ticker in seen_tickers:
            raise PairedEvalError(f"{where}: duplicate ticker {ticker!r} in results")
        seen_tickers.add(ticker)
        result_where = f"{where} results[{index}] ({ticker})"
        evaluation = result.get("evaluation") if isinstance(result.get("evaluation"), dict) else {}
        usage = result.get("ai_usage") if isinstance(result.get("ai_usage"), dict) else {}

        runtime, runtime_src = _resolve_field(
            [
                ("evaluation.runtime_seconds", evaluation.get("runtime_seconds")),
                ("result.runtime_seconds", result.get("runtime_seconds")),
                ("result.duration_seconds", result.get("duration_seconds")),
                ("ai_efficiency.duration_seconds (single-issuer run)", efficiency.get("duration_seconds") if single else None),
            ],
            validator=lambda v, field, where: _validate_number(v, field=field, where=where),
            field="runtime_seconds",
            where=result_where,
        )
        cost, cost_src = _resolve_field(
            [
                ("evaluation.cost_eur", evaluation.get("cost_eur")),
                ("result.cost_eur", result.get("cost_eur")),
                ("results[].ai_usage.estimated_cost_eur", usage.get("estimated_cost_eur")),
                ("ai_usage_total.estimated_cost_eur (single-issuer run)", usage_total.get("estimated_cost_eur") if single else None),
                ("ai_efficiency.estimated_cost_eur (single-issuer run)", efficiency.get("estimated_cost_eur") if single else None),
            ],
            validator=lambda v, field, where: _validate_number(v, field=field, where=where),
            field="cost_eur",
            where=result_where,
        )
        calls, calls_src = _resolve_field(
            [
                ("evaluation.ai_calls", evaluation.get("ai_calls")),
                ("results[].ai_usage.calls", usage.get("calls")),
                ("ai_usage_total.calls (single-issuer run)", usage_total.get("calls") if single else None),
                ("ai_efficiency.calls (single-issuer run)", efficiency.get("calls") if single else None),
            ],
            validator=lambda v, field, where: _validate_count(v, field=field, where=where),
            field="ai_calls",
            where=result_where,
        )
        summary = result.get("evidence_summary") if isinstance(result.get("evidence_summary"), dict) else {}
        # Collected inventory only — never accepted evidence (see docstring).
        collected_from_list = len(result["evidence"]) if isinstance(result.get("evidence"), list) else None
        collected, collected_src = _resolve_field(
            [
                ("evidence_summary.total_records", summary.get("total_records")),
                ("len(results[].evidence)", collected_from_list),
            ],
            validator=lambda v, field, where: _validate_count(v, field=field, where=where),
            field="collected_evidence_count",
            where=result_where,
        )
        # Explicit accepted counts only — a traceable acceptance field, never inventory.
        accepted, accepted_src = _resolve_field(
            [
                ("evaluation.accepted_evidence_count", evaluation.get("accepted_evidence_count")),
                ("evaluation.accepted_count", evaluation.get("accepted_count")),
                ("result.accepted_evidence_count", result.get("accepted_evidence_count")),
                ("result.accepted_count", result.get("accepted_count")),
            ],
            validator=lambda v, field, where: _validate_count(v, field=field, where=where),
            field="accepted_evidence_count",
            where=result_where,
        )

        finding_ids: set[str] = set()
        finding_src: str | None = None
        for container, prefix in ((evaluation, "evaluation"), (result, "result")):
            for key in ("material_finding_ids", "detected_finding_ids"):
                if key in container:
                    finding_ids.update(_id_list(container[key], field=key, where=result_where))
                    finding_src = f"{prefix}.{key}"
        red_flags = result.get("red_flags") if isinstance(result.get("red_flags"), dict) else {}
        red_flag_ids: set[str] = set()
        for key in ("findings", "all_findings", "findings_dict"):
            red_flag_ids.update(_finding_ids_from_list(red_flags.get(key), where=result_where, require_positive_status=True))
        if red_flag_ids:
            finding_ids.update(red_flag_ids)
            finding_src = "red_flags.* (positive-status findings only)"
        generic_ids = _finding_ids_from_list(result.get("findings"), where=result_where, require_positive_status=False)
        if generic_ids:
            finding_ids.update(generic_ids)
            finding_src = finding_src or "result.findings"

        sources = {
            name: src
            for name, src in (
                ("runtime_seconds", runtime_src),
                ("cost_eur", cost_src),
                ("ai_calls", calls_src),
                ("accepted_evidence_count", accepted_src),
                ("collected_evidence_count", collected_src),
                ("finding_ids", finding_src),
            )
            if src
        }
        as_of = result.get("as_of") or report.get("as_of")
        if as_of is not None and (not isinstance(as_of, str) or not as_of.strip()):
            raise PairedEvalError(f"{result_where}: as_of must be a non-empty string when present")
        records.append(
            RunRecord(
                ticker=ticker,
                runtime_seconds=runtime,
                cost_eur=cost,
                ai_calls=calls,
                accepted_evidence_count=accepted,
                collected_evidence_count=collected,
                finding_ids=frozenset(finding_ids),
                as_of=str(as_of).strip() if as_of is not None else None,
                field_sources=tuple(sorted(sources.items())),
            )
        )
    return RunSide(kind=effective_kind, label=label, config={}, source_schema="frozen_analyze_report", runs=tuple(records))


def parse_run_artifact(data: Any, *, kind: str | None = None, label: str | None = None, where: str = "run artifact") -> RunSide:
    """Parse one paired-evaluation side from a manifest dict or a frozen report dict."""
    if not isinstance(data, dict):
        raise PairedEvalError(f"{where}: must be a JSON object (got {type(data).__name__})")
    if data.get("schema") == RUN_SCHEMA or (data.get("schema") is None and isinstance(data.get("runs"), list)):
        return _parse_manifest(data, kind=kind, label=label, where=where)
    if "runs" in data and data.get("schema") is not None:
        raise PairedEvalError(f"{where}: unsupported run schema {data.get('schema')!r} (expected {RUN_SCHEMA!r} or a frozen analyze report)")
    return _extract_report_runs(data, kind=kind, label=label, where=where)


def load_run_artifact(path: Path | str, *, kind: str | None = None, label: str | None = None) -> RunSide:
    """Load one paired-evaluation side (manifest or frozen report) from disk."""
    artifact_path = Path(path)
    return parse_run_artifact(_read_json(artifact_path, where="run artifact"), kind=kind, label=label, where=f"run artifact {artifact_path}")


# ---------------------------------------------------------------------------
# Comparison
# ---------------------------------------------------------------------------


def build_live_comparison_hint(
    role: str,
    *,
    report: str | None = None,
    budget_eur: float = 0.05,
    model: str | None = None,
) -> dict[str, Any]:
    """Format (never execute) the existing capped single-role live command for ``role``.

    Reuses the ``eval-role`` contract: ``role_eval.run_role`` performs at most ONE live call
    (``max_calls=1``) under the given EUR budget when ``--live`` is passed explicitly. Routing
    (provider/model/reasoning/task routes) is resolved by that command exactly as in production;
    a ``--model`` fragment is included only when the caller declares one in the candidate config.

    Only bounded extraction/classification roles (``BOUNDED_LIVE_HINT_ROLES``) are
    default-suggested. Any other supported role is formatted solely because the caller explicitly
    selected it, and the returned hint flags ``explicit_user_selected=True`` /
    ``default_suggested=False`` so it cannot be mistaken for a tool recommendation.
    """
    from .role_eval import COMPANY_ROLES  # pylint: disable=import-outside-toplevel

    role_clean = str(role or "").strip()
    if role_clean not in (*COMPANY_ROLES, "classification_analyst"):
        raise PairedEvalError(f"live comparison role {role!r} must be one of {sorted((*COMPANY_ROLES, 'classification_analyst'))}")
    budget = _validate_number(budget_eur, field="live budget_eur", where="live comparison")
    if budget <= 0:
        raise PairedEvalError("live comparison: budget_eur must be > 0 for an explicit live hint")
    parts = ["python", "scripts/dev.py", "eval-role", role_clean]
    if report:
        parts.extend(["--report", str(report)])
    parts.extend(["--live", "--budget", f"{budget:g}"])
    if model:
        parts.extend(["--model", str(model)])
    bounded = role_clean in BOUNDED_LIVE_HINT_ROLES
    selection_note = (
        "This is a bounded extraction/classification role (the only kind eval-paired default-suggests for live comparison)."
        if bounded
        else "This role was explicitly selected by the user; eval-paired does not default-suggest it (only bounded extraction/classification roles are default-suggested), and no live call is implied."
    )
    return {
        "role": role_clean,
        "bounded_extraction_or_classification": bounded,
        "default_suggested": bounded,
        "explicit_user_selected": not bounded,
        "role_selection": "bounded_classification_default" if bounded else "explicit_user_selected",
        "budget_eur": _round(budget),
        "command": " ".join(parts),
        "note": (
            "Hint only — eval-paired never makes live calls. " + selection_note + " Run eval-role once per frozen report/role "
            "(at most one budget-capped AI call per invocation) to test live quality after the frozen "
            "comparison passes; frozen replay above tests routing/validation deterministically and is "
            "not proof that a changed prompt preserves live AI quality."
        ),
    }


def _side_metrics(record: RunRecord, labels: tuple[MaterialLabel, ...]) -> dict[str, Any]:
    detected = sorted(label.id for label in labels if set(label.matchers) & record.finding_ids)
    detected_set = set(detected)
    missed = sorted(label.id for label in labels if label.id not in detected_set)
    recall = _round(len(detected) / len(labels)) if labels else None
    return {
        "runtime_seconds": _round(record.runtime_seconds),
        "cost_eur": _round(record.cost_eur),
        "ai_calls": record.ai_calls,
        "accepted_evidence_count": record.accepted_evidence_count,
        "collected_evidence_count": record.collected_evidence_count,
        "detected_material_ids": detected,
        "missed_material_ids": missed,
        "material_recall": recall,
        "field_sources": dict(record.field_sources),
    }


def compare_paired(
    baseline: RunSide,
    candidate: RunSide,
    labels: LabelSet,
    *,
    allow_unpaired: bool = False,
    allow_mixed_kinds: bool = False,
    live_role: str | None = None,
    live_report: str | None = None,
    live_budget_eur: float = 0.05,
) -> dict[str, Any]:
    """Compare baseline vs candidate over paired issuers against explicit material-finding labels."""
    warnings: list[str] = []
    baseline_tickers = set(baseline.by_ticker)
    candidate_tickers = set(candidate.by_ticker)
    paired = sorted(baseline_tickers & candidate_tickers)
    baseline_only = sorted(baseline_tickers - candidate_tickers)
    candidate_only = sorted(candidate_tickers - baseline_tickers)
    if not allow_unpaired and (baseline_only or candidate_only):
        raise PairedEvalError(f"unpaired issuers (baseline-only={baseline_only}, candidate-only={candidate_only}); pass allow_unpaired=True (--allow-unpaired) to compare over the intersection only")
    if not paired:
        raise PairedEvalError("no paired issuers: baseline and candidate share no ticker")
    if baseline_only or candidate_only:
        warnings.append(f"unpaired issuers excluded from metrics: baseline-only={baseline_only}, candidate-only={candidate_only}")

    mixed_kinds = baseline.kind != candidate.kind
    if mixed_kinds and not allow_mixed_kinds:
        raise PairedEvalError(
            f"baseline kind {baseline.kind!r} != candidate kind {candidate.kind!r}; comparing measured against synthetic "
            "numbers is refused unless allow_mixed_kinds=True (--allow-mixed-kinds) is passed explicitly"
        )
    any_synthetic = "synthetic" in (baseline.kind, candidate.kind)
    if any_synthetic:
        warnings.append("at least one side is synthetic (invented numbers for development/testing); do not present these figures as measured savings")
    if mixed_kinds:
        warnings.append(f"mixed kinds compared (baseline={baseline.kind}, candidate={candidate.kind}) under explicit allow_mixed_kinds")

    missing_labels = [ticker for ticker in paired if ticker not in labels.by_ticker]
    if missing_labels:
        raise PairedEvalError(
            f"no explicit material-finding labels for paired issuer(s) {missing_labels}; labels are required per issuer "
            "(use an explicit empty list only when no material findings are expected) — labels are never derived from the baseline"
        )
    extra_label_tickers = sorted(set(labels.by_ticker) - (baseline_tickers | candidate_tickers))
    if extra_label_tickers:
        warnings.append(f"labels provided for issuer(s) absent from both sides (ignored): {extra_label_tickers}")

    per_issuer: list[dict[str, Any]] = []
    regressions: list[dict[str, str]] = []
    improvements: list[dict[str, str]] = []
    for ticker in paired:
        base_record = baseline.by_ticker[ticker]
        cand_record = candidate.by_ticker[ticker]
        if base_record.as_of and cand_record.as_of and base_record.as_of != cand_record.as_of:
            raise PairedEvalError(
                f"{ticker}: as_of mismatch between paired artifacts (baseline={base_record.as_of!r}, candidate={cand_record.as_of!r}); frozen pairs must describe the same point-in-time evidence"
            )
        ticker_labels = labels.by_ticker[ticker]
        base_metrics = _side_metrics(base_record, ticker_labels)
        cand_metrics = _side_metrics(cand_record, ticker_labels)

        def _delta(key: str, _base=base_record, _cand=cand_record) -> float | int | None:
            base_value = getattr(_base, key)
            cand_value = getattr(_cand, key)
            if base_value is None or cand_value is None:
                return None
            return _round(float(cand_value) - float(base_value)) if isinstance(cand_value, float) or isinstance(base_value, float) else int(cand_value) - int(base_value)

        for label_id in sorted(set(base_metrics["detected_material_ids"]) - set(cand_metrics["detected_material_ids"])):
            regressions.append({"ticker": ticker, "id": label_id})
        for label_id in sorted(set(cand_metrics["detected_material_ids"]) - set(base_metrics["detected_material_ids"])):
            improvements.append({"ticker": ticker, "id": label_id})
        per_issuer.append(
            {
                "ticker": ticker,
                "as_of": cand_record.as_of or base_record.as_of,
                "baseline": base_metrics,
                "candidate": cand_metrics,
                "deltas": {
                    "runtime_seconds": _delta("runtime_seconds"),
                    "cost_eur": _delta("cost_eur"),
                    "ai_calls": _delta("ai_calls"),
                    "accepted_evidence_count": _delta("accepted_evidence_count"),
                    "collected_evidence_count": _delta("collected_evidence_count"),
                },
            }
        )

    def _values(side: str, attr: str) -> list[float]:
        values: list[float] = []
        for entry in per_issuer:
            record = (baseline if side == "baseline" else candidate).by_ticker[entry["ticker"]]
            value = getattr(record, attr)
            if value is not None:
                values.append(float(value))
        return values

    runtime_base_values = _values("baseline", "runtime_seconds")
    runtime_cand_values = _values("candidate", "runtime_seconds")
    paired_runtime_deltas = [entry["deltas"]["runtime_seconds"] for entry in per_issuer if entry["deltas"]["runtime_seconds"] is not None]
    runtime_summary = {
        "baseline": _percentile_summary(runtime_base_values),
        "candidate": _percentile_summary(runtime_cand_values),
        "delta_p50_candidate_minus_baseline": (_round(percentile(runtime_cand_values, 50) - percentile(runtime_base_values, 50)) if runtime_base_values and runtime_cand_values else None),
        "delta_p95_candidate_minus_baseline": (_round(percentile(runtime_cand_values, 95) - percentile(runtime_base_values, 95)) if runtime_base_values and runtime_cand_values else None),
        "paired_median_delta": _round(percentile(paired_runtime_deltas, 50)) if paired_runtime_deltas else None,
    }
    if len(runtime_base_values) < len(paired) or len(runtime_cand_values) < len(paired):
        warnings.append(
            f"runtime coverage incomplete: baseline {len(runtime_base_values)}/{len(paired)} issuers, "
            f"candidate {len(runtime_cand_values)}/{len(paired)} issuers report a runtime; percentiles use reported values only"
        )

    def _total(side_records: dict[str, RunRecord], attr: str) -> tuple[float | int | None, int, bool]:
        present = [getattr(side_records[t], attr) for t in paired if getattr(side_records[t], attr) is not None]
        if not present:
            return None, 0, False
        total: float | int = sum(present)  # type: ignore[operator]
        return (_round(float(total)) if attr == "cost_eur" else int(total)), len(present), len(present) == len(paired)

    cost_base, cost_base_n, cost_base_complete = _total(baseline.by_ticker, "cost_eur")
    cost_cand, cost_cand_n, cost_cand_complete = _total(candidate.by_ticker, "cost_eur")
    accepted_base, accepted_base_n, accepted_base_complete = _total(baseline.by_ticker, "accepted_evidence_count")
    accepted_cand, accepted_cand_n, accepted_cand_complete = _total(candidate.by_ticker, "accepted_evidence_count")
    calls_base, calls_base_n, _calls_base_complete = _total(baseline.by_ticker, "ai_calls")
    calls_cand, calls_cand_n, _calls_cand_complete = _total(candidate.by_ticker, "ai_calls")
    collected_base, collected_base_n, _collected_base_complete = _total(baseline.by_ticker, "collected_evidence_count")
    collected_cand, collected_cand_n, _collected_cand_complete = _total(candidate.by_ticker, "collected_evidence_count")
    for name, complete, n in (
        ("baseline cost", cost_base_complete, cost_base_n),
        ("candidate cost", cost_cand_complete, cost_cand_n),
        ("baseline explicit accepted evidence", accepted_base_complete, accepted_base_n),
        ("candidate explicit accepted evidence", accepted_cand_complete, accepted_cand_n),
    ):
        if not complete:
            warnings.append(
                f"{name} coverage incomplete ({n}/{len(paired)} issuers); totals are partial sums over reported issuers only; "
                "missing explicit accepted counts are never manufactured from collected inventory"
            )

    def _cost_per_accepted(cost_total: Any, accepted_total: Any, complete: bool) -> float | None:
        if not complete or not accepted_total:
            return None
        return _round(float(cost_total) / float(accepted_total))

    cost_per_accepted_base = _cost_per_accepted(cost_base, accepted_base, cost_base_complete and accepted_base_complete)
    cost_per_accepted_cand = _cost_per_accepted(cost_cand, accepted_cand, cost_cand_complete and accepted_cand_complete)
    if cost_per_accepted_base is None or cost_per_accepted_cand is None:
        warnings.append(
            "cost per accepted evidence item is unavailable (incomplete cost/explicit-accepted coverage or zero accepted items); "
            "collected inventory is never substituted as the denominator and nothing is zero-filled"
        )

    total_labels = sum(len(labels.by_ticker[t]) for t in paired)
    base_detected = sum(len(entry["baseline"]["detected_material_ids"]) for entry in per_issuer)
    cand_detected = sum(len(entry["candidate"]["detected_material_ids"]) for entry in per_issuer)

    hint = None
    if live_role is not None:
        candidate_model = candidate.config.get("model") if isinstance(candidate.config, dict) else None
        hint = build_live_comparison_hint(live_role, report=live_report, budget_eur=live_budget_eur, model=candidate_model if isinstance(candidate_model, str) else None)

    def _side_provenance(side: RunSide) -> dict[str, Any]:
        return {
            "kind": side.kind,
            "label": side.label,
            "source_schema": side.source_schema,
            "config": side.config or None,
            "config_note": None if side.config else "routing not recorded in this artifact; use eval-role routing for live comparison",
        }

    result: dict[str, Any] = {
        "schema": RESULT_SCHEMA,
        "tool": "scripts/dev.py eval-paired",
        "percentile_method": "linear interpolation between closest ranks; missing values excluded with coverage counts, never zero-filled",
        "provenance": {
            "baseline": _side_provenance(baseline),
            "candidate": _side_provenance(candidate),
            "mixed_kinds": mixed_kinds,
            "any_synthetic": any_synthetic,
            "synthetic": baseline.kind == "synthetic" and candidate.kind == "synthetic",
            "labels": {
                "source": labels.source,
                "total_labels": total_labels,
                "labels_by_ticker": {t: len(labels.by_ticker[t]) for t in paired},
            },
            "ground_truth_note": (
                "Material-finding recall/missed counts are measured against the explicit labels artifact only. "
                "The baseline run is never treated as ground truth; baseline-vs-candidate differences are diagnostics."
            ),
        },
        "paired_issuers": paired,
        "unpaired": {"baseline_only": baseline_only, "candidate_only": candidate_only},
        "per_issuer": per_issuer,
        "aggregate": {
            "issuer_count": len(paired),
            "runtime_seconds": runtime_summary,
            "cost_eur": {
                "baseline_total": cost_base,
                "candidate_total": cost_cand,
                "delta_candidate_minus_baseline": _round(float(cost_cand) - float(cost_base)) if cost_base is not None and cost_cand is not None else None,
                "delta_pct": _round((float(cost_cand) - float(cost_base)) / float(cost_base) * 100.0) if cost_base and cost_cand is not None else None,
                "coverage": {"baseline_issuers": cost_base_n, "candidate_issuers": cost_cand_n, "paired_issuers": len(paired)},
            },
            "ai_calls": {
                "baseline_total": calls_base,
                "candidate_total": calls_cand,
                "delta_candidate_minus_baseline": int(calls_cand) - int(calls_base) if calls_base is not None and calls_cand is not None else None,
                "coverage": {"baseline_issuers": calls_base_n, "candidate_issuers": calls_cand_n, "paired_issuers": len(paired)},
            },
            "accepted_evidence": {
                "baseline_total": accepted_base,
                "candidate_total": accepted_cand,
                "delta_candidate_minus_baseline": int(accepted_cand) - int(accepted_base) if accepted_base is not None and accepted_cand is not None else None,
                "coverage": {"baseline_issuers": accepted_base_n, "candidate_issuers": accepted_cand_n, "paired_issuers": len(paired)},
                "denominator_note": (
                    "Explicit accepted counts only (manifest accepted_* or report evaluation/result accepted_*). "
                    "Missing accepted coverage stays missing (coverage above); collected inventory is never substituted."
                ),
            },
            "collected_evidence_inventory": {
                "baseline_total": collected_base,
                "candidate_total": collected_cand,
                "delta_candidate_minus_baseline": int(collected_cand) - int(collected_base) if collected_base is not None and collected_cand is not None else None,
                "coverage": {"baseline_issuers": collected_base_n, "candidate_issuers": collected_cand_n, "paired_issuers": len(paired)},
                "note": (
                    "Collected registry inventory (evidence_summary.total_records / len(evidence), or manifest "
                    "collected_evidence_count/evidence_count). NOT accepted evidence; never used as the cost-per-accepted denominator."
                ),
            },
            "cost_per_accepted_item_eur": {
                "baseline": cost_per_accepted_base,
                "candidate": cost_per_accepted_cand,
                "delta_candidate_minus_baseline": _round(cost_per_accepted_cand - cost_per_accepted_base) if cost_per_accepted_base is not None and cost_per_accepted_cand is not None else None,
            },
            "material_findings": {
                "total_labels": total_labels,
                "baseline_detected_count": base_detected,
                "baseline_missed_count": total_labels - base_detected,
                "candidate_detected_count": cand_detected,
                "candidate_missed_count": total_labels - cand_detected,
                "baseline_recall": _round(base_detected / total_labels) if total_labels else None,
                "candidate_recall": _round(cand_detected / total_labels) if total_labels else None,
                "candidate_regressions_vs_baseline": regressions,
                "candidate_improvements_vs_baseline": improvements,
                "note": "regressions/improvements are baseline-relative diagnostics; missed counts are labels-relative",
            },
        },
        "warnings": warnings,
        "live_comparison_hint": hint,
    }
    return result


__all__ = [
    "BOUNDED_LIVE_HINT_ROLES",
    "KINDS",
    "LABELS_SCHEMA",
    "POSITIVE_FINDING_STATUSES",
    "RESULT_SCHEMA",
    "RUN_SCHEMA",
    "LabelSet",
    "MaterialLabel",
    "PairedEvalError",
    "RunRecord",
    "RunSide",
    "build_live_comparison_hint",
    "compare_paired",
    "load_labels",
    "load_run_artifact",
    "parse_labels",
    "parse_run_artifact",
    "percentile",
]
