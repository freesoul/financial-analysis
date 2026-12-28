# pylint: disable=missing-function-docstring,missing-class-docstring,too-many-arguments,too-many-locals,too-many-branches,too-many-statements,line-too-long,import-outside-toplevel,protected-access,broad-exception-caught
"""Milestone 7.4 WP4 — automatic portfolio research orchestration.

This module plans and (optionally) executes issuer research for a portfolio without
requiring hand-written per-company JSON files:

``build_research_plan`` deterministically inspects the existing cached analyses
(exported ``*.json`` wrappers included, plus ``<ticker>/analysis.json`` under the
analysis cache root) through the shared
:class:`invest.redflags.portfolio_service._AnalysisLibrary`, classifies each unique
economic issuer as available-current / stale / missing / incompatible, plans a
progressive research depth, estimates provider requests, AI calls, tokens and
expenditure with :mod:`invest.ai.pricing`, and ranks issuers by expected decision
value. It makes **no** network or paid AI calls.

``execute_research_plan`` then works through the plan in priority order with
per-issuer isolation and a deterministic budget cap, reusing the existing
``_acquire_analyses`` acquisition chain (or an injected ``acquire_fn``). In offline
mode it only reports cached availability and never touches the network. Completed
work is preserved in a lightweight resume state (issuer ids, depths and outcome
labels only — no balances, no secrets, no full analyses) that can be persisted to a
caller-supplied private state path and resumed later.

Privacy: plan/execution outputs contain NAV *fractions* and research-cost estimates,
never absolute portfolio balances.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from ..ai.cli import _DEFAULT_DEPTH_PROFILE
from ..ai.pricing import compute_cost_usd, pricing_for, usd_to_eur
from ..coercion import as_text as _text
from ..coercion import to_float as _num
from ..redflags.portfolio_service import (
    DEFAULT_ANALYSES_DIR,
    DEFAULT_CACHE_DIR,
    _acquire_analyses,
    _analysis_as_of_dt,
    _AnalysisLibrary,
    _as_datetime,
    _date_text,
    _is_fund_like,
    _normalise_name,
    _normalise_symbol,
    _position_aliases,
    _symbol_quality,
    _union_groups,
    resolve_positions,
)

PLAN_SCHEMA = "portfolio_research_plan_v1"
EXECUTION_SCHEMA = "portfolio_research_execution_v1"
RESUME_SCHEMA = "portfolio_research_resume_v1"
DEFAULT_MODEL = "gpt-6.1-terra"
DEFAULT_STALE_AFTER_DAYS = 90

_DEPTHS = ("quick", "standard", "deep")
_PROVIDER_REQUESTS = {"quick": 14, "standard": 26, "deep": 40}
_SEVERITY_NORM = {"critical": 1.0, "high": 0.75, "medium": 0.4, "low": 0.15, "none": 0.0}
_STAGE_NAMES = (
    "identity",
    "market",
    "financial_statements",
    "research",
    "valuation",
    "red_flags",
    "peers",
    "dependencies",
    "management_governance",
    "guidance",
)


# --------------------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------------------


def _normalise_mode(mode: str | None, depth: str | None) -> str:
    raw = _text(depth or mode or "auto").casefold().replace("-", "_").replace(" ", "_")
    aliases = {
        "cached_only": "cached_only",
        "cached": "cached_only",
        "offline": "cached_only",
        "offline_cached": "cached_only",
        "auto": "auto",
        "adaptive": "auto",
        "automatic": "auto",
        "quick": "quick",
        "standard": "standard",
        "deep": "deep",
    }
    return aliases.get(raw, "auto")


def _source_label(source) -> str | None:
    text = _text(source)
    if not text:
        return None
    if text in {"live_analysis", "statements_only"}:
        return text
    path = Path(text)
    if path.name == "analysis.json":
        return f"{path.parent.name}/analysis.json"
    return path.name


def _stage_presence(analysis: dict | None) -> tuple[list[str], list[str]]:
    if not isinstance(analysis, dict):
        return [], list(_STAGE_NAMES)
    research = analysis.get("research") if isinstance(analysis.get("research"), dict) else {}
    package = analysis.get("financial_package") if isinstance(analysis.get("financial_package"), dict) else {}
    present: list[str] = []
    checks = {
        "identity": bool(analysis.get("identity")),
        "market": bool(analysis.get("market")),
        "financial_statements": bool(package or analysis.get("company_inputs")),
        "research": bool(research),
        "valuation": bool(analysis.get("valuation") or analysis.get("frozen_valuation") or analysis.get("valuation_model")),
        "red_flags": bool(analysis.get("red_flags") or research.get("red_flags") or research.get("ai_red_flag_claims")),
        "peers": bool(analysis.get("peers") or analysis.get("peer_metrics_for_engine")),
        "dependencies": bool(analysis.get("dependencies") or analysis.get("dependency_summary")),
        "management_governance": bool(research.get("management_and_governance")),
        "guidance": bool(research.get("management_guidance_and_accuracy") or analysis.get("guidance")),
    }
    for stage in _STAGE_NAMES:
        if checks.get(stage):
            present.append(stage)
    return present, [stage for stage in _STAGE_NAMES if stage not in present]


def _estimate(depth: str | None, *, model: str, reuse_discount: bool) -> dict:
    """Deterministic per-issuer cost estimate for a planned research depth (no paid calls)."""
    empty = {
        "provider_requests": 0,
        "ai_calls": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "total_tokens": 0,
        "cost_usd": 0.0,
        "cost_eur": 0.0,
        "model": model,
        "basis": "cached_no_research",
        "reuse_discount": 0.0,
    }
    if depth not in _DEPTHS:
        return empty
    profile = dict(_DEFAULT_DEPTH_PROFILE.get(depth, _DEFAULT_DEPTH_PROFILE["standard"]))
    factor = 0.5 if reuse_discount else 1.0
    calls = max(1, round(profile["calls"] * factor)) if reuse_discount else profile["calls"]
    input_tokens = round(profile["input_tokens"] * factor)
    output_tokens = round(profile["output_tokens"] * factor)
    cached_tokens = round(profile.get("cached_input_tokens", 0) * factor)
    effective_model = model if model in _DEFAULT_DEPTH_PROFILE or _known_model(model) else DEFAULT_MODEL
    try:
        cost_usd = compute_cost_usd(effective_model, input_tokens=input_tokens, cached_input_tokens=cached_tokens, output_tokens=output_tokens)
    except Exception:
        cost_usd = compute_cost_usd(DEFAULT_MODEL, input_tokens=input_tokens, cached_input_tokens=cached_tokens, output_tokens=output_tokens)
        effective_model = DEFAULT_MODEL
    return {
        "provider_requests": round(_PROVIDER_REQUESTS[depth] * (0.7 if reuse_discount else 1.0)),
        "ai_calls": calls,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": input_tokens + output_tokens,
        "cost_usd": round(cost_usd, 6),
        "cost_eur": round(usd_to_eur(cost_usd), 6),
        "model": effective_model,
        "basis": "depth_default_with_reuse_discount" if reuse_discount else "depth_default",
        "reuse_discount": 0.5 if reuse_discount else 0.0,
    }


def _known_model(model: str) -> bool:
    try:
        pricing_for(model)
        return True
    except Exception:
        return False


# --------------------------------------------------------------------------------------
# resume state (lightweight, privacy-safe)
# --------------------------------------------------------------------------------------


def _resume_completed(resume_state: dict | None) -> dict[str, dict]:
    if not isinstance(resume_state, dict):
        return {}
    completed = resume_state.get("completed")
    if isinstance(completed, dict):
        return {str(key): dict(value) for key, value in completed.items() if isinstance(value, dict)}
    if isinstance(resume_state.get("completed_issuers"), list):
        return {str(key): {"status": "completed"} for key in resume_state["completed_issuers"]}
    return {}


def load_research_state(path: str | Path) -> dict:
    """Load a lightweight research resume state previously written by this module."""
    try:
        document = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"schema": RESUME_SCHEMA, "completed": {}}
    if not isinstance(document, dict):
        return {"schema": RESUME_SCHEMA, "completed": {}}
    return {"schema": RESUME_SCHEMA, "completed": _resume_completed(document)}


def save_research_state(state: dict, path: str | Path) -> Path:
    """Persist a lightweight resume state (no balances, analyses or secrets) to ``path``."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {"schema": RESUME_SCHEMA, "completed": _resume_completed(state)}
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(target)
    return target


# --------------------------------------------------------------------------------------
# input normalisation: raw positions / resolved issuers / assessments -> unique issuers
# --------------------------------------------------------------------------------------


def _row_is_raw_position(row: dict) -> bool:
    raw_markers = any(field in row for field in ("lot_id", "account_id", "instrument_id", "market_value_local"))
    return bool(raw_markers and "position_count" not in row)


def _issuer_weight_inputs(row: dict) -> tuple[float | None, float | None]:
    """Return (explicit NAV fraction, absolute value) for a row; absolute values stay internal."""
    for field in ("nav_weight", "portfolio_weight", "weight"):
        value = _num(row.get(field))
        if value is not None and 0.0 <= value <= 1.0:
            return value, _num(row.get("nav")) or _num(row.get("market_value_base"))
    return None, _num(row.get("nav")) or _num(row.get("market_value_base"))


def _row_research_eligible(row: dict) -> bool:
    explicit = row.get("research_eligible")
    if explicit is not None:
        # Resolved rows already applied the fund/cash rules to this flag.
        return bool(explicit) and _text(row.get("asset_class")).casefold() not in {"cash", "crypto"}
    asset_class = _text(row.get("asset_class")).casefold() or "equity"
    if asset_class in {"cash", "crypto"}:
        return False
    return not _is_fund_like(row, asset_class)


def _normalise_unique_issuers(source, *, base_total: float | None, as_of_text: str | None) -> tuple[list[dict], dict]:
    """Deduplicate holdings into unique economic issuers (same issuer = one research unit)."""
    rows: list[dict] = []
    if isinstance(source, dict) and isinstance(source.get("positions"), list):
        resolved = resolve_positions(source)
        rows = [row for row in resolved if isinstance(row, dict)]
    elif isinstance(source, dict):
        for key in ("issuers", "resolved_positions", "eligible"):
            if isinstance(source.get(key), list):
                rows = [row for row in source[key] if isinstance(row, dict)]
                break
        if not rows and isinstance(source.get("per_issuer"), dict):
            rows = [dict(value) for value in source["per_issuer"].values() if isinstance(value, dict)]
    elif isinstance(source, (list, tuple)):
        raw_rows = [row for row in source if isinstance(row, dict)]
        if raw_rows and all(_row_is_raw_position(row) for row in raw_rows):
            portfolio = {"positions": raw_rows, "as_of": as_of_text}
            rows = [row for row in resolve_positions(portfolio) if isinstance(row, dict)]
        else:
            rows = raw_rows
    if not rows:
        return [], {"input_rows": 0}

    groups: list[list[dict]] = []
    alias_sets: list[set[str]] = []
    for index, row in enumerate(rows):
        eligible = _row_research_eligible(row)
        asset_class = _text(row.get("asset_class")).casefold() or ("equity" if eligible else "other")
        alias_sets.append(_position_aliases(row, eligible, asset_class, index))
    for members in _union_groups(alias_sets):
        groups.append([rows[index] for index in members])

    issuers: list[dict] = []
    total_absolute = 0.0
    for group in groups:
        _, absolute_sum = (None, sum((_issuer_weight_inputs(row)[1] or 0.0) for row in group))
        total_absolute += absolute_sum
    for ordinal, group in enumerate(groups, start=1):
        ticker = min((_text(row.get("ticker") or row.get("symbol")) for row in group if _text(row.get("ticker") or row.get("symbol"))), key=_symbol_quality, default="")
        names = [_text(row.get("name") or row.get("issuer_name")) for row in group if _text(row.get("name") or row.get("issuer_name"))]
        issuer_ids = [_text(row.get("issuer_id")) for row in group if _text(row.get("issuer_id"))]
        isin = next((_text(row.get("isin")).upper() for row in group if _text(row.get("isin"))), None)
        cik = next((_text(row.get("cik")) for row in group if _text(row.get("cik"))), None)
        company_id = next((_text(row.get("company_id")) for row in group if _text(row.get("company_id"))), None)
        fractions = [_issuer_weight_inputs(row)[0] for row in group]
        absolute = sum((_issuer_weight_inputs(row)[1] or 0.0) for row in group)
        if any(value is not None for value in fractions):
            weight = sum(value or 0.0 for value in fractions)
        elif base_total:
            weight = absolute / base_total
        elif total_absolute:
            weight = absolute / total_absolute
        else:
            weight = 0.0
        name = max(names, key=len) if names else (ticker or (issuer_ids[0] if issuer_ids else f"unidentified-{ordinal}"))
        resolved_records = [row.get("resolved_identity") for row in group if isinstance(row.get("resolved_identity"), dict)]
        canonical_ticker = next((_text(record.get("canonical_ticker")) for record in resolved_records if _text(record.get("canonical_ticker"))), None)
        canonical_cik = next((_text(record.get("canonical_cik")) for record in resolved_records if _text(record.get("canonical_cik"))), None)
        canonical_name = next((_text(record.get("canonical_name")) for record in resolved_records if _text(record.get("canonical_name"))), None)
        issuer_aliases = sorted({alias for row in group for alias in (row.get("issuer_aliases") or []) if _text(alias)})
        merged_resolved = resolved_records[0] if resolved_records else None
        non_company = any(isinstance(record, dict) and record.get("non_company_kind") for record in resolved_records)
        eligible = (_row_research_eligible(group[0]) and not any(row.get("research_eligible") is False for row in group)) and not non_company
        issuers.append(
            {
                "issuer_id": issuer_ids[0] if issuer_ids else (ticker or name),
                "ticker": ticker or (issuer_ids[0] if issuer_ids else name),
                "symbol": ticker or (issuer_ids[0] if issuer_ids else name),
                "name": name,
                "issuer_name": max((_text(row.get("issuer_name")) for row in group if _text(row.get("issuer_name"))), key=len, default=name),
                "isin": isin,
                "cik": cik or canonical_cik,
                "company_id": company_id,
                "canonical_ticker": canonical_ticker,
                "canonical_cik": canonical_cik,
                "canonical_name": canonical_name,
                "issuer_aliases": issuer_aliases,
                "resolved_identity": merged_resolved,
                "issuer_identifiers": next((row.get("issuer_identifiers") for row in group if isinstance(row.get("issuer_identifiers"), dict)), None),
                "asset_class": _text(group[0].get("asset_class")) or ("equity" if eligible else "other"),
                "research_eligible": eligible,
                "fund_like": bool(group[0].get("fund_like")) or non_company,
                "non_research_reason": next((row.get("non_research_reason") for row in group if row.get("non_research_reason")), None),
                "nav_weight": round(float(weight or 0.0), 6),
                "_absolute_internal": absolute,
                "position_count": sum(int(row.get("position_count") or 1) for row in group),
                "raw_rows": group,
            }
        )
    return issuers, {"input_rows": len(rows), "unique_issuers": len(issuers), "total_absolute_internal": total_absolute}


def _context_by_issuer(assessments, redflags, priority_context: dict) -> dict[str, dict]:
    """Merge assessment/red-flag/context signals keyed by issuer_id and ticker."""
    merged: dict[str, dict] = {}

    def add(key_values, payload: dict) -> None:
        for key in key_values:
            text = _text(key)
            if text:
                merged.setdefault(text.casefold(), {}).update(payload)
                merged.setdefault(text.upper(), {}).update(payload)

    def severity_of(payload: dict) -> str | None:
        for candidate in (
            payload.get("highest_severity"),
            (payload.get("summary") or {}).get("highest_severity") if isinstance(payload.get("summary"), dict) else None,
            (payload.get("assessment") or {}).get("highest_severity") if isinstance(payload.get("assessment"), dict) else None,
            ((payload.get("components") or {}).get("red_flags") or {}).get("highest_severity") if isinstance(payload.get("components"), dict) else None,
        ):
            if candidate:
                return _text(candidate).casefold()
        return None

    def absorb(payload: dict) -> None:
        if not isinstance(payload, dict):
            return
        keys = (payload.get("issuer_id"), payload.get("analysis_ticker"), payload.get("ticker"), payload.get("symbol"))
        signals: dict = {}
        severity = severity_of(payload)
        if severity:
            signals["highest_severity"] = severity
        missing = payload.get("missing_components") or payload.get("missing_information") or []
        if isinstance(missing, list) and missing:
            signals["missing_information"] = list(missing)
        components = payload.get("components") or {}
        if isinstance(components, dict):
            signals["missing_components"] = [name for name, comp in components.items() if isinstance(comp, dict) and comp.get("state") == "unavailable"]
        blockers = payload.get("blocked_decisions") or []
        if blockers:
            signals["decision_impact"] = max(float(_num(signals.get("decision_impact")) or 0.0), 0.7)
        expected = payload.get("expected_return_bounded") or {}
        if isinstance(expected, dict) and expected and not expected.get("available"):
            signals["decision_impact"] = max(float(_num(signals.get("decision_impact")) or 0.0), 0.5)
        if payload.get("recent_material_event") or payload.get("material_event"):
            signals["recent_material_event"] = True
        if signals:
            add(keys, signals)

    if isinstance(assessments, list):
        for row in assessments:
            absorb(row)
    elif isinstance(assessments, dict):
        source_rows = assessments.get("per_issuer") or assessments.get("assessments") or assessments
        if isinstance(source_rows, dict):
            for key, row in source_rows.items():
                if isinstance(row, dict):
                    absorb({**row, "issuer_id": row.get("issuer_id") or key})
        elif isinstance(source_rows, list):
            for row in source_rows:
                absorb(row)
    if isinstance(redflags, dict):
        absorb(redflags)
        per_issuer = redflags.get("per_issuer")
        if isinstance(per_issuer, dict):
            for key, row in per_issuer.items():
                if isinstance(row, dict):
                    absorb({**row, "issuer_id": row.get("issuer_id") or key})
        for key in ("issuers", "assessments"):
            if isinstance(redflags.get(key), list):
                for row in redflags[key]:
                    absorb(row)

    ctx = priority_context or {}
    risk_map = ctx.get("risk_contributions") or ctx.get("risk_by_issuer") or ctx.get("risk_contribution_by_issuer") or {}
    if isinstance(risk_map, dict):
        for key, value in risk_map.items():
            number = _num(value)
            if number is not None:
                add((key,), {"risk_contribution": abs(number)})
    severity_map = ctx.get("severity_by_issuer") or ctx.get("redflag_severity_by_issuer") or {}
    if isinstance(severity_map, dict):
        for key, value in severity_map.items():
            if _text(value):
                add((key,), {"highest_severity": _text(value).casefold()})
    for list_key in ("recent_material_events", "recent_events", "material_events"):
        events = ctx.get(list_key) or []
        if isinstance(events, list):
            for event in events:
                if isinstance(event, dict):
                    add((event.get("issuer_id"), event.get("ticker")), {"recent_material_event": True})
                elif _text(event):
                    add((_text(event),), {"recent_material_event": True})
        elif isinstance(events, dict):
            for key, value in events.items():
                if value:
                    add((key,), {"recent_material_event": True})
    impact_map = ctx.get("decision_impact_by_issuer") or {}
    if isinstance(impact_map, dict):
        for key, value in impact_map.items():
            number = _num(value)
            if number is not None:
                add((key,), {"decision_impact": max(0.0, min(1.0, number))})
            elif value:
                add((key,), {"decision_impact": 1.0})
    missing_map = ctx.get("missing_information_by_issuer") or ctx.get("missing_by_issuer") or {}
    if isinstance(missing_map, dict):
        for key, value in missing_map.items():
            if isinstance(value, list):
                add((key,), {"missing_information": list(value)})
    reuse_map = ctx.get("cross_company_reuse") or ctx.get("shared_factor_counts") or ctx.get("reusability_by_issuer") or {}
    if isinstance(reuse_map, dict):
        for key, value in reuse_map.items():
            number = _num(value)
            if number is not None:
                reuse = max(0.0, min(1.0, number)) if number <= 1.0 else max(0.0, min(1.0, number / 3.0))
            elif isinstance(value, list):
                reuse = max(0.0, min(1.0, len(value) / 3.0))
            elif value:
                reuse = 1.0
            else:
                continue
            add((key,), {"cross_company_reusability": reuse})
    concentration_map = ctx.get("concentration_by_issuer") or {}
    if isinstance(concentration_map, dict):
        for key, value in concentration_map.items():
            number = _num(value)
            if number is not None:
                add((key,), {"concentration": max(0.0, min(1.0, number))})
    return merged


def _context_for(context: dict[str, dict], issuer: dict) -> dict:
    for key in (issuer.get("issuer_id"), issuer.get("ticker"), issuer.get("symbol"), issuer.get("name")):
        text = _text(key)
        if text and (context.get(text.casefold()) or context.get(text.upper())):
            return context.get(text.casefold()) or context.get(text.upper())
    return {}


def _base_total_and_currency(base, base_currency: str | None) -> tuple[float | None, str | None]:
    currency = _text(base_currency) or None
    total: float | None = None
    if isinstance(base, str):
        currency = currency or base
    elif isinstance(base, dict):
        currency = currency or _text(base.get("base_currency") or base.get("currency")) or None
        for field in ("total_nav", "nav", "total_net_assets", "investable_nav", "authoritative_nav"):
            value = _num(base.get(field))
            if value:
                total = value
                break
        totals = base.get("totals") if isinstance(base.get("totals"), dict) else {}
        if total is None:
            value = _num(totals.get("total_net_assets")) or _num(totals.get("total_nav"))
            total = value or None
    return total, currency


def _refresh_selected(refresh_tickers, issuer: dict) -> bool:
    if refresh_tickers is None:
        return False
    if isinstance(refresh_tickers, str):
        if refresh_tickers.casefold() in {"all", "*", "full"}:
            return True
        wanted = {refresh_tickers.casefold()}
    elif isinstance(refresh_tickers, (list, tuple, set)):
        wanted = {_text(value).casefold() for value in refresh_tickers if _text(value)}
        if wanted & {"all", "*", "full"}:
            return True
    else:
        return False
    keys = {_text(issuer.get(field)).casefold() for field in ("issuer_id", "ticker", "symbol", "name", "issuer_name", "isin", "cik", "company_id") if _text(issuer.get(field))}
    keys |= {_normalise_name(issuer.get("name")), _normalise_symbol(issuer.get("ticker") or issuer.get("symbol"))}
    return bool(keys & wanted)


# --------------------------------------------------------------------------------------
# WP4 plan building
# --------------------------------------------------------------------------------------


def _auto_depth(*, relative_weight: float, risk_scaled: float, severity: str | None, recent: bool, decision_impact: float, missing_critical: bool) -> tuple[str, list[str]]:
    reasons: list[str] = []
    deep_triggers: list[str] = []
    if severity in {"critical", "high"}:
        deep_triggers.append(f"red-flag severity {severity} could change eligibility")
    if risk_scaled >= 0.5:
        deep_triggers.append("high risk contribution could change classification/allocation")
    if relative_weight >= 0.10:
        deep_triggers.append("high NAV concentration could change the portfolio decision")
    if recent and (relative_weight >= 0.01 or risk_scaled >= 0.25):
        deep_triggers.append("recent material event could change the thesis")
    if decision_impact >= 0.7 and missing_critical:
        deep_triggers.append("missing decision-critical evidence could change eligibility/valuation")
    if deep_triggers:
        return "deep", deep_triggers
    if relative_weight < 0.01 and risk_scaled < 0.25 and severity in {None, "none", "low"} and not recent:
        return "quick", ["small, understood exposure: quick research suffices unless new evidence emerges"]
    if missing_critical:
        reasons.append("missing decision-critical stages (valuation/red flags/financials)")
    return "standard", reasons or ["standard research for a material unexplored exposure"]


def build_research_plan(
    issuers_or_resolved_positions=None,
    *,
    base=None,
    assessments=None,
    redflags=None,
    cache_root=None,
    analyses_dir=None,
    as_of: str | None = None,
    mode: str = "auto",
    depth: str | None = None,
    budget_eur: float = 0.0,
    refresh_tickers=None,
    priority_context: dict | None = None,
    stale_after_days: int = DEFAULT_STALE_AFTER_DAYS,
    model: str = DEFAULT_MODEL,
    base_currency: str | None = None,
    full_refresh: bool = False,
    resume_state: dict | None = None,
    state_path: str | Path | None = None,
    **kwargs,
) -> dict:
    """Build a deterministic, estimate-only portfolio research plan (WP4).

    ``issuers_or_resolved_positions`` may be a computed portfolio dict, raw position
    rows, resolved-position rows (see ``resolve_positions``), or assessment-style rows;
    identical economic issuers are deduplicated to one research unit. ``base`` may be a
    base-currency string or an investable-base/computed dict used only to derive NAV
    fractions (absolute amounts are never stored in the output). ``mode``/``depth``
    accept ``cached-only``, ``quick``, ``standard``, ``deep`` and ``auto``/``adaptive``.
    Automatic depth escalates only where evidence could materially change eligibility,
    risk classification, expected return, valuation range, allocation, thesis or the
    portfolio decision, and reuses compatible cached evidence (discounted estimates).

    Prioritization combines NAV weight, risk contribution, concentration, staleness,
    missing information, recent material events, red-flag severity, decision impact,
    cross-company reusability and information gain per euro (see module docstring of
    ``_priority_score`` factors on each row). The returned plan is JSON-serializable.
    """
    depth = depth or kwargs.get("research_depth") or kwargs.get("planned_depth")
    stale_after_days = int(kwargs.get("stale_after_days") or stale_after_days or DEFAULT_STALE_AFTER_DAYS)
    if isinstance(issuers_or_resolved_positions, dict) and as_of is None:
        as_of = issuers_or_resolved_positions.get("as_of")
    as_of_text = _date_text(as_of) or datetime.now(UTC).date().isoformat()
    as_of_dt = _as_datetime(as_of_text)
    base_total, currency = _base_total_and_currency(base, base_currency or kwargs.get("base_currency"))
    if currency is None and isinstance(issuers_or_resolved_positions, dict):
        currency = _text(issuers_or_resolved_positions.get("base_currency")) or "EUR"
    context = _context_by_issuer(assessments, redflags, priority_context or {})
    unique, input_stats = _normalise_unique_issuers(issuers_or_resolved_positions, base_total=base_total, as_of_text=as_of_text)
    eligible = [row for row in unique if row["research_eligible"]]
    non_eligible = [row for row in unique if not row["research_eligible"]]
    eligible_total = sum(float(row.get("nav_weight") or 0.0) for row in eligible)

    library = _AnalysisLibrary(Path(analyses_dir) if analyses_dir else DEFAULT_ANALYSES_DIR, cache_root=Path(cache_root) if cache_root else DEFAULT_CACHE_DIR)
    effective_mode = _normalise_mode(mode, depth)
    completed = _resume_completed(resume_state)
    max_risk = max((float(_context_for(context, row).get("risk_contribution") or 0.0) for row in eligible), default=0.0)
    max_weight = max((float(row.get("nav_weight") or 0.0) for row in eligible), default=0.0)

    rows: list[dict] = []
    for issuer in eligible:
        signals = _context_for(context, issuer)
        lookup = library.lookup(issuer, as_of_dt=as_of_dt)
        analysis = lookup.get("analysis")
        present_stages, missing_stages = _stage_presence(analysis if isinstance(analysis, dict) else None)
        context_missing = [str(value) for value in (signals.get("missing_information") or [])] + [str(value) for value in (signals.get("missing_components") or [])]
        analysis_as_of_dt = _analysis_as_of_dt(analysis) if isinstance(analysis, dict) else None
        age_days = None
        if analysis_as_of_dt is not None and as_of_dt is not None:
            age_days = max(0, (as_of_dt.date() - analysis_as_of_dt.date()).days)
        reason_code = lookup.get("reason_code")
        if analysis is not None:
            cache_status = "available_stale" if age_days is not None and age_days > stale_after_days else "available_current"
        elif reason_code == "point_in_time_refused":
            cache_status = "point_in_time_refused"
        elif reason_code in {"legacy_schema", "incompatible_schema", "superseded", "ambiguous_name"}:
            cache_status = reason_code
        elif reason_code == "fund_like_no_company_research":
            cache_status = "incompatible_schema"
        else:
            cache_status = "missing"
        refresh_selected = bool(full_refresh) or _refresh_selected(refresh_tickers, issuer)
        relative_weight = (float(issuer.get("nav_weight") or 0.0) / eligible_total) if eligible_total > 0 else float(issuer.get("nav_weight") or 0.0)
        risk = float(_num(signals.get("risk_contribution")) or 0.0)
        risk_scaled = (risk / max_risk) if max_risk > 0 else 0.0
        severity = _text(signals.get("highest_severity")).casefold() or None
        recent = bool(signals.get("recent_material_event"))
        decision_impact = max(0.0, min(1.0, float(_num(signals.get("decision_impact")) or 0.0)))
        missing_critical = any(stage in missing_stages for stage in ("valuation", "red_flags", "financial_statements"))
        material_trigger = relative_weight >= 0.05 or risk_scaled >= 0.3 or severity in {"high", "critical"} or recent or decision_impact >= 0.5

        depth_reasons: list[str] = []
        needs_refresh = bool(refresh_selected or cache_status in {"available_stale", "missing", "incompatible_schema", "legacy_schema", "superseded", "point_in_time_refused"})
        if effective_mode == "cached_only":
            planned_depth = "cached_only"
            depth_reasons.append("cached-only mode: no new research expenditure")
        elif cache_status == "available_current" and not refresh_selected:
            if effective_mode in _DEPTHS:
                planned_depth = "cached"
                depth_reasons.append("compatible current research reused; use refresh_tickers/full_refresh to re-research")
            elif missing_critical and material_trigger:
                planned_depth, auto_reasons = _auto_depth(
                    relative_weight=relative_weight, risk_scaled=risk_scaled, severity=severity, recent=recent, decision_impact=decision_impact, missing_critical=missing_critical
                )
                depth_reasons = ["current cache is partial for a material exposure; incremental research planned with reuse", *auto_reasons]
                needs_refresh = True
            else:
                planned_depth = "cached"
                depth_reasons.append("compatible current research available")
        elif effective_mode in _DEPTHS:
            planned_depth = effective_mode
            depth_reasons.append(f"explicit {effective_mode} depth requested")
            if refresh_selected:
                depth_reasons.append("selected/full refresh overrides cached research")
        else:
            planned_depth, auto_reasons = _auto_depth(
                relative_weight=relative_weight, risk_scaled=risk_scaled, severity=severity, recent=recent, decision_impact=decision_impact, missing_critical=missing_critical
            )
            depth_reasons = auto_reasons
            if cache_status == "available_stale":
                depth_reasons.append(f"cached research is stale ({age_days} days > {stale_after_days} days)")
            elif refresh_selected:
                depth_reasons.append("selected/full refresh requested")
        if refresh_selected and effective_mode != "cached_only" and planned_depth == "cached":
            planned_depth = "standard"
            depth_reasons.append("selected refresh requested")

        existing_depth_raw = _text(analysis.get("research_depth")).casefold() if isinstance(analysis, dict) else ""
        existing_depth = existing_depth_raw if existing_depth_raw in _DEPTHS else (existing_depth_raw or None)
        reuse_discount = bool(analysis is not None and planned_depth in _DEPTHS)
        estimate = _estimate(planned_depth if planned_depth in _DEPTHS else None, model=model, reuse_discount=reuse_discount)
        is_resume_completed = _text(issuer.get("issuer_id")) in completed
        if is_resume_completed:
            estimate = _estimate(None, model=model, reuse_discount=False)
            needs_refresh = False

        # --- priority score (documented, deterministic) ---
        weight_scaled = (float(issuer.get("nav_weight") or 0.0) / max_weight) if max_weight > 0 else 0.0
        concentration = float(_num(signals.get("concentration")) or 0.0)
        if not concentration:
            concentration = min(relative_weight * 10.0, 1.0)
        if cache_status == "missing" or analysis is None:
            staleness_score = 1.0
        elif age_days is None:
            staleness_score = 0.5
        elif age_days > stale_after_days:
            staleness_score = min(age_days / stale_after_days, 2.0) / 2.0 * 1.5
        else:
            staleness_score = min(age_days / stale_after_days, 1.0) * 0.5
        missing_fraction = len(missing_stages) / len(_STAGE_NAMES) if _STAGE_NAMES else 0.0
        if context_missing:
            missing_fraction = max(missing_fraction, min(len(set(context_missing)) / 5.0, 1.0))
        severity_norm = _SEVERITY_NORM.get(severity or "none", 0.0)
        cross_reuse = max(0.0, min(1.0, float(_num(signals.get("cross_company_reusability")) or 0.0)))
        score_raw = (
            2.0 * weight_scaled
            + 2.0 * risk_scaled
            + 1.0 * concentration
            + 1.5 * min(staleness_score, 1.5)
            + 1.5 * missing_fraction
            + 1.5 * severity_norm
            + (1.0 if recent else 0.0)
            + 1.5 * decision_impact
            + 0.75 * cross_reuse
        )
        cost_eur = float(estimate["cost_eur"] or 0.0)
        priority_score = round(score_raw / (1.0 + cost_eur), 6) if not is_resume_completed else 0.0
        info_gain_per_euro = round(score_raw / (cost_eur + 0.01), 4) if planned_depth in _DEPTHS else None
        reasons: list[str] = []
        if relative_weight >= 0.05:
            reasons.append(f"material NAV weight ({relative_weight:.1%} of research-eligible weight)")
        if risk_scaled >= 0.5:
            reasons.append("high portfolio risk contribution")
        if concentration >= 0.5:
            reasons.append("concentrated exposure")
        if cache_status == "available_stale":
            reasons.append(f"stale research ({age_days} days old)")
        elif cache_status == "missing":
            reasons.append("no compatible cached research")
        elif cache_status != "available_current":
            reasons.append(f"cached research unusable: {cache_status}")
        if missing_stages and analysis is None:
            reasons.append("missing research stages: " + ", ".join(missing_stages[:4]))
        elif missing_critical:
            reasons.append("missing decision-critical stages: " + ", ".join(stage for stage in missing_stages if stage in {"valuation", "red_flags", "financial_statements"}))
        if severity in {"critical", "high"}:
            reasons.append(f"{severity} red-flag severity")
        if recent:
            reasons.append("recent material event")
        if decision_impact >= 0.5:
            reasons.append("evidence could change an eligible portfolio decision")
        if cross_reuse >= 0.5:
            reasons.append("evidence reusable across related issuers/factors")
        if refresh_selected:
            reasons.append("refresh explicitly requested")
        if is_resume_completed:
            reasons.append("already completed in a prior execution (resume state)")

        rows.append(
            {
                "issuer_id": issuer.get("issuer_id"),
                "ticker": issuer.get("ticker"),
                "symbol": issuer.get("symbol"),
                "name": issuer.get("name"),
                "isin": issuer.get("isin"),
                "cik": issuer.get("cik"),
                "company_id": issuer.get("company_id"),
                "nav_weight": round(float(issuer.get("nav_weight") or 0.0), 6),
                "research_eligible_weight": round(relative_weight, 6),
                "position_count": int(issuer.get("position_count") or 1),
                "cache_status": cache_status,
                "schema_status": lookup.get("schema_status") or ("compatible" if analysis is not None else None),
                "cache_match_basis": lookup.get("cache_match_basis"),
                "cache_rejection_reason": reason_code if analysis is None else None,
                "cache_source_label": _source_label(lookup.get("source")),
                "source_kind": lookup.get("source_kind"),
                "analysis_as_of": lookup.get("analysis_as_of"),
                "analysis_age_days": age_days,
                "existing_research_depth": existing_depth,
                "present_stages": present_stages,
                "missing_stages": missing_stages,
                "missing_information": sorted(set(context_missing)),
                "needs_refresh": needs_refresh,
                "refresh_selected": refresh_selected,
                "resume_completed": is_resume_completed,
                "planned_depth": planned_depth,
                "depth_reasons": depth_reasons,
                "priority_score": priority_score,
                "priority_reasons": reasons or ["no elevated research priority"],
                "priority_factors": {
                    "nav_weight_scaled": round(weight_scaled, 6),
                    "risk_contribution": round(risk, 6),
                    "risk_scaled": round(risk_scaled, 6),
                    "concentration": round(concentration, 6),
                    "staleness_score": round(min(staleness_score, 1.5), 6),
                    "missing_fraction": round(missing_fraction, 6),
                    "highest_severity": severity,
                    "recent_material_event": recent,
                    "decision_impact": round(decision_impact, 6),
                    "cross_company_reusability": round(cross_reuse, 6),
                    "information_gain_per_euro": info_gain_per_euro,
                },
                "estimated": estimate,
            }
        )

    rows.sort(key=lambda row: (-float(row.get("priority_score") or 0.0), str(row.get("issuer_id"))))
    budget = float(budget_eur or 0.0)
    remaining_budget = budget
    budget_exhausted = False
    for rank, row in enumerate(rows, start=1):
        row["priority_rank"] = rank
        estimate = row["estimated"]
        cost = float(estimate["cost_eur"] or 0.0)
        if row.get("resume_completed"):
            row["within_budget"] = True
            row["budget_status"] = "resume_completed"
        elif row["planned_depth"] in _DEPTHS:
            if not budget_exhausted and cost <= remaining_budget + 1e-9:
                row["within_budget"] = True
                row["budget_status"] = "planned_within_budget"
                remaining_budget -= cost
            else:
                row["within_budget"] = False
                row["budget_status"] = "deferred_budget"
                budget_exhausted = True
        elif row["planned_depth"] == "cached_only":
            row["within_budget"] = True
            row["budget_status"] = "cached_only_deferred" if row.get("needs_refresh") else "not_required_cached"
        else:
            row["within_budget"] = True
            row["budget_status"] = "not_required_cached"

    def _coverage(predicate) -> float:
        if eligible_total <= 0:
            return 0.0
        return round(sum(float(row.get("nav_weight") or 0.0) for row in rows if predicate(row)) / eligible_total, 6)

    coverage_before = _coverage(lambda row: row["cache_status"] == "available_current")
    coverage_after_planned = _coverage(lambda row: row["cache_status"] == "available_current" or row["planned_depth"] in _DEPTHS)
    coverage_after_budget = _coverage(lambda row: row["cache_status"] == "available_current" or (row["planned_depth"] in _DEPTHS and row.get("within_budget")))
    planned_rows = [row for row in rows if row["planned_depth"] in _DEPTHS]
    within_rows = [row for row in planned_rows if row.get("within_budget")]
    summary = {
        "mode": effective_mode,
        "depth_mode": effective_mode,
        "as_of": as_of_text,
        "base_currency": currency,
        "budget_eur": round(budget, 6),
        "remaining_budget_eur": round(remaining_budget, 6),
        "model": model,
        "stale_after_days": stale_after_days,
        "input_rows": input_stats.get("input_rows", 0),
        "unique_issuers": len(unique),
        "research_eligible_issuers": len(eligible),
        "non_research_eligible_issuers": len(non_eligible),
        "already_available_count": sum(1 for row in rows if row["cache_status"] == "available_current"),
        "available_stale_count": sum(1 for row in rows if row["cache_status"] == "available_stale"),
        "missing_count": sum(1 for row in rows if row["cache_status"] == "missing"),
        "incompatible_count": sum(1 for row in rows if row["cache_status"] in {"incompatible_schema", "legacy_schema", "superseded", "point_in_time_refused", "ambiguous_name"}),
        "needs_refresh_count": sum(1 for row in rows if row.get("needs_refresh")),
        "planned_research_count": len(planned_rows),
        "planned_within_budget_count": len(within_rows),
        "resume_completed_count": sum(1 for row in rows if row.get("resume_completed")),
        "refresh_tickers": "all"
        if full_refresh
        else (sorted(str(v) for v in refresh_tickers) if isinstance(refresh_tickers, (list, tuple, set)) else (str(refresh_tickers) if refresh_tickers else [])),
        "nav_coverage_before": coverage_before,
        "nav_coverage_after_planned": coverage_after_planned,
        "nav_coverage_after_budget": coverage_after_budget,
        "expected_nav_coverage_improvement": round(coverage_after_planned - coverage_before, 6),
        "expected_nav_coverage_improvement_within_budget": round(coverage_after_budget - coverage_before, 6),
        "coverage_denominator": "research_eligible_weight",
        "estimated_provider_requests": sum(int(row["estimated"]["provider_requests"]) for row in planned_rows),
        "estimated_ai_calls": sum(int(row["estimated"]["ai_calls"]) for row in planned_rows),
        "estimated_input_tokens": sum(int(row["estimated"]["input_tokens"]) for row in planned_rows),
        "estimated_output_tokens": sum(int(row["estimated"]["output_tokens"]) for row in planned_rows),
        "estimated_total_tokens": sum(int(row["estimated"]["total_tokens"]) for row in planned_rows),
        "estimated_expenditure_eur": round(sum(float(row["estimated"]["cost_eur"]) for row in planned_rows), 6),
        "estimated_expenditure_within_budget_eur": round(sum(float(row["estimated"]["cost_eur"]) for row in within_rows), 6),
        "library_diagnostics": library.diagnostics(),
    }
    remaining_priorities = [row["issuer_id"] for row in rows if row["planned_depth"] in _DEPTHS and not row.get("within_budget")]
    ordered_completed = {str(key): dict(value) for key, value in completed.items()}
    resume_state_out = {"schema": RESUME_SCHEMA, "completed": ordered_completed}
    plan = {
        "schema": PLAN_SCHEMA,
        "version": 1,
        "mode": effective_mode,
        "as_of": as_of_text,
        "base_currency": currency,
        "budget_eur": round(budget, 6),
        "summary": summary,
        "issuers": rows,
        "remaining_priorities": remaining_priorities,
        "resume_state": resume_state_out,
    }
    if state_path:
        save_research_state(resume_state_out, state_path)
    return plan


# --------------------------------------------------------------------------------------
# WP4 execution
# --------------------------------------------------------------------------------------


def _fallback_research_depth(item: dict, plan: dict) -> str:
    """Depth to use when a plan row that was cached at planning time needs live research at execution.

    Preserves an explicitly requested depth when derivable from the row or the plan
    mode (e.g. a ``deep`` plan whose cached issuer disappeared); ``auto``/``cached_only``
    plans fall back to ``standard``.
    """
    for key in ("research_depth", "requested_depth", "original_planned_depth"):
        value = _text(item.get(key)).casefold()
        if value in _DEPTHS:
            return value
    summary = plan.get("summary") if isinstance(plan.get("summary"), dict) else {}
    for value in (plan.get("mode"), summary.get("depth_mode"), summary.get("mode")):
        text = _text(value).casefold()
        if text in _DEPTHS:
            return text
    return "standard"


def _issuer_stub_from_plan_row(row: dict) -> dict:
    return {
        "issuer_id": row.get("issuer_id"),
        "ticker": row.get("ticker"),
        "symbol": row.get("symbol") or row.get("ticker"),
        "name": row.get("name"),
        "issuer_name": row.get("name"),
        "isin": row.get("isin"),
        "cik": row.get("cik"),
        "company_id": row.get("company_id"),
        "asset_class": "equity",
        "research_eligible": True,
    }


def execute_research_plan(
    plan: dict,
    *,
    offline: bool = True,
    ai_client=None,
    cache_root=None,
    analyses_dir=None,
    as_of: str | None = None,
    budget_eur: float | None = None,
    acquire_fn=None,
    state_path: str | Path | None = None,
    resume_state: dict | None = None,
    skip_governance: bool = True,
    resolve_ticker=None,
    issuer_resolver=None,
    max_workers: int = 1,
) -> dict:
    """Execute a research plan in priority order with isolation and a budget cap.

    Only issuers whose planned depth is ``quick``/``standard``/``deep`` trigger new
    research, and only when ``offline`` is false. Offline execution re-checks the cache
    library and never calls the network or an AI provider. ``acquire_fn(issuer)`` may be
    injected for deterministic testing/integration; by default the existing
    ``_acquire_analyses`` chain is reused per issuer so one failure never discards the
    successes of the others. Booked spend uses the plan's deterministic estimates, so
    budget exhaustion is reproducible. No shared caches are deleted.
    """
    plan = plan or {}
    items = [row for row in (plan.get("issuers") or []) if isinstance(row, dict)]
    items.sort(key=lambda row: (int(row.get("priority_rank") or 999999), str(row.get("issuer_id"))))
    as_of_text = _date_text(as_of) or _date_text(plan.get("as_of")) or datetime.now(UTC).date().isoformat()
    as_of_dt = _as_datetime(as_of_text)
    effective_budget = float(budget_eur) if budget_eur is not None else float(_num(plan.get("budget_eur")) or 0.0)
    initial_completed = _resume_completed(resume_state) or _resume_completed(plan.get("resume_state"))
    completed: dict[str, dict] = dict(initial_completed)
    library = _AnalysisLibrary(Path(analyses_dir) if analyses_dir else DEFAULT_ANALYSES_DIR, cache_root=Path(cache_root) if cache_root else DEFAULT_CACHE_DIR)

    rows: list[dict] = []
    outcomes: dict[str, dict] = {}
    analyses: dict[str, dict] = {}
    spent_estimate = 0.0
    budget_blocked = False

    for item in items:
        issuer_id = _text(item.get("issuer_id"))
        stub = _issuer_stub_from_plan_row(item)
        planned_depth = _text(item.get("planned_depth")) or "cached"
        original_planned_depth = planned_depth
        # Depth actually requested for any live research on this issuer. Preserve an
        # explicit quick/standard/deep plan depth verbatim (never blindly overwrite
        # e.g. deep with standard); only the cache-disappeared fallback for a
        # cached/other row derives a depth from the plan request, defaulting to
        # standard for auto/cached-only plans.
        effective_research_depth = original_planned_depth if original_planned_depth in _DEPTHS else _fallback_research_depth(item, plan)
        estimated_cost = float((item.get("estimated") or {}).get("cost_eur") or 0.0)
        row: dict = {
            "issuer_id": issuer_id,
            "ticker": item.get("ticker"),
            "planned_depth": planned_depth,
            "research_depth": planned_depth if planned_depth in _DEPTHS else None,
            "estimated_cost_eur": round(estimated_cost, 6),
            "source_label": item.get("cache_source_label"),
            "cache_match_basis": item.get("cache_match_basis"),
            "schema_status": item.get("schema_status"),
            "analysis_as_of": item.get("analysis_as_of"),
            "limitation": None,
        }
        try:
            if _text(issuer_id) in completed and _text(issuer_id) not in analyses:
                prior = completed.get(_text(issuer_id)) or {}
                if prior.get("status") in {"cached", "researched", "cached_reused", "acquired"}:
                    # Preserve key presence: an explicit research_depth (including
                    # None for statements-only) is authoritative; only fall back
                    # to planned_depth when the key is absent.
                    has_explicit_depth = "research_depth" in prior
                    prior_depth = prior.get("research_depth") if has_explicit_depth else prior.get("planned_depth")
                    prior_acquisition_kind = _text(prior.get("acquisition_kind")).casefold() or None
                    prior_is_statements_only = prior_acquisition_kind == "statements_only" or _text(prior.get("source_label")).casefold() in {
                        "statements_only",
                        "sec_statements",
                    }
                    if prior_is_statements_only:
                        resumed_depth = None
                        prior_acquisition_kind = "statements_only"
                    elif _text(prior_depth).casefold() in _DEPTHS:
                        resumed_depth = _text(prior_depth).casefold()
                    elif has_explicit_depth:
                        resumed_depth = None
                    else:
                        resumed_depth = row.get("research_depth")
                    row.update(
                        {
                            "status": "skipped_completed",
                            "research_depth": resumed_depth,
                            "acquisition_kind": prior_acquisition_kind or row.get("acquisition_kind"),
                            "source_label": prior.get("source_label") or row["source_label"],
                            "cache_match_basis": prior.get("cache_match_basis") or row["cache_match_basis"],
                            "schema_status": prior.get("schema_status") or row["schema_status"],
                            "analysis_as_of": prior.get("analysis_as_of") or row["analysis_as_of"],
                        }
                    )
                    rows.append(row)
                    outcomes[issuer_id] = {
                        "status": row["status"],
                        "analysis_available": False,
                        "resumed_from_state": True,
                        "research_depth": row.get("research_depth"),
                        "acquisition_kind": row.get("acquisition_kind"),
                    }
                    continue
            if planned_depth not in _DEPTHS:
                lookup = library.lookup(stub, as_of_dt=as_of_dt)
                if lookup.get("analysis") is not None:
                    analyses[issuer_id] = lookup["analysis"]
                    row.update(
                        {
                            "status": "cached",
                            "source_label": _source_label(lookup.get("source")),
                            "cache_match_basis": lookup.get("cache_match_basis"),
                            "schema_status": lookup.get("schema_status"),
                            "analysis_as_of": lookup.get("analysis_as_of"),
                        }
                    )
                    completed[issuer_id] = {
                        "status": "cached",
                        "planned_depth": planned_depth,
                        "research_depth": row.get("research_depth"),
                        "source_label": row["source_label"],
                        "cache_match_basis": row["cache_match_basis"],
                        "schema_status": row["schema_status"],
                        "analysis_as_of": row["analysis_as_of"],
                    }
                elif planned_depth == "cached_only":
                    row.update({"status": "deferred_cached_only", "limitation": lookup.get("reason") or "cached-only mode: no compatible cached research available"})
                elif offline:
                    row.update({"status": "deferred_offline", "limitation": lookup.get("reason") or "offline mode: no current cached company analysis was available"})
                else:
                    # Cache changed since planning: fall through to live acquisition below.
                    # Use the originally requested plan depth when derivable (an explicit
                    # quick/standard/deep row depth, or a quick/standard/deep plan mode);
                    # auto/cached-only plans fall back to standard. An explicit deep is
                    # never blindly overwritten with standard.
                    planned_depth = effective_research_depth
                    row["planned_depth"] = planned_depth
                    row["research_depth"] = planned_depth
                    # Cache disappeared after planning: the row was costed as cached
                    # (0.0), so recompute the live-research estimate before the budget
                    # check below can (or cannot) defer this issuer.
                    fallback_estimate = _estimate(planned_depth, model=plan.get("model") or DEFAULT_MODEL, reuse_discount=False)
                    estimated_cost = float(fallback_estimate.get("cost_eur") or 0.0)
                    row["estimated_cost_eur"] = round(estimated_cost, 6)
                    row["estimated"] = fallback_estimate
                    raise _ResearchNeeded()
                rows.append(row)
                outcomes[issuer_id] = {
                    "status": row["status"],
                    "analysis_available": row["status"] == "cached",
                    "research_depth": row.get("research_depth"),
                    "source_label": row.get("source_label"),
                    "cache_match_basis": row.get("cache_match_basis"),
                    "schema_status": row.get("schema_status"),
                    "analysis_as_of": row.get("analysis_as_of"),
                    "limitation": row.get("limitation"),
                }
                continue
            if planned_depth in _DEPTHS:
                raise _ResearchNeeded()
        except _ResearchNeeded:
            pass
        except Exception as exc:  # per-issuer isolation for the cached path
            row.update({"status": "failed", "limitation": f"{type(exc).__name__}: {exc}"})
            rows.append(row)
            outcomes[issuer_id] = {"status": "failed", "analysis_available": False, "research_depth": row.get("research_depth"), "limitation": row["limitation"]}
            continue

        # --- research path (planned quick/standard/deep, or cache disappeared) ---
        if offline:
            row.update({"status": "deferred_offline", "limitation": "offline mode: planned research not executed; issuer remains explicitly unassessed for the missing/stale stages"})
            rows.append(row)
            outcomes[issuer_id] = {"status": row["status"], "analysis_available": False, "research_depth": row.get("research_depth"), "limitation": row["limitation"]}
            continue
        if budget_blocked or spent_estimate + estimated_cost > effective_budget + 1e-9:
            budget_blocked = True
            row.update({"status": "deferred_budget", "limitation": f"budget exhausted: estimated spend would exceed the EUR {effective_budget:.6f} cap; completed work is preserved"})
            rows.append(row)
            outcomes[issuer_id] = {"status": row["status"], "analysis_available": False, "research_depth": row.get("research_depth"), "limitation": row["limitation"]}
            continue
        try:
            if acquire_fn is not None:
                outcome = acquire_fn(stub)
            else:
                single = _acquire_analyses(
                    [stub],
                    analyses_dir=Path(analyses_dir) if analyses_dir else DEFAULT_ANALYSES_DIR,
                    cache_root=Path(cache_root) if cache_root else DEFAULT_CACHE_DIR,
                    as_of_text=as_of_text,
                    offline=False,
                    ai_client=ai_client,
                    budget_eur=max(0.0, effective_budget - spent_estimate),
                    skip_governance=skip_governance,
                    max_workers=1,
                    resolve_ticker=resolve_ticker,
                    issuer_resolver=issuer_resolver,
                    force_refresh=bool(
                        item.get("needs_refresh") or item.get("refresh_selected") or item.get("cache_status") == "available_stale"
                    ),
                    research_depth=planned_depth if planned_depth in _DEPTHS else effective_research_depth,
                )
                outcome = single.get(issuer_id) or {}
        except Exception as exc:
            spent_estimate += estimated_cost
            row.update({"status": "failed", "limitation": f"{type(exc).__name__}: {exc}; issuer is unassessed, not healthy"})
            rows.append(row)
            outcomes[issuer_id] = {"status": "failed", "analysis_available": False, "research_depth": row.get("research_depth"), "limitation": row["limitation"]}
            continue
        spent_estimate += estimated_cost
        analysis = outcome.get("analysis") if isinstance(outcome, dict) else None
        if analysis is not None:
            analyses[issuer_id] = analysis
            status = "researched" if outcome.get("auto_analyzed") else "cached_reused"
            if outcome.get("source") == "live_analysis":
                status = "researched"
            reported_depth = _text(outcome.get("research_depth")).casefold()
            acquisition_kind = _text(outcome.get("acquisition_kind")).casefold() or None
            statements_only = (
                acquisition_kind == "statements_only"
                or _text(outcome.get("source")).casefold() in {"statements_only", "sec_statements"}
                or (isinstance(analysis, dict) and _text(analysis.get("mode")).casefold() == "statements_only")
            )
            if statements_only:
                # Deterministic statements acquisition ran no AI research; never label
                # it with the planned (e.g. deep) research depth.
                used_research_depth = None
                acquisition_kind = "statements_only"
            elif reported_depth in _DEPTHS:
                used_research_depth = reported_depth
            elif "research_depth" in outcome:
                # An explicit research_depth field (including None) is authoritative;
                # do not substitute the planned depth for it.
                used_research_depth = None
            elif status == "researched":
                # Injected acquire_fn outcomes may not report a depth; the depth actually
                # requested/passed for this issuer is the planned (or fallback) depth.
                used_research_depth = planned_depth if planned_depth in _DEPTHS else effective_research_depth
            else:
                used_research_depth = None
            row.update(
                {
                    "status": status,
                    "research_depth": used_research_depth,
                    "acquisition_kind": acquisition_kind,
                    "source_label": _source_label(outcome.get("source")),
                    "cache_match_basis": outcome.get("cache_match_basis") or row.get("cache_match_basis"),
                    "schema_status": outcome.get("schema_status") or row.get("schema_status"),
                    "analysis_as_of": outcome.get("analysis_as_of") or _date_text(analysis.get("as_of")) if isinstance(analysis, dict) else row.get("analysis_as_of"),
                    "limitation": outcome.get("limitation"),
                }
            )
            completed[issuer_id] = {
                "status": status,
                "planned_depth": planned_depth,
                "research_depth": row.get("research_depth"),
                "acquisition_kind": row.get("acquisition_kind"),
                "source_label": row["source_label"],
                "cache_match_basis": row["cache_match_basis"],
                "schema_status": row["schema_status"],
                "analysis_as_of": row["analysis_as_of"],
            }
        else:
            row.update(
                {
                    "status": "failed",
                    "research_depth": planned_depth if planned_depth in _DEPTHS else effective_research_depth,
                    "limitation": outcome.get("limitation") if isinstance(outcome, dict) else "acquisition returned no analysis",
                    "cache_match_basis": (outcome.get("cache_match_basis") if isinstance(outcome, dict) else None) or row.get("cache_match_basis"),
                    "schema_status": (outcome.get("schema_status") if isinstance(outcome, dict) else None) or row.get("schema_status"),
                }
            )
        rows.append(row)
        outcomes[issuer_id] = {
            "status": row["status"],
            "analysis_available": analysis is not None,
            "research_depth": row.get("research_depth"),
            "acquisition_kind": row.get("acquisition_kind"),
            "source_label": row.get("source_label"),
            "cache_match_basis": row.get("cache_match_basis"),
            "schema_status": row.get("schema_status"),
            "analysis_as_of": row.get("analysis_as_of"),
            "limitation": row.get("limitation"),
        }

    counts: dict[str, int] = {}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    remaining = [row["issuer_id"] for row in rows if str(row.get("status") or "").startswith("deferred")]
    if counts.get("deferred_budget"):
        overall_status = "budget_exhausted"
    elif counts.get("failed") or remaining:
        overall_status = "partial"
    else:
        overall_status = "complete"
    resume_out = {"schema": RESUME_SCHEMA, "completed": completed}
    if state_path:
        save_research_state(resume_out, state_path)
    return {
        "schema": EXECUTION_SCHEMA,
        "version": 1,
        "status": overall_status,
        "offline": bool(offline),
        "as_of": as_of_text,
        "budget_eur": round(effective_budget, 6),
        "estimated_spent_eur": round(spent_estimate, 6),
        "summary": {
            "issuers": len(rows),
            "attempted": len(rows),
            "succeeded": sum(1 for row in rows if row["status"] in {"cached", "researched", "cached_reused", "skipped_completed"}),
            "failed": counts.get("failed", 0),
            "cached": counts.get("cached", 0) + counts.get("cached_reused", 0),
            "researched": counts.get("researched", 0),
            "deferred_offline": counts.get("deferred_offline", 0),
            "deferred_budget": counts.get("deferred_budget", 0),
            "deferred_cached_only": counts.get("deferred_cached_only", 0),
            "skipped_completed": counts.get("skipped_completed", 0),
            "by_status": counts,
        },
        "issuers": rows,
        "remaining_priorities": remaining,
        "outcomes": outcomes,
        "analyses": analyses,
        "resume_state": resume_out,
        "resume_token": resume_out,
    }


class _ResearchNeeded(Exception):
    """Internal control flow: this issuer needs the live-research path."""


__all__ = [
    "DEFAULT_MODEL",
    "DEFAULT_STALE_AFTER_DAYS",
    "EXECUTION_SCHEMA",
    "PLAN_SCHEMA",
    "RESUME_SCHEMA",
    "build_research_plan",
    "execute_research_plan",
    "load_research_state",
    "save_research_state",
]
