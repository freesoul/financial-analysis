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
* ``generalization``: pass when the run succeeded and produced a base value; partial when the run
  succeeded with an explicit refusal (no value); refused when the run failed.

The module is deliberately import-safe: production pipeline imports happen inside
``run_batch``/``_load_pipeline``, so the pure helpers can be unit-tested offline.
"""

from __future__ import annotations

import argparse
import itertools
import json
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
    "generalization": "pass: run ok and base value produced; partial: run ok but explicitly refused a value; refused: run failed or not executed.",
}
DEFAULT_PRIOR_SPEND_EUR = 0.40
DEFAULT_OUT_DIR = ROOT / ".cache" / "invest" / "package_n"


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
    resolved_gaps = sum(1 for gap in final_gaps if _dict(gap).get("status") == "resolved")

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
        "base_value_per_share": base_value,
        "base_value_basis": base_basis,
        "point_estimate_justified": bool(result.get("point_estimate_justified")),
        "classification": {
            "archetype": classification.get("archetype"),
            "sector": classification.get("sector"),
            "confidence": classification.get("confidence"),
            "ambiguity_status": ambiguity.get("status") or "none",
            "secondary_archetypes": [str(item) for item in _list(classification.get("secondary_archetypes"))][:5],
            "primary_activity": _trim(classification.get("primary_activity")),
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
            "pair_count": len(_list(drivers.get("pairs"))),
            "coverage_complete": bool(driver_coverage.get("complete")),
        },
        "geopolitical": {
            "revenue_geography_known": bool(geo_coverage.get("revenue_geography_known")),
            "exposure_count": len(_list(geopolitical.get("exposures"))),
        },
        "news": {str(key): _int(value) for key, value in _dict(news.get("summary")).items()},
        "accounting_bridge": {
            "archetype": bridge.get("archetype"),
            "applies_to_forecast": bool(bridge.get("applies_to_forecast")),
            "reliability_cap": bridge.get("reliability_cap"),
            "verification_status": verification.get("status"),
            "fcff_delta_year1": verification.get("fcff_delta_year1"),
        },
        "redflag_coverage": {
            "status": redflag.get("overall"),
            "assessed_fraction": redflag.get("assessed_fraction"),
        },
        "research_loop": {
            "stopping_reasons": [str(reason) for reason in _list(research_loop.get("stopping_reasons"))],
            "unresolved_blocker_count": len(_list(research_loop.get("unresolved_material_blockers"))),
            "resolved_gap_count": resolved_gaps,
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
    elif _int(after_drivers.get("pair_count")) > _int(before_drivers.get("pair_count")):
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
def acceptance_checks(record) -> dict:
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

    if record.get("status", "ok") != "ok":
        checks["generalization"] = "refused"
    elif record.get("base_value_per_share") is not None:
        checks["generalization"] = "pass"
    else:
        checks["generalization"] = "partial"

    return {name: checks[name] for name in CHECK_NAMES}


def _refused_checks() -> dict:
    return {name: "refused" for name in CHECK_NAMES}


# ---------------------------------------------------------------------------
# Attribution and cost summary
# ---------------------------------------------------------------------------
def _observed_causes(record: dict, baseline_classification=None) -> list[str]:
    causes = []
    guidance = _dict(record.get("guidance"))
    if guidance.get("available"):
        causes.append("guidance_available")
    drivers = _dict(record.get("operating_drivers"))
    if drivers.get("available"):
        causes.append("operating_drivers_available")
    bridge = _dict(record.get("accounting_bridge"))
    if bridge.get("applies_to_forecast"):
        causes.append("accounting_bridge_applied")
    freshness = _dict(record.get("financial_freshness"))
    if freshness.get("preliminary_incorporated"):
        causes.append("preliminary_freshness_incorporated")
    elif freshness.get("anchor_may_understate"):
        causes.append("freshness_anchor_may_understate")
    statuses = _dict(_dict(record.get("scenarios")).get("double_count_status"))
    for scenario_id in sorted(statuses):
        status = str(statuses[scenario_id] or "").strip().lower()
        if status not in {"", "not_applicable", "no_reconciliation"}:
            causes.append(f"scenario_double_count:{scenario_id}={status}")
    current_archetype = _dict(record.get("classification")).get("archetype")
    baseline_archetype = _dict(baseline_classification).get("archetype")
    if baseline_archetype and current_archetype and baseline_archetype != current_archetype:
        causes.append(f"classification_changed:{baseline_archetype}->{current_archetype}")
    return causes


def attribute_change(baseline_value, record, *, baseline_classification=None) -> dict:
    """Compare one run's base value with a prior baseline using only observed run evidence.

    ``baseline_value`` may be a number or a ``{"value": number, "classification": {...}}`` mapping.
    No cause is invented: when the value changed but no recorded driver is present the candidate
    list stays empty and a note says the cause is unattributed. Identical values always return a
    zero delta with no candidate causes.
    """
    if isinstance(baseline_value, dict):
        baseline_classification = baseline_classification or baseline_value.get("classification")
        baseline_value = baseline_value.get("value")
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
        "candidate_causes": [],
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
    attribution["candidate_causes"] = _observed_causes(record, baseline_classification)
    if not attribution["candidate_causes"]:
        attribution["note"] = "value changed but no recorded driver explains it; the cause is not fabricated"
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
                    "candidate_causes": [],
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
            acceptance.append({"ticker": ticker, "depth": None, "checks": _refused_checks(), "note": "no successful run"})
        else:
            acceptance.append({"ticker": ticker, "depth": record.get("depth"), "checks": acceptance_checks(record)})
    cost_summary = summarize_costs(runs, prior_spend_eur, total_budget_eur=total_budget_eur)
    return {
        "mode": "package_n_acceptance_runner",
        "milestone": "7.2G",
        "run_status": run_status,
        "generated_at": generated_at.isoformat().replace("+00:00", "Z"),
        "as_of": as_of.isoformat().replace("+00:00", "Z"),
        "cache_dir": str(cache_dir),
        "tickers": tickers,
        "depths": depths,
        "runs": runs,
        "unattempted_runs": unattempted,
        "depth_comparison": build_depth_comparisons(runs),
        "attribution": build_attribution(runs, baselines),
        "acceptance": acceptance,
        "acceptance_check_rules": dict(ACCEPTANCE_CHECK_RULES),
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
    """Render the six required Package N report sections."""
    report = _dict(report)
    lines = [
        "# Package N acceptance run - Milestone 7.2G",
        "",
        f"Generated: {report.get('generated_at')}  ",
        f"As of: {report.get('as_of')}  ",
        f"Cache: `{report.get('cache_dir')}`  ",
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
            "| Ticker | Depth | Baseline | Current | Delta | Delta % | Candidate causes (observed) |",
            "|---|---|---|---|---|---|---|",
        ]
    )
    for attribution in _list(report.get("attribution")):
        attribution = _dict(attribution)
        causes = "; ".join(_list(attribution.get("candidate_causes"))) or "-"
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
# Live batch execution
# ---------------------------------------------------------------------------
def _load_pipeline():
    """Import the production pipeline lazily so this module is import-safe for tests."""
    src = str(ROOT / "src")
    if src not in sys.path:
        sys.path.insert(0, src)
    from invest.analysis.orchestrator import analyze_ticker
    from invest.company.ai import BudgetExceededError, OpenAIClient
    from invest.config import env, load_dotenv, sec_user_agent
    from invest.data.http import CachedHttpClient

    load_dotenv()
    return {
        "analyze_ticker": analyze_ticker,
        "BudgetExceededError": BudgetExceededError,
        "OpenAIClient": OpenAIClient,
        "env": env,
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

    ai_http = pipeline["CachedHttpClient"](cache_dir=ai_cache, user_agent=pipeline["sec_user_agent"](), min_interval_seconds=0.0)
    client = pipeline["OpenAIClient"](api_key=pipeline["env"]("OPENAI_API_KEY"), budget_eur=float(args.total_budget), http=ai_http, cache_dir=ai_cache)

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
        )
        _write_artifacts(out_json, out_md, report)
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
    )
    _write_artifacts(out_json, out_md, report)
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
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        report = run_batch(args)
    except (ValueError, OSError) as exc:
        print(f"package_n runner failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    ok_runs = [run for run in report.get("runs", []) if run.get("status") == "ok"]
    if report.get("run_status") == "complete":
        return 0
    return 1 if ok_runs else 2


if __name__ == "__main__":
    raise SystemExit(main())
