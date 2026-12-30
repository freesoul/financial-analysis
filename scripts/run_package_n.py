#!/usr/bin/env python
"""Package N acceptance runner for Milestone 7.2G.

Runs the unified ``analyze_ticker`` pipeline in-process for a ticker x research-depth matrix with
one shared ``OpenAIClient``/cache so caching compounds across runs and a hard total AI budget is
enforced. Per-run results are reduced to a compact record (the full analysis result is multi-MB and
is never written to the artifacts). The runner writes one JSON artifact and one Markdown report
covering the run matrix, depth benefit, valuation attribution, the ten Package N acceptance checks,
known-vs-unseen scope, and budget accounting.

Usage::

    python scripts/run_package_n.py --tickers NFLX,ADBE,JPM,KO \\
        --depths quick,standard,deep --as-of 2026-12-20T00:00:00Z \\
        --cache-dir .cache/invest/analyze \\
        --budget-per-run 0.6 --total-budget 4.0 \\
        --out-json /tmp/kilo/package_n.json --out-md /tmp/kilo/package_n.md

Budget enforcement (two layers):

* The shared client is constructed with ``budget_eur=--total-budget``; the client itself refuses a
  call whose worst-case reserve would exceed the cap and raises ``BudgetExceededError``.
* Before every run the runner reads ``client.spent_eur``. If ``spent_eur + --budget-per-run`` would
  exceed ``--total-budget`` (or the spent amount already reached the cap), no further run is
  started: the next planned run is recorded with ``status="budget_exhausted"`` and the remaining
  plan is listed under ``unattempted_runs``. The ceiling is never exceeded.

Acceptance-check rules (also serialized into the JSON artifact under
``acceptance_check_rules`` and printed in the Markdown report):

* ``financial_freshness``: pass when ``financial_freshness.status`` is ``current_within_anchor`` or
  ``newer_earnings_release_incorporated_preliminary``; partial when a status is recorded but the
  anchor may understate the latest period; refused when no status was recorded.
* ``guidance_utilization``: pass when guidance is available and at least one commitment was compared
  to the forecast (``agree`` or ``differ``); partial when guidance is available but no comparable
  comparison exists; refused when guidance is unavailable.
* ``management_quality``: pass ``high``; partial ``medium``; refused ``low``/``unknown``.
* ``economic_dependencies``: pass when at least one quantitative dependency edge exists; partial
  when only qualitative edges exist; refused when none are recorded.
* ``quantitative_transmission``: pass when at least one dependency is confirmed to affect valuation;
  partial when quantified edges exist but none reaches the valuation; refused when no quantified
  edge exists.
* ``source_relevance``: pass with at least one verified news event and no conflicting evidence;
  partial with single-source/conflicting/discovery-only evidence; refused with no relevant evidence.
* ``industry_specific_accounting``: n/a for the ``general`` archetype (no bridge needed); pass when
  the bridge applies to the forecast and the FCFF counterfactual verification passed; refused when
  verification failed; partial when a specialized bridge is advertised but not applied or not
  verified.
* ``valuation_uncertainty``: refused when no base value was produced; pass when a justified point
  estimate exists and the overall confidence score is >= 50; partial for conditional estimates or a
  justified estimate with a lower confidence score.
* ``red_flag_coverage``: n/a when not applicable; pass when ``fully_assessed`` or the assessed
  fraction is >= 0.75; partial when ``partially_assessed`` or >= 0.50; refused otherwise.
* ``generalization``: multidimensional per-ticker verdict (see ``GENERALIZATION_SUBCHECK_RULES``)
  over ten deterministic sub-checks. Overall pass requires the core sub-checks (issuer identity,
  classification, valuation-template applicable-or-honest-refusal, evidence grounding, honest
  refusal) to pass and no supporting sub-check to be partial/refused; a numeric value alone is
  never a pass.

Attribution only lists applied causes: guidance available *and compared*, a driver forecast actually
applied (not merely available), an accounting bridge that both applies to the forecast and passed
the FCFF counterfactual verification, incorporated preliminary freshness, a canonical classification
change, and a changed scenario double-count status. When the value changed but no applied cause
explains it, ``unexplained`` is set and no cause is invented. The accounting bridge is never named
unless ``applies_to_forecast`` is true.

Markdown is rendered from the same ``report`` dict as the JSON and ``assert_report_consistency``
re-derives the MD-visible facts (per-ticker generalization verdict, base values, applied causes) to
fail loudly on disagreement. ``implementation_fingerprint`` hashes the production source bytes and
git HEAD for provenance (``--fingerprint-out`` freezes it before a blind run).

The module is deliberately import-safe: production pipeline imports happen inside
``run_batch``/``_load_pipeline``, so the pure helpers can be unit-tested offline.
"""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEPTH_ORDER = {"quick": 0, "standard": 1, "deep": 2}
CHECK_NAMES = (
    "financial_freshness",
    "guidance_utilization",
    "management_quality",
    "economic_dependencies",
    "quantitative_transmission",
    "source_relevance",
    "industry_specific_accounting",
    "valuation_uncertainty",
    "red_flag_coverage",
    "generalization",
)
GENERALIZATION_SUBCHECK_NAMES = (
    "issuer_identity_correct",
    "classification_appropriate",
    "financial_statements_consistent",
    "accounting_treatment_appropriate",
    "operating_driver_discovery",
    "research_completeness",
    "valuation_template_applicable",
    "evidence_grounding",
    "honest_refusal",
    "no_ticker_specific_logic",
)
GENERALIZATION_CORE_CHECKS = (
    "issuer_identity_correct",
    "classification_appropriate",
    "valuation_template_applicable",
    "evidence_grounding",
    "honest_refusal",
)
GENERALIZATION_SUBCHECK_RULES = {
    "issuer_identity_correct": (
        "pass: ticker/CIK/name present and consistent; partial: identity present but incomplete; refused: identity ticker contradicts the record; na: identity fields absent from the compact record."
    ),
    "classification_appropriate": (
        "pass: archetype present, not the evidence-free default fallback, canonical archetype recorded; "
        "partial: default operating-company fallback without evidence or canonical archetype missing; refused: no archetype."
    ),
    "financial_statements_consistent": (
        "pass: some statement data present and freshness status recorded without contradiction; "
        "partial: statements present but freshness status missing; refused: no statement data or a preliminary/anchor contradiction."
    ),
    "accounting_treatment_appropriate": (
        "pass: general archetype or coherent applies/verification state; "
        "partial: canonical mismatch or a non-coherent applies/verification state; refused: no bridge assessment or verification_failed."
    ),
    "operating_driver_discovery": (
        "pass: operating-KPI driver_count > 0 (financial observations alone do not count); partial: drivers reported available but driver_count == 0; refused: no operating drivers extracted."
    ),
    "research_completeness": (
        "pass: some gaps resolved and resolved/(resolved+remaining) >= 0.5 (or nothing remains); "
        "partial: some resolved below 0.5, or only no_route remain; "
        "refused: research-loop artifact missing or remaining gaps with open routes; na: no gaps registered."
    ),
    "valuation_template_applicable": "pass: a base value was produced OR an explicit refusal carries a reason; refused: silent failure (no value and no reason).",
    "evidence_grounding": "pass: evidence records and news counts present; partial: only one of the two; refused: neither.",
    "honest_refusal": "pass: every refusal site (valuation, research, drivers, bridge verification) carries a reason; refused: any silent refusal.",
    "no_ticker_specific_logic": (
        "verified_by_guard: static, delegated to "
        "tests/analysis/test_generic_analysis.py::test_production_pipeline_modules_have_no_ticker_specific_business_logic "
        "and tests/analysis/test_generalization.py."
    ),
}
GENERALIZATION_OVERALL_RULE = (
    "pass: core sub-checks (issuer identity, classification, valuation template applicable-or-honest-refusal, evidence grounding, honest refusal) "
    "pass, no supporting sub-check is partial/refused, and the run produced a value or an explicit reasoned refusal; "
    "partial: core holds but a supporting sub-check is partial/refused; refused: run failed/malformed or a core sub-check refused. A numeric value alone is never a pass."
)
ACCEPTANCE_CHECK_RULES = {
    "financial_freshness": "pass: current_within_anchor or newer_earnings_release_incorporated_preliminary; partial: another recorded status or anchor_may_understate; refused: no freshness status.",
    "guidance_utilization": "pass: guidance available and >=1 comparable (agree/differ) comparison; partial: available but no comparable comparison; refused: guidance unavailable.",
    "management_quality": "pass: high; partial: medium; refused: low or unknown (insufficient evidence).",
    "economic_dependencies": "pass: >=1 quantitative dependency edge; partial: only qualitative edges; refused: none recorded.",
    "quantitative_transmission": "pass: >=1 dependency confirmed affecting valuation; partial: quantified edges but none confirmed in valuation; refused: no quantified edge.",
    "source_relevance": "pass: >=1 verified news event and no conflicting evidence; partial: single-source/conflicting/discovery-only evidence; refused: no relevant evidence.",
    "industry_specific_accounting": (
        "n/a: general archetype (no bridge needed); pass: bridge applies to forecast and counterfactual verification passed; "
        "refused: verification_failed; partial: specialized bridge not applied or not verified."
    ),
    "valuation_uncertainty": "refused: no base value; pass: justified point estimate and confidence score >= 50; partial: conditional/unjustified estimate or justified estimate with score < 50.",
    "red_flag_coverage": "n/a: not_applicable; pass: fully_assessed or assessed fraction >= 0.75; partial: partially_assessed or >= 0.50; refused: unassessed/insufficient evidence.",
    "generalization": GENERALIZATION_OVERALL_RULE,
}
FINGERPRINT_FILES = (
    "src/invest/analysis/classification.py",
    "src/invest/analysis/accounting.py",
    "src/invest/analysis/guidance.py",
    "src/invest/analysis/operating_drivers.py",
    "src/invest/analysis/research_loop.py",
    "src/invest/analysis/news.py",
    "src/invest/analysis/geopolitical.py",
    "src/invest/analysis/orchestrator.py",
    "src/invest/analysis/financials.py",
    "src/invest/valuation/methods.py",
)
DEFAULT_PRIOR_SPEND_EUR = 0.40
DEFAULT_OUT_DIR = ROOT / ".cache" / "invest" / "package_n"


class ReportConsistencyError(RuntimeError):
    """Raised when the Markdown report disagrees with the report dict it was rendered from."""


# ---------------------------------------------------------------------------
# Small extraction helpers
# ---------------------------------------------------------------------------
def split_csv(value) -> list[str]:
    """Split a comma-separated argument into stripped non-empty items."""
    return [item.strip() for item in str(value or "").split(",") if item.strip()]


def parse_as_of(value: str | None) -> datetime | None:
    """Parse an ISO-8601 cutoff into UTC; require an explicit timezone when supplied."""
    if value in (None, ""):
        return None
    parsed = datetime.fromisoformat(str(value))
    if parsed.tzinfo is None:
        raise ValueError("--as-of requires an explicit timezone (for example 2026-12-20T00:00:00Z)")
    return parsed.astimezone(UTC)


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _list(value) -> list:
    return value if isinstance(value, list) else []


def _number(value) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _int(value, default: int = 0) -> int:
    if isinstance(value, bool):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _trim(value, limit: int = 200) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= limit else text[: limit - 3].rstrip() + "..."


def _eligibility_status(eligibility) -> str:
    eligibility = _dict(eligibility)
    if not eligibility:
        return "unknown"
    if eligibility.get("eligible") is True:
        return "eligible"
    if eligibility.get("eligible_for_portfolio_risk_analysis"):
        return "portfolio_risk_only"
    if eligibility.get("manual_review_required"):
        return "manual_review"
    return "ineligible"


# ---------------------------------------------------------------------------
# Provenance fingerprint
# ---------------------------------------------------------------------------
def _git_head(root: Path) -> str:
    try:
        result = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=False, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    head = result.stdout.strip()
    return head if result.returncode == 0 and head else "unknown"


def implementation_fingerprint(root: Path | None = None, files=None, git_head: str | None = None) -> dict:
    """Hash the production source bytes plus git HEAD into a stable provenance fingerprint.

    ``files`` may be an explicit subset of paths (relative to ``root``) for tests; missing files are
    recorded as ``"missing"`` instead of aborting. The digest is sha256 over the ordered
    ``git_head`` + per-file digest lines, so identical bytes always produce an identical digest.
    """
    root = Path(root) if root else ROOT
    paths = tuple(files) if files else FINGERPRINT_FILES
    head = git_head if git_head is not None else _git_head(root)
    digests = {}
    for relative in paths:
        try:
            digests[relative] = hashlib.sha256((root / relative).read_bytes()).hexdigest()
        except OSError:
            digests[relative] = "missing"
    payload = "\n".join([f"git_head:{head}", *(f"{relative}:{digests[relative]}" for relative in paths)])
    return {
        "algorithm": "sha256",
        "sha256": hashlib.sha256(payload.encode("utf-8")).hexdigest(),
        "git_head": head,
        "files": digests,
    }


# ---------------------------------------------------------------------------
# Compact per-run record
# ---------------------------------------------------------------------------
def extract_run_record(result, ticker: str, depth: str, *, cost_eur: float = 0.0, order: int | None = None) -> dict:
    """Reduce a full ``analyze_ticker`` result to the compact Package N record.

    Only explicitly listed fields are copied; the multi-MB result body (evidence, valuation,
    financial package, forecasts, ...) is never included. Missing sections map to explicit
    ``None``/``False``/``0`` values where the acceptance rules need a deterministic input.
    """
    result = _dict(result)
    profile = _dict(result.get("profile"))
    classification = _dict(profile.get("classification"))
    ambiguity = _dict(classification.get("ambiguity"))
    freshness = _dict(_dict(result.get("financial_data_quality")).get("financial_freshness"))
    guidance = _dict(result.get("management_guidance"))
    comparison = _dict(guidance.get("comparison_summary"))
    drivers = _dict(result.get("operating_drivers"))
    driver_coverage = _dict(drivers.get("coverage"))
    driver_counts = _dict(drivers.get("counts"))
    operating_kpis = _int(driver_counts.get("operating_kpis", drivers.get("driver_count")))
    financial_observations = _int(driver_counts.get("financial_observations", drivers.get("financial_observations")))
    geopolitical = _dict(result.get("geopolitical_exposure"))
    geo_coverage = _dict(geopolitical.get("coverage"))
    news = _dict(result.get("news_evidence_assessment"))
    bridge = _dict(result.get("accounting_bridge"))
    verification = _dict(result.get("accounting_bridge_verification"))
    redflag = _dict(result.get("redflag_coverage")) or _dict(_dict(result.get("red_flags")).get("coverage"))
    research_loop = _dict(result.get("research_loop"))
    dependencies = _dict(result.get("dependencies"))
    dependency_coverage = _dict(dependencies.get("coverage"))
    valuation_model = _dict(result.get("valuation_model"))
    confidence = _dict(result.get("confidence"))
    point_in_time = _dict(result.get("point_in_time"))
    identity = _dict(result.get("identity"))
    company_inputs = _dict(_dict(result.get("financial_package")).get("company_inputs"))
    actuals = _dict(company_inputs.get("actuals"))
    history_rows = _list(company_inputs.get("history"))
    evidence_summary = _dict(result.get("evidence_summary"))
    valuation = _dict(result.get("valuation"))
    reliability = _dict(result.get("valuation_reliability"))
    forecast = _dict(result.get("forecast"))
    driver_meta = _dict(_dict(forecast.get("ai_validation")).get("operating_driver_forecast"))

    refusal_reasons = []
    for source in (valuation.get("refusal_reasons"), reliability.get("refusal_reasons"), result.get("point_estimate_refusal_reasons")):
        refusal_reasons.extend(_trim(item, 240) for item in _list(source) if str(item or "").strip())
    valuation_refusal = {
        "refused": bool(valuation.get("refused") or reliability.get("central_estimate_refused")),
        "reasons": list(dict.fromkeys(refusal_reasons))[:5],
    }
    evidence_total = _int(evidence_summary.get("total_records"))
    if not evidence_total:
        evidence_total = len(_list(result.get("evidence")))

    published = result.get("base_value_per_share_published")
    conditional = result.get("base_value_per_share_conditional")
    if published is not None:
        base_value, base_basis = published, "published"
    elif conditional is not None:
        base_value, base_basis = conditional, "conditional"
    else:
        base_value, base_basis = None, None

    scenarios = _dict(valuation_model.get("scenarios")) or _dict(result.get("scenarios"))
    double_count_status = {}
    scenario_values = []
    for scenario_id, row in scenarios.items():
        row = _dict(row)
        value = _number(row.get("value_per_share"))
        if value is not None:
            scenario_values.append(value)
        status = _dict(row.get("channel_reconciliation")).get("double_count_status")
        if not status:
            status = "not_applicable" if value is None or str(scenario_id) == "base" else "no_reconciliation"
        double_count_status[str(scenario_id)] = status
    valuation_range = _dict(valuation_model.get("valuation_range"))
    low = _number(valuation_range.get("low"))
    high = _number(valuation_range.get("high"))
    if low is None and scenario_values:
        low = min(scenario_values)
    if high is None and scenario_values:
        high = max(scenario_values)

    final_gaps = _list(research_loop.get("final_gaps"))
    resolved_questions = _list(research_loop.get("resolved_questions"))
    remaining_questions = _list(research_loop.get("remaining_questions"))
    resolved_gaps = len(resolved_questions) or sum(1 for gap in final_gaps if _dict(gap).get("status") == "resolved")

    def optional_int(value) -> int | None:
        number = _number(value)
        return int(number) if number is not None else None

    return {
        "ticker": str(result.get("ticker") or ticker).strip().upper(),
        "depth": str(result.get("research_depth") or depth).strip().lower(),
        "as_of": result.get("as_of"),
        "status": "ok",
        "cost_eur": round(float(cost_eur or 0.0), 6),
        "order": order,
        "analysis_status": _dict(result.get("analysis_status")).get("status"),
        "identity": {
            "ticker": str(identity.get("ticker") or result.get("ticker") or ticker).strip().upper(),
            "name": _trim(identity.get("name") or identity.get("company_name")),
            "cik": str(identity.get("cik") or "").strip(),
        },
        "base_value_per_share": base_value,
        "base_value_basis": base_basis,
        "point_estimate_justified": bool(result.get("point_estimate_justified")),
        "valuation_refusal": valuation_refusal,
        "classification": {
            "archetype": classification.get("archetype"),
            "canonical_archetype": classification.get("canonical_archetype"),
            "sector": classification.get("sector"),
            "confidence": classification.get("confidence"),
            "ambiguity_status": ambiguity.get("status") or "none",
            "secondary_archetypes": [str(item) for item in _list(classification.get("secondary_archetypes"))][:5],
            "primary_activity": _trim(classification.get("primary_activity")),
        },
        "financials": {
            "statement_metric_count": len(actuals),
            "history_periods": len(history_rows),
            "has_statement_data": bool(actuals or history_rows),
        },
        "financial_freshness": {
            "status": freshness.get("status"),
            "anchor_may_understate": bool(freshness.get("anchor_may_understate_most_recent_period")),
            "preliminary_incorporated": bool(freshness.get("preliminary_incorporated")),
        },
        "guidance": {
            "available": bool(guidance.get("available")),
            "credibility": guidance.get("credibility"),
            "management_quality": guidance.get("management_quality") or "unknown",
            "agree": _int(comparison.get("agree")),
            "differ": _int(comparison.get("differ")),
            "incomparable": _int(comparison.get("incomparable")),
        },
        "operating_drivers": {
            "available": bool(drivers.get("available")),
            "driver_count": operating_kpis,
            "operating_kpis": operating_kpis,
            "financial_observations": financial_observations,
            "counts": {
                "financial_observations": financial_observations,
                "operating_kpis": operating_kpis,
                "drivers": operating_kpis,
                "economic_drivers": _int(driver_counts.get("economic_drivers")),
                "reconciled_identities": _int(driver_counts.get("reconciled_identities")),
                "quantified_dependencies": _int(driver_counts.get("quantified_dependencies")),
                "drivers_affecting_forecasts": _int(driver_counts.get("drivers_affecting_forecasts")),
            },
            "discovered_kinds": [str(kind) for kind in _list(drivers.get("discovered_kinds"))],
            "pair_count": len(_list(drivers.get("pairs"))),
            "coverage_complete": bool(driver_coverage.get("complete")),
            "refusal_count": len(_list(drivers.get("refusals"))),
        },
        "driver_forecast": {
            "available": bool(driver_meta.get("available")),
            "applied": bool(driver_meta.get("applied")),
            "refused": bool(driver_meta.get("refused")),
            "basis_kind": driver_meta.get("basis_kind"),
            "pair_ids": [str(item) for item in _list(driver_meta.get("pair_ids"))],
        },
        "geopolitical": {
            "revenue_geography_known": bool(geo_coverage.get("revenue_geography_known")),
            "exposure_count": len(_list(geopolitical.get("exposures"))),
        },
        "news": {str(key): _int(value) for key, value in _dict(news.get("summary")).items()},
        "evidence": {
            "total_records": evidence_total,
            "unique_source_urls": _int(evidence_summary.get("unique_source_urls")),
        },
        "accounting_bridge": {
            "archetype": bridge.get("archetype"),
            "canonical_archetype": bridge.get("canonical_archetype"),
            "applies_to_forecast": bool(bridge.get("applies_to_forecast")),
            "limitation": _trim(bridge.get("limitation")),
            "reliability_cap": bridge.get("reliability_cap"),
            "verification_status": verification.get("status"),
            "verification_note": _trim(verification.get("note")),
            "fcff_delta_year1": verification.get("fcff_delta_year1"),
        },
        "redflag_coverage": {
            "status": redflag.get("overall"),
            "assessed_fraction": redflag.get("assessed_fraction"),
        },
        "research_loop": {
            "stopping_reasons": [str(reason) for reason in _list(research_loop.get("stopping_reasons"))],
            "initial_gap_count": len(_list(research_loop.get("initial_gaps"))),
            "unresolved_blocker_count": len(_list(research_loop.get("unresolved_material_blockers"))),
            "resolved_gap_count": resolved_gaps,
            "remaining_gap_count": len(remaining_questions),
            "remaining_reasons": [str(_dict(row).get("reason") or "") for row in remaining_questions],
            "action_count": len(_list(research_loop.get("actions"))),
        },
        "dependencies": {
            "quantified_edges": optional_int(dependency_coverage.get("quantitative_edges")),
            "qualitative_count": optional_int(dependency_coverage.get("qualitative_edges")),
            "affecting_valuation": optional_int(dependency_coverage.get("dependencies_affecting_valuation")),
        },
        "scenarios": {
            "double_count_status": double_count_status,
            "value_range": {"low": low, "base": _number(valuation_range.get("base")), "high": high},
            "scenario_count": len(scenario_values),
        },
        "confidence_overall": confidence.get("overall_score_0_100"),
        "confidence_label": confidence.get("confidence_label"),
        "eligibility_status": _eligibility_status(result.get("eligibility")),
        "valuation_freshness": {
            "status": point_in_time.get("status"),
            "requested_as_of": point_in_time.get("requested_as_of"),
            "market_retrieved_at": point_in_time.get("market_retrieved_at"),
        },
    }


# ---------------------------------------------------------------------------
# Depth benefit
# ---------------------------------------------------------------------------
def _confidence_rank(record) -> tuple[int, float]:
    labels = {"high": 3, "medium": 2, "low": 1, "refused": 0}
    label = str(record.get("confidence_label") or "").strip().lower()
    score = _number(record.get("confidence_overall"))
    return labels.get(label, -1), (score if score is not None else -1.0)


def _depth_additions(before: dict, after: dict) -> list[str]:
    additions = []
    before_loop = _dict(before.get("research_loop"))
    after_loop = _dict(after.get("research_loop"))
    resolved_delta = _int(after_loop.get("resolved_gap_count")) - _int(before_loop.get("resolved_gap_count"))
    if resolved_delta > 0:
        additions.append(f"research_loop:+{resolved_delta} resolved gaps")
    elif resolved_delta < 0:
        additions.append(f"research_loop:{resolved_delta} resolved gaps")
    blocker_delta = _int(after_loop.get("unresolved_blocker_count")) - _int(before_loop.get("unresolved_blocker_count"))
    if blocker_delta < 0:
        additions.append(f"research_loop:{blocker_delta} unresolved blockers")
    before_guidance = _dict(before.get("guidance"))
    after_guidance = _dict(after.get("guidance"))
    if not before_guidance.get("available") and after_guidance.get("available"):
        additions.append("guidance became available")
    elif before_guidance.get("available") and not after_guidance.get("available"):
        additions.append("guidance no longer available")
    elif after_guidance.get("available"):
        before_total = _int(before_guidance.get("agree")) + _int(before_guidance.get("differ")) + _int(before_guidance.get("incomparable"))
        after_total = _int(after_guidance.get("agree")) + _int(after_guidance.get("differ")) + _int(after_guidance.get("incomparable"))
        if after_total > before_total:
            additions.append(f"guidance comparisons:+{after_total - before_total}")
    before_drivers = _dict(before.get("operating_drivers"))
    after_drivers = _dict(after.get("operating_drivers"))
    if not before_drivers.get("available") and after_drivers.get("available"):
        additions.append("operating drivers became available")
    driver_delta = _int(after_drivers.get("driver_count")) - _int(before_drivers.get("driver_count"))
    if driver_delta > 0:
        additions.append(f"operating_drivers:+{driver_delta}")
    if _int(after_drivers.get("pair_count")) > _int(before_drivers.get("pair_count")):
        additions.append(f"operating_driver_pairs:+{_int(after_drivers.get('pair_count')) - _int(before_drivers.get('pair_count'))}")
    before_geo = _dict(before.get("geopolitical"))
    after_geo = _dict(after.get("geopolitical"))
    if not before_geo.get("revenue_geography_known") and after_geo.get("revenue_geography_known"):
        additions.append("revenue geography coverage added")
    elif _int(after_geo.get("exposure_count")) > _int(before_geo.get("exposure_count")):
        additions.append(f"geopolitical_exposures:+{_int(after_geo.get('exposure_count')) - _int(before_geo.get('exposure_count'))}")
    before_deps = _dict(before.get("dependencies"))
    after_deps = _dict(after.get("dependencies"))
    edge_delta = _int(after_deps.get("quantified_edges")) - _int(before_deps.get("quantified_edges"))
    if edge_delta > 0:
        additions.append(f"quantified_dependency_edges:+{edge_delta}")
    before_bridge = _dict(before.get("accounting_bridge"))
    after_bridge = _dict(after.get("accounting_bridge"))
    if not before_bridge.get("applies_to_forecast") and after_bridge.get("applies_to_forecast"):
        additions.append("accounting_bridge_applied")
    before_freshness = _dict(before.get("financial_freshness"))
    after_freshness = _dict(after.get("financial_freshness"))
    if not before_freshness.get("preliminary_incorporated") and after_freshness.get("preliminary_incorporated"):
        additions.append("preliminary data incorporated")
    before_archetype = _dict(before.get("classification")).get("archetype")
    after_archetype = _dict(after.get("classification")).get("archetype")
    if before_archetype and after_archetype and before_archetype != after_archetype:
        additions.append(f"classification:{before_archetype}->{after_archetype}")
    return additions


def depth_benefit(records) -> dict:
    """Compare compact quick/standard/deep records for one ticker.

    Returns the base value per depth, each consecutive-depth transition with the information the
    deeper mode added (resolved research gaps, guidance/driver availability, geographic coverage,
    quantified edges, bridge application, freshness, classification change) and the depth bearing
    the lower recorded uncertainty (higher confidence label/score).
    """
    by_depth = {}
    for record in _list(records):
        record = _dict(record)
        if record.get("status", "ok") != "ok":
            continue
        depth = str(record.get("depth") or "").strip().lower()
        if depth:
            by_depth.setdefault(depth, record)
    ordered = [by_depth[depth] for depth in sorted(by_depth, key=lambda item: DEPTH_ORDER.get(item, 99))]
    ticker = next((record.get("ticker") for record in ordered if record.get("ticker")), None)
    base_values = {record["depth"]: record.get("base_value_per_share") for record in ordered}
    confidence = {record["depth"]: {"label": record.get("confidence_label"), "overall": record.get("confidence_overall")} for record in ordered}
    transitions = []
    for before, after in itertools.pairwise(ordered):
        before_value = _number(before.get("base_value_per_share"))
        after_value = _number(after.get("base_value_per_share"))
        delta = after_value - before_value if before_value is not None and after_value is not None else None
        delta_pct = (delta / before_value * 100.0) if delta is not None and before_value else None
        before_rank = _confidence_rank(before)
        after_rank = _confidence_rank(after)
        if after_rank > before_rank:
            bearer = after["depth"]
            uncertainty = "improved"
        elif before_rank > after_rank:
            bearer = before["depth"]
            uncertainty = "worsened"
        else:
            bearer = "tie"
            uncertainty = "unchanged"
        transitions.append(
            {
                "from_depth": before["depth"],
                "to_depth": after["depth"],
                "base_value_from": before_value,
                "base_value_to": after_value,
                "base_value_delta": delta,
                "base_value_delta_pct": delta_pct,
                "additional_information": _depth_additions(before, after),
                "lower_uncertainty_bearer": bearer,
                "uncertainty_change": uncertainty,
            }
        )
    lower_uncertainty_depth = None
    if ordered:
        best = max(ordered, key=_confidence_rank)
        if _confidence_rank(best)[0] >= 0:
            lower_uncertainty_depth = best["depth"]
    return {
        "ticker": ticker,
        "depths": [record["depth"] for record in ordered],
        "base_values": base_values,
        "confidence": confidence,
        "transitions": transitions,
        "lower_uncertainty_depth": lower_uncertainty_depth,
    }


# ---------------------------------------------------------------------------
# Acceptance checks
# ---------------------------------------------------------------------------
def _subcheck(status: str, note: str | None = None) -> dict:
    return {"status": status, "note": note}


def _identity_subcheck(record: dict) -> dict:
    identity = _dict(record.get("identity"))
    name = str(identity.get("name") or "").strip()
    cik = str(identity.get("cik") or "").strip()
    identity_ticker = str(identity.get("ticker") or "").strip().upper()
    record_ticker = str(record.get("ticker") or "").strip().upper()
    if not name and not cik:
        return _subcheck("na", "identity fields not present in the compact record")
    if identity_ticker and record_ticker and identity_ticker != record_ticker:
        return _subcheck("refused", f"identity ticker {identity_ticker} contradicts record ticker {record_ticker}")
    if name and cik and identity_ticker == record_ticker:
        return _subcheck("pass", f"{name} (CIK {cik})")
    missing = [field for field, value in (("ticker", identity_ticker), ("name", name), ("cik", cik)) if not value]
    return _subcheck("partial", "incomplete issuer identity: missing " + ", ".join(missing))


def _classification_subcheck(record: dict) -> dict:
    classification = _dict(record.get("classification"))
    archetype = str(classification.get("archetype") or "").strip()
    canonical = str(classification.get("canonical_archetype") or "").strip()
    ambiguity = str(classification.get("ambiguity_status") or "").strip().lower()
    confidence = _number(classification.get("confidence"))
    if not archetype:
        return _subcheck("refused", "no classification archetype recorded")
    if archetype.lower() == "operating company" and ambiguity == "insufficient_evidence" and (confidence is None or confidence <= 0.3):
        return _subcheck("partial", "default operating-company fallback without business evidence")
    if not canonical:
        return _subcheck("partial", f"archetype '{archetype}' present but canonical archetype not recorded")
    return _subcheck("pass", f"{archetype} (canonical {canonical})")


def _financial_statements_subcheck(record: dict) -> dict:
    financials = _dict(record.get("financials"))
    freshness = _dict(record.get("financial_freshness"))
    has_statements = bool(financials.get("has_statement_data")) or _int(financials.get("statement_metric_count")) > 0 or _int(financials.get("history_periods")) > 0
    status = str(freshness.get("status") or "").strip()
    preliminary = bool(freshness.get("preliminary_incorporated"))
    understate = bool(freshness.get("anchor_may_understate"))
    contradictory = (preliminary and status != "newer_earnings_release_incorporated_preliminary") or (understate and status in {"", "current_within_anchor"})
    if not has_statements:
        return _subcheck("refused", "no statement data present in the compact record")
    if contradictory:
        return _subcheck("refused", f"contradictory freshness flags for status '{status}'")
    if not status:
        return _subcheck("partial", "statement data present but no freshness status recorded")
    return _subcheck("pass", f"statements present; freshness '{status}'")


def _accounting_treatment_subcheck(record: dict) -> dict:
    bridge = _dict(record.get("accounting_bridge"))
    archetype = str(bridge.get("archetype") or "").strip().lower()
    bridge_canonical = str(bridge.get("canonical_archetype") or "").strip().lower()
    class_canonical = str(_dict(record.get("classification")).get("canonical_archetype") or "").strip().lower()
    verification = str(bridge.get("verification_status") or "").strip().lower()
    applies = bool(bridge.get("applies_to_forecast"))
    if not archetype:
        return _subcheck("refused", "accounting bridge assessment missing")
    if archetype == "general":
        return _subcheck("pass", "general archetype: no specialized bridge required")
    if verification == "verification_failed":
        return _subcheck("refused", f"specialized bridge '{archetype}' applies={applies} but failed FCFF verification")
    if bridge_canonical and class_canonical and bridge_canonical != class_canonical:
        return _subcheck("partial", f"bridge canonical '{bridge_canonical}' inconsistent with classification '{class_canonical}'")
    if applies and verification == "verified":
        return _subcheck("pass", f"{archetype} bridge applied and verified")
    if not applies and verification in {"", "not_applicable"}:
        return _subcheck("pass", f"{archetype} bridge coherently not applied")
    return _subcheck("partial", f"{archetype} bridge applies={applies}, verification '{verification or 'missing'}'")


def _operating_driver_subcheck(record: dict) -> dict:
    drivers = _dict(record.get("operating_drivers"))
    driver_count = _int(drivers.get("driver_count"))
    kinds = ", ".join(str(kind) for kind in _list(drivers.get("discovered_kinds")))
    financial_observations = _int(drivers.get("financial_observations"))
    if driver_count > 0:
        return _subcheck("pass", f"{driver_count} operating KPI driver(s){': ' + kinds if kinds else ''}")
    if drivers.get("available"):
        return _subcheck("partial", "drivers reported available but driver_count == 0")
    if financial_observations:
        return _subcheck("refused", f"no operating drivers extracted; {financial_observations} financial observation(s) are statement line items, not operating KPIs")
    return _subcheck("refused", "no operating drivers extracted")


def _research_completeness_subcheck(record: dict) -> dict:
    loop = _dict(record.get("research_loop"))
    if not loop:
        return _subcheck("refused", "research-loop artifact missing")
    resolved = _int(loop.get("resolved_gap_count"))
    remaining = _int(loop.get("remaining_gap_count"))
    initial = _int(loop.get("initial_gap_count"))
    reasons = [str(reason).strip() for reason in _list(loop.get("remaining_reasons"))]
    if initial <= 0 and resolved <= 0 and remaining <= 0:
        return _subcheck("na", "no research gaps registered")
    total = resolved + remaining
    if resolved > 0 and (remaining == 0 or resolved / total >= 0.5):
        return _subcheck("pass", f"{resolved}/{total} research gaps resolved")
    if resolved > 0:
        return _subcheck("partial", f"only {resolved}/{total} research gaps resolved")
    if remaining > 0 and reasons and all(reason == "no_route" for reason in reasons):
        return _subcheck("partial", f"all {remaining} remaining gaps have no route")
    return _subcheck("refused", f"no gaps resolved and {remaining} remain with open routes")


def _valuation_template_subcheck(record: dict) -> dict:
    value = record.get("base_value_per_share")
    refusal = _dict(record.get("valuation_refusal"))
    reasons = [str(reason) for reason in _list(refusal.get("reasons")) if str(reason or "").strip()]
    if value is not None:
        return _subcheck("pass", f"base value {value} produced ({record.get('base_value_basis') or 'basis not recorded'})")
    if reasons:
        return _subcheck("pass", "explicit valuation refusal with reason: " + "; ".join(reasons[:2]))
    return _subcheck("refused", "silent valuation failure: no value and no refusal reason")


def _evidence_grounding_subcheck(record: dict) -> dict:
    evidence = _dict(record.get("evidence"))
    total = _int(evidence.get("total_records"))
    news = _dict(record.get("news"))
    news_total = sum(_int(count) for count in news.values()) if news else 0
    if total > 0 and news:
        return _subcheck("pass", f"{total} evidence record(s); news counts present")
    if total > 0 or news_total > 0:
        return _subcheck("partial", f"evidence={total}, news_counted={news_total}")
    return _subcheck("refused", "no evidence records or news counts")


def _honest_refusal_subcheck(record: dict) -> dict:
    silent = []
    value = record.get("base_value_per_share")
    refusal = _dict(record.get("valuation_refusal"))
    if value is None and not [reason for reason in _list(refusal.get("reasons")) if str(reason or "").strip()]:
        silent.append("valuation produced neither a value nor a reason")
    loop = _dict(record.get("research_loop"))
    remaining = _int(loop.get("remaining_gap_count"))
    reasons = [str(reason).strip() for reason in _list(loop.get("remaining_reasons"))]
    if remaining > 0 and (len(reasons) < remaining or any(not reason for reason in reasons)):
        silent.append(f"{remaining} remaining research gap(s) lack a recorded reason")
    drivers = _dict(record.get("operating_drivers"))
    if drivers and not drivers.get("available") and _int(drivers.get("refusal_count")) == 0:
        silent.append("operating drivers unavailable without a recorded refusal")
    bridge = _dict(record.get("accounting_bridge"))
    if str(bridge.get("verification_status") or "").strip().lower() == "verification_failed" and not bridge.get("verification_note"):
        silent.append("accounting bridge verification failed without a recorded note")
    if silent:
        return _subcheck("refused", "silent refusal(s): " + "; ".join(silent))
    return _subcheck("pass", "no silent refusal recorded")


def assess_generalization(record) -> dict:
    """Return the structured multidimensional generalization verdict for one compact record."""
    record = _dict(record)
    subchecks = {
        "issuer_identity_correct": _identity_subcheck(record),
        "classification_appropriate": _classification_subcheck(record),
        "financial_statements_consistent": _financial_statements_subcheck(record),
        "accounting_treatment_appropriate": _accounting_treatment_subcheck(record),
        "operating_driver_discovery": _operating_driver_subcheck(record),
        "research_completeness": _research_completeness_subcheck(record),
        "valuation_template_applicable": _valuation_template_subcheck(record),
        "evidence_grounding": _evidence_grounding_subcheck(record),
        "honest_refusal": _honest_refusal_subcheck(record),
        "no_ticker_specific_logic": _subcheck(
            "verified_by_guard",
            "static: tests/analysis/test_generic_analysis.py::test_production_pipeline_modules_have_no_ticker_specific_business_logic",
        ),
    }
    core = {name: subchecks[name]["status"] for name in GENERALIZATION_CORE_CHECKS}
    failed_support = [name for name, verdict in subchecks.items() if verdict["status"] in {"partial", "refused"}]
    if not str(record.get("ticker") or "").strip() or record.get("status", "ok") != "ok":
        overall = "refused"
        note = "run failed, was not executed, or the record is malformed"
    elif any(status == "refused" for status in core.values()):
        overall = "refused"
        note = "core sub-check refused: " + ", ".join(name for name, status in core.items() if status == "refused")
    elif failed_support:
        overall = "partial"
        note = "supporting sub-check downgraded the verdict: " + ", ".join(f"{name}={subchecks[name]['status']}" for name in failed_support)
    else:
        overall = "pass"
        note = "core and supporting sub-checks passed"
    return {"overall": overall, "core": list(GENERALIZATION_CORE_CHECKS), "subchecks": subchecks, "note": note}


def acceptance_checks(record, *, generalization: dict | None = None) -> dict:
    """Derive the ten deterministic Package N check statuses from a compact record."""
    record = _dict(record)
    checks = {}
    freshness = _dict(record.get("financial_freshness"))
    freshness_status = str(freshness.get("status") or "").strip().lower()
    if freshness_status in {"current_within_anchor", "newer_earnings_release_incorporated_preliminary"}:
        checks["financial_freshness"] = "pass"
    elif freshness_status or freshness.get("anchor_may_understate"):
        checks["financial_freshness"] = "partial"
    else:
        checks["financial_freshness"] = "refused"

    guidance = _dict(record.get("guidance"))
    comparable = _int(guidance.get("agree")) + _int(guidance.get("differ"))
    if not guidance.get("available"):
        checks["guidance_utilization"] = "refused"
    elif comparable > 0:
        checks["guidance_utilization"] = "pass"
    else:
        checks["guidance_utilization"] = "partial"

    quality = str(guidance.get("management_quality") or "").strip().lower()
    if quality == "high":
        checks["management_quality"] = "pass"
    elif quality == "medium":
        checks["management_quality"] = "partial"
    else:
        checks["management_quality"] = "refused"

    dependencies = _dict(record.get("dependencies"))
    quantified = _int(dependencies.get("quantified_edges"))
    qualitative = _int(dependencies.get("qualitative_count"))
    checks["economic_dependencies"] = "pass" if quantified > 0 else ("partial" if qualitative > 0 else "refused")
    affecting = _int(dependencies.get("affecting_valuation"))
    checks["quantitative_transmission"] = "pass" if affecting > 0 else ("partial" if quantified > 0 else "refused")

    news = _dict(record.get("news"))
    verified = _int(news.get("verified"))
    conflicting = _int(news.get("conflicting"))
    single_source = _int(news.get("single_source"))
    discovery = _int(news.get("discovery_only"))
    if verified > 0 and conflicting == 0:
        checks["source_relevance"] = "pass"
    elif verified + conflicting + single_source + discovery > 0:
        checks["source_relevance"] = "partial"
    else:
        checks["source_relevance"] = "refused"

    bridge = _dict(record.get("accounting_bridge"))
    archetype = str(bridge.get("archetype") or "").strip().lower()
    verification_status = str(bridge.get("verification_status") or "").strip().lower()
    if not archetype or archetype == "general":
        checks["industry_specific_accounting"] = "n/a"
    elif verification_status == "verification_failed":
        checks["industry_specific_accounting"] = "refused"
    elif bridge.get("applies_to_forecast") and verification_status == "verified":
        checks["industry_specific_accounting"] = "pass"
    else:
        checks["industry_specific_accounting"] = "partial"

    confidence_score = _number(record.get("confidence_overall"))
    if record.get("base_value_per_share") is None:
        checks["valuation_uncertainty"] = "refused"
    elif record.get("point_estimate_justified") and confidence_score is not None and confidence_score >= 50:
        checks["valuation_uncertainty"] = "pass"
    else:
        checks["valuation_uncertainty"] = "partial"

    coverage = _dict(record.get("redflag_coverage"))
    coverage_status = str(coverage.get("status") or "").strip().lower()
    assessed_fraction = _number(coverage.get("assessed_fraction"))
    if coverage_status == "not_applicable":
        checks["red_flag_coverage"] = "n/a"
    elif coverage_status == "fully_assessed" or (assessed_fraction is not None and assessed_fraction >= 0.75):
        checks["red_flag_coverage"] = "pass"
    elif coverage_status == "partially_assessed" or (assessed_fraction is not None and assessed_fraction >= 0.5):
        checks["red_flag_coverage"] = "partial"
    else:
        checks["red_flag_coverage"] = "refused"

    verdict = generalization if isinstance(generalization, dict) and generalization.get("subchecks") else assess_generalization(record)
    checks["generalization"] = verdict["overall"]

    return {name: checks[name] for name in CHECK_NAMES}


def _refused_checks() -> dict:
    return {name: "refused" for name in CHECK_NAMES}


# ---------------------------------------------------------------------------
# Attribution and cost summary
# ---------------------------------------------------------------------------
def _applied_causes(record: dict, baseline_classification=None, baseline_double_count=None) -> list[dict]:
    """List only causes whose applied flag is recorded as evidence in the run and baseline.

    Availability alone is never a cause: guidance must have been compared, the driver forecast must
    have been applied, and the accounting bridge must both apply to the forecast and pass the FCFF
    counterfactual verification. The bridge is never named when ``applies_to_forecast`` is false.
    """
    causes = []

    def add(cause: str, evidence_field: str) -> None:
        causes.append({"cause": cause, "evidence_field": evidence_field, "applied": True})

    guidance = _dict(record.get("guidance"))
    comparable = _int(guidance.get("agree")) + _int(guidance.get("differ"))
    if guidance.get("available") and comparable > 0:
        add("guidance_available_and_compared", "guidance.available + guidance.agree/differ")

    driver_forecast = _dict(record.get("driver_forecast"))
    if driver_forecast.get("applied"):
        add("driver_forecast_applied", "driver_forecast.applied")

    bridge = _dict(record.get("accounting_bridge"))
    if bridge.get("applies_to_forecast") and str(bridge.get("verification_status") or "").strip().lower() == "verified":
        add("accounting_bridge_applied", "accounting_bridge.applies_to_forecast + accounting_bridge.verification_status")

    freshness = _dict(record.get("financial_freshness"))
    if freshness.get("preliminary_incorporated"):
        add("preliminary_freshness_incorporated", "financial_freshness.preliminary_incorporated")

    current = _dict(record.get("classification"))
    baseline = _dict(baseline_classification)
    current_canonical = str(current.get("canonical_archetype") or current.get("archetype") or "").strip()
    baseline_canonical = str(baseline.get("canonical_archetype") or baseline.get("archetype") or "").strip()
    if baseline_canonical and current_canonical and baseline_canonical != current_canonical:
        add(f"classification_changed:{baseline_canonical}->{current_canonical}", "classification.canonical_archetype")

    baseline_statuses = _dict(baseline_double_count)
    current_statuses = _dict(_dict(record.get("scenarios")).get("double_count_status"))
    for scenario_id in sorted(current_statuses):
        current_status = str(current_statuses.get(scenario_id) or "").strip().lower()
        if scenario_id not in baseline_statuses:
            continue
        baseline_status = str(baseline_statuses.get(scenario_id) or "").strip().lower()
        if current_status != baseline_status:
            add(f"scenario_double_count_changed:{scenario_id}={baseline_status}->{current_status}", "scenarios.double_count_status")
    return causes


def attribute_change(baseline_value, record, *, baseline_classification=None) -> dict:
    """Compare one run's base value with a prior baseline using only applied run evidence.

    ``baseline_value`` may be a number or a ``{"value": number, "classification": {...},
    "scenarios": {"double_count_status": {...}}}`` mapping. Only causes whose applied flag is
    evidenced are reported in ``attributed_causes``. A changed value with no applied cause sets
    ``unexplained``; no cause is invented. Identical values return a zero delta with no causes.
    """
    baseline_double_count = None
    if isinstance(baseline_value, dict):
        baseline_record = baseline_value
        baseline_classification = baseline_classification or baseline_record.get("classification")
        baseline_double_count = _dict(baseline_record.get("scenarios")).get("double_count_status") or baseline_record.get("double_count_status")
        baseline_value = baseline_record.get("value")
    record = _dict(record)
    baseline = _number(baseline_value)
    current = _number(record.get("base_value_per_share"))
    attribution = {
        "ticker": record.get("ticker"),
        "depth": record.get("depth"),
        "baseline_value": baseline,
        "current_value": current,
        "delta": None,
        "delta_pct": None,
        "status": "no_baseline",
        "attributed_causes": [],
        "unexplained": False,
        "note": None,
    }
    if baseline is None or baseline <= 0:
        attribution["note"] = "no prior baseline value supplied; change cannot be attributed"
        return attribution
    if current is None:
        attribution["status"] = "no_current_value"
        attribution["note"] = "the run produced no base value to compare with the baseline"
        return attribution
    delta = current - baseline
    if abs(delta) <= 1e-9:
        attribution["status"] = "unchanged"
        attribution["delta"] = 0.0
        attribution["delta_pct"] = 0.0
        return attribution
    attribution["status"] = "changed"
    attribution["delta"] = round(delta, 6)
    attribution["delta_pct"] = round(delta / baseline * 100.0, 4)
    attribution["attributed_causes"] = _applied_causes(record, baseline_classification, baseline_double_count)
    if not attribution["attributed_causes"]:
        attribution["unexplained"] = True
        attribution["note"] = "value changed but no applied cause explains it; the cause is not fabricated"
    return attribution


def summarize_costs(runs, prior_spend, *, total_budget_eur: float | None = None) -> dict:
    """Sum run costs, add prior milestone spend, and expose the budget-ceiling marker."""
    runs = [_dict(run) for run in _list(runs)]
    run_costs = sum((_number(run.get("cost_eur")) or 0.0) for run in runs)
    prior = _number(prior_spend) or 0.0
    exhausted = [run for run in runs if run.get("status") == "budget_exhausted"]
    summary = {
        "run_count": len(runs),
        "ok_runs": sum(1 for run in runs if run.get("status") == "ok"),
        "error_runs": sum(1 for run in runs if run.get("status") == "error"),
        "budget_exhausted_runs": len(exhausted),
        "run_costs_eur": round(run_costs, 6),
        "prior_spend_eur": round(prior, 6),
        "cumulative_spend_eur": round(run_costs + prior, 6),
        "budget_exhausted": bool(exhausted),
    }
    if total_budget_eur is not None:
        ceiling = float(total_budget_eur)
        summary["total_budget_eur"] = round(ceiling, 6)
        summary["remaining_budget_eur"] = round(ceiling - run_costs, 6)
        summary["within_budget"] = run_costs <= ceiling + 1e-9
    return summary


# ---------------------------------------------------------------------------
# Report assembly
# ---------------------------------------------------------------------------
def _deepest_records(runs) -> dict:
    deepest = {}
    for run in _list(runs):
        run = _dict(run)
        if run.get("status") != "ok":
            continue
        ticker = run.get("ticker")
        if not ticker:
            continue
        rank = (DEPTH_ORDER.get(str(run.get("depth") or "").lower(), 99), _int(run.get("order"), 0))
        current = deepest.get(ticker)
        if current is None or rank > current[0]:
            deepest[ticker] = (rank, run)
    return {ticker: record for ticker, (_, record) in deepest.items()}


def build_depth_comparisons(runs) -> list[dict]:
    """Build one depth-benefit comparison per ticker with at least one successful run."""
    by_ticker = {}
    for run in _list(runs):
        run = _dict(run)
        if run.get("status") != "ok":
            continue
        by_ticker.setdefault(run.get("ticker"), []).append(run)
    return [depth_benefit(records) for records in by_ticker.values()]


def build_attribution(runs, baselines: dict) -> list[dict]:
    """Attribute each ticker's deepest successful value against the supplied baseline map."""
    deepest = _deepest_records(runs)
    tickers = []
    for run in _list(runs):
        ticker = _dict(run).get("ticker")
        if ticker and ticker not in tickers:
            tickers.append(ticker)
    attribution = []
    for ticker in tickers:
        record = deepest.get(ticker)
        if record is None:
            attribution.append(
                {
                    "ticker": ticker,
                    "depth": None,
                    "baseline_value": _number(_dict(baselines.get(ticker)).get("value")),
                    "current_value": None,
                    "delta": None,
                    "delta_pct": None,
                    "status": "no_current_value",
                    "attributed_causes": [],
                    "unexplained": False,
                    "note": "no successful run for this ticker",
                }
            )
            continue
        attribution.append(attribute_change(baselines.get(ticker), record))
    return attribution


def assemble_report(
    *,
    tickers: list[str],
    depths: list[str],
    as_of: datetime,
    cache_dir: Path,
    runs: list[dict],
    unattempted: list[dict],
    baselines: dict,
    known_tickers: set[str],
    total_budget_eur: float,
    budget_per_run_eur: float,
    prior_spend_eur: float,
    spent_eur: float,
    generated_at: datetime,
    fingerprint: dict | None = None,
) -> dict:
    """Assemble the comparison JSON payload from the current run records."""
    statuses = [run.get("status") for run in runs]
    if not statuses or not any(status == "ok" for status in statuses):
        run_status = "failed"
    elif all(status == "ok" for status in statuses) and not unattempted:
        run_status = "complete"
    else:
        run_status = "partial"
    deepest = _deepest_records(runs)
    acceptance = []
    for ticker in tickers:
        record = deepest.get(ticker)
        if record is None:
            acceptance.append({"ticker": ticker, "depth": None, "checks": _refused_checks(), "generalization": None, "note": "no successful run"})
        else:
            verdict = assess_generalization(record)
            acceptance.append({"ticker": ticker, "depth": record.get("depth"), "checks": acceptance_checks(record, generalization=verdict), "generalization": verdict})
    cost_summary = summarize_costs(runs, prior_spend_eur, total_budget_eur=total_budget_eur)
    return {
        "mode": "package_n_acceptance_runner",
        "milestone": "7.2G",
        "run_status": run_status,
        "generated_at": generated_at.isoformat().replace("+00:00", "Z"),
        "as_of": as_of.isoformat().replace("+00:00", "Z"),
        "cache_dir": str(cache_dir),
        "implementation_fingerprint": fingerprint,
        "tickers": tickers,
        "depths": depths,
        "runs": runs,
        "unattempted_runs": unattempted,
        "depth_comparison": build_depth_comparisons(runs),
        "attribution": build_attribution(runs, baselines),
        "acceptance": acceptance,
        "acceptance_check_rules": dict(ACCEPTANCE_CHECK_RULES),
        "generalization_subcheck_rules": {name: GENERALIZATION_SUBCHECK_RULES[name] for name in GENERALIZATION_SUBCHECK_NAMES},
        "classification_scope": [{"ticker": ticker, "scope": "known" if ticker in known_tickers else "unseen"} for ticker in tickers],
        "cost_summary": cost_summary,
        "budget": {
            "total_budget_eur": round(float(total_budget_eur), 6),
            "budget_per_run_eur": round(float(budget_per_run_eur), 6),
            "spent_eur": round(float(spent_eur), 6),
            "remaining_eur": round(float(total_budget_eur) - float(spent_eur), 6),
        },
    }


# ---------------------------------------------------------------------------
# Markdown rendering
# ---------------------------------------------------------------------------
def _fmt(value, digits: int = 2) -> str:
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (int, float)):
        return f"{value:,.{digits}f}"
    return str(value)


def _cell(value) -> str:
    return str(value).replace("|", "\\|")


def render_markdown(report: dict) -> str:
    """Render the six required Package N report sections from the report dict."""
    report = _dict(report)
    fingerprint = _dict(report.get("implementation_fingerprint"))
    fingerprint_text = f"`{fingerprint.get('sha256')}` (git `{fingerprint.get('git_head')}`)" if fingerprint.get("sha256") else "-"
    consistency = report.get("consistency_check") or "not_checked"
    lines = [
        "# Package N acceptance run - Milestone 7.2G",
        "",
        f"Generated: {report.get('generated_at')}  ",
        f"As of: {report.get('as_of')}  ",
        f"Cache: `{report.get('cache_dir')}`  ",
        f"Implementation fingerprint: {fingerprint_text}  ",
        f"Consistency check: **{consistency}**  ",
        f"Run status: **{report.get('run_status')}**",
        "",
        "## 1. Run matrix and costs",
        "",
        "| # | Ticker | Depth | Status | Base value/share | Basis | Cost (EUR) | Confidence | Eligibility | Analysis status | Point-in-time |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    total_cost = 0.0
    for run in _list(report.get("runs")):
        run = _dict(run)
        cost = _number(run.get("cost_eur")) or 0.0
        total_cost += cost
        lines.append(
            "| "
            + " | ".join(
                [
                    _cell(run.get("order") if run.get("order") is not None else "-"),
                    _cell(run.get("ticker")),
                    _cell(run.get("depth")),
                    _cell(run.get("status")),
                    _cell(_fmt(run.get("base_value_per_share"))),
                    _cell(run.get("base_value_basis") or "-"),
                    _cell(f"{cost:,.4f}"),
                    _cell(run.get("confidence_label") or "-"),
                    _cell(run.get("eligibility_status") or "-"),
                    _cell(run.get("analysis_status") or "-"),
                    _cell(_dict(run.get("valuation_freshness")).get("status") or "-"),
                ]
            )
            + " |"
        )
    if not _list(report.get("runs")):
        lines.append("| - | - | - | - | - | - | - | - | - | - | - |")
    lines.extend(["", f"Total recorded run cost: **EUR {total_cost:,.4f}**."])
    unattempted = _list(report.get("unattempted_runs"))
    if unattempted:
        planned = ", ".join(f"{row.get('ticker')}:{row.get('depth')}" for row in unattempted)
        lines.append(f"Not attempted after budget stop: {planned}.")
    errors = [run for run in _list(report.get("runs")) if _dict(run).get("status") == "error"]
    if errors:
        lines.append("")
        lines.append("Run errors:")
        for run in errors:
            lines.append(f"- {run.get('ticker')} {run.get('depth')}: {run.get('error')}")

    lines.extend(
        [
            "",
            "## 2. Depth benefit (quick -> standard -> deep)",
            "",
            "| Ticker | Quick | Standard | Deep | Standard vs quick | Deep vs standard | Lower uncertainty |",
            "|---|---|---|---|---|---|---|",
        ]
    )
    for comparison in _list(report.get("depth_comparison")):
        comparison = _dict(comparison)
        values = _dict(comparison.get("base_values"))
        transitions = {(_dict(row).get("to_depth")): _dict(row) for row in _list(comparison.get("transitions"))}
        standard_vs_quick = "; ".join(_list(_dict(transitions.get("standard")).get("additional_information"))) or "-"
        deep_vs_standard = "; ".join(_list(_dict(transitions.get("deep")).get("additional_information"))) or "-"
        lines.append(
            "| "
            + " | ".join(
                [
                    _cell(comparison.get("ticker")),
                    _cell(_fmt(values.get("quick"))),
                    _cell(_fmt(values.get("standard"))),
                    _cell(_fmt(values.get("deep"))),
                    _cell(standard_vs_quick),
                    _cell(deep_vs_standard),
                    _cell(comparison.get("lower_uncertainty_depth") or "-"),
                ]
            )
            + " |"
        )
    if not _list(report.get("depth_comparison")):
        lines.append("| - | - | - | - | - | - | - |")

    lines.extend(
        [
            "",
            "## 3. Valuation attribution",
            "",
            "| Ticker | Depth | Baseline | Current | Delta | Delta % | Applied causes |",
            "|---|---|---|---|---|---|---|",
        ]
    )
    for attribution in _list(report.get("attribution")):
        attribution = _dict(attribution)
        applied = [str(_dict(cause).get("cause")) for cause in _list(attribution.get("attributed_causes")) if _dict(cause).get("applied")]
        causes = "; ".join(applied) or "-"
        note = attribution.get("note")
        if note:
            causes = f"{causes} ({note})" if causes != "-" else note
        if attribution.get("status") == "no_baseline":
            causes = "no_baseline"
        lines.append(
            "| "
            + " | ".join(
                [
                    _cell(attribution.get("ticker")),
                    _cell(attribution.get("depth") or "-"),
                    _cell(_fmt(attribution.get("baseline_value"))),
                    _cell(_fmt(attribution.get("current_value"))),
                    _cell(_fmt(attribution.get("delta"))),
                    _cell(_fmt(attribution.get("delta_pct"))),
                    _cell(causes),
                ]
            )
            + " |"
        )
    if not _list(report.get("attribution")):
        lines.append("| - | - | - | - | - | - | - |")

    lines.extend(["", "## 4. Acceptance checks", "", "Rules (deterministic, derived only from the compact record):", ""])
    for name in CHECK_NAMES:
        lines.append(f"- `{name}`: {ACCEPTANCE_CHECK_RULES[name]}")
    lines.extend(["", "Generalization sub-check rules (per ticker, from the same compact record):", ""])
    for name in GENERALIZATION_SUBCHECK_NAMES:
        lines.append(f"- `{name}`: {GENERALIZATION_SUBCHECK_RULES[name]}")
    lines.extend(["", "Per-ticker status uses the deepest successful run for that ticker.", ""])
    header = ["Ticker (depth)"] + [name.replace("_", " ") for name in CHECK_NAMES]
    lines.append("| " + " | ".join(header) + " |")
    lines.append("|" + "---|" * len(header))
    for entry in _list(report.get("acceptance")):
        entry = _dict(entry)
        checks = _dict(entry.get("checks"))
        label = f"{entry.get('ticker')} ({entry.get('depth') or 'no run'})"
        lines.append("| " + " | ".join([_cell(label)] + [_cell(checks.get(name, "refused")) for name in CHECK_NAMES]) + " |")
    if not _list(report.get("acceptance")):
        lines.append("| - |" + " - |" * len(CHECK_NAMES))

    lines.extend(["", "## 5. Known vs unseen tickers", "", "| Ticker | Scope |", "|---|---|"])
    for row in _list(report.get("classification_scope")):
        row = _dict(row)
        lines.append(f"| {_cell(row.get('ticker'))} | {_cell(row.get('scope'))} |")
    if not _list(report.get("classification_scope")):
        lines.append("| - | - |")
    known = [str(_dict(row).get("ticker")) for row in _list(report.get("classification_scope")) if _dict(row).get("scope") == "known"]
    lines.append("")
    lines.append(f"Known set supplied: {', '.join(known) if known else '(none - all tickers treated as unseen)'}.")

    budget = _dict(report.get("budget"))
    cost_summary = _dict(report.get("cost_summary"))
    lines.extend(
        [
            "",
            "## 6. Budget accounting",
            "",
            f"- Total shared-client budget: EUR {_fmt(budget.get('total_budget_eur'), 4)}",
            f"- Per-run affordability allowance (pre-run gate): EUR {_fmt(budget.get('budget_per_run_eur'), 4)}",
            f"- Spent by the shared client in this batch: EUR {_fmt(budget.get('spent_eur'), 4)}",
            f"- Remaining shared-client budget: EUR {_fmt(budget.get('remaining_eur'), 4)}",
            f"- Prior milestone spend: EUR {_fmt(cost_summary.get('prior_spend_eur'), 4)}",
            f"- Cumulative milestone spend estimate: EUR {_fmt(cost_summary.get('cumulative_spend_eur'), 4)}",
            f"- Recorded run cost sum: EUR {_fmt(cost_summary.get('run_costs_eur'), 4)}",
            f"- Budget exhausted in this batch: {_fmt(cost_summary.get('budget_exhausted'))}",
        ]
    )
    if "within_budget" in cost_summary:
        lines.append(f"- Run costs within the total budget: {_fmt(cost_summary.get('within_budget'))}")
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Markdown/JSON consistency self-check
# ---------------------------------------------------------------------------
def _split_markdown_row(line: str) -> list[str]:
    text = line.strip()
    text = text.removeprefix("|")
    text = text.removesuffix("|")
    protected = text.replace("\\|", "\x00")
    return [cell.strip().replace("\x00", "|") for cell in protected.split("|")]


def _table_rows(markdown: str, heading: str) -> list[list[str]]:
    lines = markdown.splitlines()
    try:
        start = lines.index(heading)
    except ValueError as exc:
        raise ReportConsistencyError(f"missing Markdown section {heading!r}") from exc
    rows = []
    for line in lines[start + 1 :]:
        if line.startswith("## "):
            break
        if not line.startswith("|"):
            continue
        cells = _split_markdown_row(line)
        if cells and all(cell and set(cell) <= {"-"} for cell in cells):
            continue
        rows.append(cells)
    return rows


def assert_report_consistency(report: dict) -> dict:
    """Re-derive MD-visible facts from the report dict and assert the Markdown contains them.

    Checks per-ticker generalization verdicts (recomputed from the run records), base values in the
    run matrix, and applied attribution causes. Raises :class:`ReportConsistencyError` on any
    disagreement so a divergent Markdown artifact can never pass silently.
    """
    report = _dict(report)
    markdown = render_markdown(report)
    problems = []
    deepest = _deepest_records(report.get("runs"))

    generalization_rows = [row for row in _table_rows(markdown, "## 4. Acceptance checks") if len(row) == len(CHECK_NAMES) + 1 and row[0] != "Ticker (depth)"]
    by_label = {row[0]: row for row in generalization_rows}
    for entry in _list(report.get("acceptance")):
        entry = _dict(entry)
        ticker = entry.get("ticker")
        label = f"{ticker} ({entry.get('depth') or 'no run'})"
        record = deepest.get(ticker)
        expected = assess_generalization(record)["overall"] if record else "refused"
        json_status = _dict(entry.get("checks")).get("generalization")
        structured = entry.get("generalization")
        if structured is not None and _dict(structured).get("overall") != json_status:
            problems.append(f"{ticker}: structured generalization {_dict(structured).get('overall')} != acceptance check {json_status}")
        if json_status != expected:
            problems.append(f"{ticker}: acceptance generalization {json_status} != recomputed {expected}")
        row = by_label.get(label)
        if row is None:
            problems.append(f"{ticker}: Markdown acceptance row '{label}' missing")
        elif row[-1] != expected:
            problems.append(f"{ticker}: Markdown generalization '{row[-1]}' != recomputed '{expected}'")

    matrix_rows = [row for row in _table_rows(markdown, "## 1. Run matrix and costs") if len(row) == 11 and row[0] != "#"]
    matrix = {(row[1], row[2]): row for row in matrix_rows}
    for run in _list(report.get("runs")):
        run = _dict(run)
        key = (str(run.get("ticker")), str(run.get("depth")))
        expected = _fmt(run.get("base_value_per_share"))
        row = matrix.get(key)
        if row is None:
            problems.append(f"run {key}: Markdown matrix row missing")
        elif row[4] != expected:
            problems.append(f"run {key}: Markdown base value '{row[4]}' != report '{expected}'")

    attribution_rows = [row for row in _table_rows(markdown, "## 3. Valuation attribution") if len(row) == 7 and row[0] != "Ticker"]
    attribution_by_ticker = {row[0]: row for row in attribution_rows}
    for attribution in _list(report.get("attribution")):
        attribution = _dict(attribution)
        ticker = str(attribution.get("ticker"))
        row = attribution_by_ticker.get(ticker)
        if row is None:
            problems.append(f"{ticker}: Markdown attribution row missing")
            continue
        cell = row[6]
        for cause in _list(attribution.get("attributed_causes")):
            cause = _dict(cause)
            if cause.get("applied") and str(cause.get("cause")) not in cell:
                problems.append(f"{ticker}: applied cause '{cause.get('cause')}' missing from Markdown attribution")
        if attribution.get("unexplained") and attribution.get("note") and str(attribution["note"]) not in cell:
            problems.append(f"{ticker}: unexplained-change note missing from Markdown attribution")

    if problems:
        raise ReportConsistencyError("Markdown/JSON disagreement: " + "; ".join(problems))
    return {"status": "passed", "generalization_rows": len(generalization_rows), "matrix_rows": len(matrix_rows), "attribution_rows": len(attribution_rows)}


def _finalize_artifacts(out_json: Path, out_md: Path, report: dict) -> None:
    """Run the consistency self-check, mark the result, and always write the artifacts."""
    try:
        assert_report_consistency(report)
    except ReportConsistencyError as exc:
        report["consistency_check"] = "failed"
        report["consistency_error"] = str(exc)
        _write_artifacts(out_json, out_md, report)
        raise
    report["consistency_check"] = "passed"
    _write_artifacts(out_json, out_md, report)


# ---------------------------------------------------------------------------
# Live batch execution
# ---------------------------------------------------------------------------
def _load_pipeline():
    """Import the production pipeline lazily so this module is import-safe for tests."""
    src = str(ROOT / "src")
    if src not in sys.path:
        sys.path.insert(0, src)
    from invest.ai.provider import resolve_ai_config
    from invest.analysis.orchestrator import analyze_ticker
    from invest.company.ai import BudgetExceededError, OpenAIClient
    from invest.config import env, load_dotenv, sec_user_agent
    from invest.data.http import CachedHttpClient

    load_dotenv()
    _ai_config = resolve_ai_config()
    return {
        "analyze_ticker": analyze_ticker,
        "BudgetExceededError": BudgetExceededError,
        "OpenAIClient": OpenAIClient,
        "env": env,
        "ai_api_key_env_var": _ai_config.api_key_env_var,
        "ai_provider": _ai_config.provider,
        "sec_user_agent": sec_user_agent,
        "CachedHttpClient": CachedHttpClient,
    }


def load_baselines(path: str | None) -> dict:
    """Load an optional ticker -> {"value": ...} baseline mapping (numbers are accepted too)."""
    if not path:
        return {}
    payload = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("--baselines-json must contain a JSON object mapping ticker -> {value}")
    baselines = {}
    for ticker, entry in payload.items():
        key = str(ticker).strip().upper()
        if isinstance(entry, dict):
            baselines[key] = entry
        else:
            baselines[key] = {"value": entry}
    return baselines


def _write_artifacts(out_json: Path, out_md: Path, report: dict) -> None:
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text(render_markdown(report), encoding="utf-8")


def run_batch(args) -> dict:
    """Execute the ticker x depth matrix with a shared client and return the assembled report."""
    pipeline = _load_pipeline()
    as_of = parse_as_of(args.as_of) or datetime.now(UTC)
    tickers = [item.strip().upper() for item in split_csv(args.tickers) if item.strip()]
    depths = [item.strip().lower() for item in split_csv(args.depths) if item.strip()]
    if not tickers:
        raise ValueError("--tickers must contain at least one ticker")
    if not depths:
        raise ValueError("--depths must contain at least one depth")
    unknown = [depth for depth in depths if depth not in DEPTH_ORDER]
    if unknown:
        raise ValueError(f"unknown research depth(s): {', '.join(unknown)} (expected quick, standard, deep)")
    if float(args.total_budget) <= 0:
        raise ValueError("--total-budget must be positive")
    if float(args.budget_per_run) < 0:
        raise ValueError("--budget-per-run must be non-negative")
    cache_dir = Path(args.cache_dir).expanduser()
    ai_cache = cache_dir / "_ai_cache"
    ai_cache.mkdir(parents=True, exist_ok=True)
    known_tickers = {item.strip().upper() for item in split_csv(args.known_tickers)}
    baselines = load_baselines(args.baselines_json)
    out_json = Path(args.out_json).expanduser()
    out_md = Path(args.out_md).expanduser()
    generated_at = datetime.now(UTC)
    fingerprint = implementation_fingerprint()
    if getattr(args, "fingerprint_out", None):
        fingerprint_path = Path(args.fingerprint_out).expanduser()
        fingerprint_path.parent.mkdir(parents=True, exist_ok=True)
        fingerprint_path.write_text(json.dumps(fingerprint, indent=2) + "\n", encoding="utf-8")

    ai_http = pipeline["CachedHttpClient"](cache_dir=ai_cache, user_agent=pipeline["sec_user_agent"](), min_interval_seconds=0.0)
    _client_kwargs = {"api_key": pipeline["env"](pipeline.get("ai_api_key_env_var") or "OPENAI_API_KEY"), "budget_eur": float(args.total_budget), "http": ai_http, "cache_dir": ai_cache}
    if pipeline.get("ai_provider"):
        _client_kwargs["provider"] = pipeline["ai_provider"]
    client = pipeline["OpenAIClient"](**_client_kwargs)

    plan = [(ticker, depth) for ticker in tickers for depth in depths]
    runs = []
    unattempted = []
    print(
        f"Package N: {len(tickers)} ticker(s) x {len(depths)} depth(s) | total budget EUR {float(args.total_budget):.2f} | "
        f"per-run allowance EUR {float(args.budget_per_run):.2f} | as-of {as_of.isoformat()}",
        flush=True,
    )
    for index, (ticker, depth) in enumerate(plan):
        if client.spent_eur + float(args.budget_per_run) > float(args.total_budget) + 1e-9:
            runs.append(
                {
                    "ticker": ticker,
                    "depth": depth,
                    "status": "budget_exhausted",
                    "error": (f"budget_exhausted: spent EUR {client.spent_eur:.4f} + per-run allowance EUR {float(args.budget_per_run):.4f} exceeds total budget EUR {float(args.total_budget):.4f}"),
                    "cost_eur": 0.0,
                    "order": index,
                }
            )
            unattempted = [{"ticker": remaining_ticker, "depth": remaining_depth, "order": position} for position, (remaining_ticker, remaining_depth) in enumerate(plan[index + 1 :], start=index + 1)]
            break
        spent_before = client.spent_eur
        print(f"[{index + 1}/{len(plan)}] {ticker} depth={depth} running...", flush=True)
        try:
            result = pipeline["analyze_ticker"](
                ticker,
                as_of=as_of,
                research_depth=depth,
                budget_eur=float(args.total_budget) - client.spent_eur,
                refresh=False,
                cache_dir=cache_dir / ticker.lower(),
                ai_client=client,
            )
        except pipeline["BudgetExceededError"] as exc:
            runs.append(
                {
                    "ticker": ticker,
                    "depth": depth,
                    "status": "budget_exhausted",
                    "error": f"budget_exhausted: {type(exc).__name__}: {exc}",
                    "cost_eur": round(client.spent_eur - spent_before, 6),
                    "order": index,
                }
            )
            unattempted = [{"ticker": remaining_ticker, "depth": remaining_depth, "order": position} for position, (remaining_ticker, remaining_depth) in enumerate(plan[index + 1 :], start=index + 1)]
            break
        except Exception as exc:  # one failed run must not abort the batch
            cost = round(client.spent_eur - spent_before, 6)
            runs.append({"ticker": ticker, "depth": depth, "status": "error", "error": f"{type(exc).__name__}: {exc}", "cost_eur": cost, "order": index})
            print(f"[{index + 1}/{len(plan)}] {ticker} depth={depth} ERROR: {type(exc).__name__}: {exc}", flush=True)
        else:
            cost = round(client.spent_eur - spent_before, 6)
            record = extract_run_record(result, ticker, depth, cost_eur=cost, order=index)
            runs.append(record)
            print(
                f"[{index + 1}/{len(plan)}] {ticker} depth={depth} ok | base {record.get('base_value_per_share')} | cost EUR {cost:.4f}",
                flush=True,
            )
            del result
        report = assemble_report(
            tickers=tickers,
            depths=depths,
            as_of=as_of,
            cache_dir=cache_dir,
            runs=runs,
            unattempted=unattempted,
            baselines=baselines,
            known_tickers=known_tickers,
            total_budget_eur=float(args.total_budget),
            budget_per_run_eur=float(args.budget_per_run),
            prior_spend_eur=float(args.prior_spend_eur),
            spent_eur=client.spent_eur,
            generated_at=generated_at,
            fingerprint=fingerprint,
        )
        _finalize_artifacts(out_json, out_md, report)
    report = assemble_report(
        tickers=tickers,
        depths=depths,
        as_of=as_of,
        cache_dir=cache_dir,
        runs=runs,
        unattempted=unattempted,
        baselines=baselines,
        known_tickers=known_tickers,
        total_budget_eur=float(args.total_budget),
        budget_per_run_eur=float(args.budget_per_run),
        prior_spend_eur=float(args.prior_spend_eur),
        spent_eur=client.spent_eur,
        generated_at=datetime.now(UTC),
        fingerprint=fingerprint,
    )
    _finalize_artifacts(out_json, out_md, report)
    print(f"Wrote {out_json} and {out_md}", flush=True)
    return report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run the Package N acceptance matrix for Milestone 7.2G.")
    parser.add_argument("--tickers", required=True, help="Comma-separated tickers, e.g. NFLX,ADBE,JPM,KO")
    parser.add_argument("--depths", default="quick,standard,deep", help="Comma-separated research depths (order preserved)")
    parser.add_argument("--as-of", default=None, help="Point-in-time cutoff ISO-8601 with timezone (default: now UTC)")
    parser.add_argument("--cache-dir", default=str(ROOT / ".cache" / "invest" / "analyze"), help="Warm analysis cache root")
    parser.add_argument("--budget-per-run", type=float, default=0.6, help="Per-run affordability allowance for the pre-run ceiling gate")
    parser.add_argument("--total-budget", type=float, default=4.0, help="Hard shared OpenAI budget in EUR for the whole batch")
    parser.add_argument("--prior-spend-eur", type=float, default=DEFAULT_PRIOR_SPEND_EUR, help="Prior milestone spend added to the cumulative estimate")
    parser.add_argument("--baselines-json", default=None, help="Optional JSON mapping ticker -> {value} (optional classification) for attribution")
    parser.add_argument("--known-tickers", default="", help="Comma-separated tickers treated as known; all others are unseen")
    parser.add_argument("--out-json", default=str(DEFAULT_OUT_DIR / "package_n.json"), help="Comparison JSON output path")
    parser.add_argument("--out-md", default=str(DEFAULT_OUT_DIR / "package_n.md"), help="Markdown report output path")
    parser.add_argument("--fingerprint-out", default=None, help="Optional path to write the implementation fingerprint JSON before a blind run")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        report = run_batch(args)
    except ReportConsistencyError as exc:
        print(f"package_n runner consistency check FAILED: {exc}", file=sys.stderr)
        return 3
    except (ValueError, OSError) as exc:
        print(f"package_n runner failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    ok_runs = [run for run in report.get("runs", []) if run.get("status") == "ok"]
    if report.get("run_status") == "complete":
        return 0
    return 1 if ok_runs else 2


if __name__ == "__main__":
    raise SystemExit(main())
