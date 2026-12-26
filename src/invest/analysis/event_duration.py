"""Event duration, lifecycle persistence and unweighted scenario analysis (Milestone 7.5.4B).

Reuses the Milestone 3 ``event_duration_metrics`` machinery (``invest.conditions.model``) while
keeping three things distinct: the event's formal legal duration, its economic-impact duration,
and unweighted scenario paths. No precise probability is invented; AI confidence is never presented
as an empirical probability.
"""
# pylint: disable=too-many-lines,line-too-long,too-many-return-statements,too-many-statements,too-many-branches,too-many-locals,too-many-arguments,too-many-positional-arguments,too-many-instance-attributes,duplicate-code,unused-argument
# ruff: noqa: E501

from __future__ import annotations

from datetime import UTC, date, datetime

from ..conditions.model import DurationBranch, event_duration_metrics

SCENARIO_PATHS = (
    "rapid_normalization",
    "temporary_disruption",
    "persistent_baseline",
    "partial_escalation",
    "severe_escalation",
    "structural_regime_change",
)

DEFAULT_PATH_MONTHS = {
    "rapid_normalization": 3.0,
    "temporary_disruption": 6.0,
    "persistent_baseline": 18.0,
    "partial_escalation": 30.0,
    "severe_escalation": 48.0,
    "structural_regime_change": 60.0,
}

_DURATION_DIMENSIONS = (
    "formal_effective_duration",
    "legal_expiration",
    "scheduled_review_dates",
    "political_dependencies",
    "implementation_constraints",
    "persistence_of_underlying_incentives",
    "historical_precedents",
    "potential_escalation",
    "potential_reversal",
)

_ECONOMIC_DURATION_COMPONENTS = (
    "event_duration_months",
    "economic_impact_duration_months",
    "inventory_absorption",
    "contractual_protection",
    "customer_substitution",
    "capacity_replacement",
    "supply_chain_adjustment",
    "accounting_recognition_lag",
)


def _parse_date(value: object) -> date | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _as_of_date(value: object) -> date:
    parsed = _parse_date(value)
    if parsed is not None:
        return parsed
    if isinstance(value, datetime):
        return value.astimezone(UTC).date()
    return datetime.now(UTC).date()


def _add_months(value: date, months: int) -> date:
    month_index = value.year * 12 + (value.month - 1) + months
    year, month = divmod(month_index, 12)
    month += 1
    for day in (value.day, 30, 29, 28):
        try:
            return date(year, month, min(day, 28 if month == 2 else day))
        except ValueError:
            continue
    return date(year, month, 1)


def _months_between(start: date, end: date) -> float:
    if end <= start:
        return 0.0
    month_diff = (end.year - start.year) * 12 + (end.month - start.month)
    anchor = _add_months(start, month_diff)
    if anchor > end:
        month_diff -= 1
        anchor = _add_months(start, month_diff)
    next_anchor = _add_months(start, month_diff + 1)
    span_days = max(1, (next_anchor - anchor).days)
    return max(0.0, month_diff + (end - anchor).days / span_days)


def _status_ended(status: str) -> bool:
    return status in {"resolved", "reversed", "expired", "superseded"}


def _branch_months(event: dict, status: str, category: str) -> dict[str, float]:
    """Select conservative default horizon paths by event lifecycle and category."""
    months = dict(DEFAULT_PATH_MONTHS)
    if status in {"rumored", "proposed"}:
        months["rapid_normalization"] = 1.0
        months["temporary_disruption"] = 3.0
        months["persistent_baseline"] = 9.0
    elif status in {"effective", "enacted", "formally_adopted", "partially_implemented"}:
        months["rapid_normalization"] = 6.0
    if category in {"product_launch", "guidance_change", "earnings_revision", "management_change", "major_contract", "contract_loss", "litigation", "competition_ruling"}:
        months = {
            "rapid_normalization": 1.0,
            "temporary_disruption": 3.0,
            "persistent_baseline": 6.0,
            "partial_escalation": 12.0,
            "severe_escalation": 18.0,
            "structural_regime_change": 24.0,
        }
    if category == "tariff" and status in {"enacted", "effective", "formally_adopted"}:
        months["persistent_baseline"] = 24.0
        months["partial_escalation"] = 36.0
    return months


def assess_event_duration(
    event: dict,
    *,
    as_of: str | date | datetime | None = None,
    historical_analogues: list[dict] | None = None,
    comparable_durations_months: list[float] | None = None,
    analyst_branches: list[dict] | None = None,
    external_probabilities: list[dict] | None = None,
    political_dependencies: list[str] | None = None,
    implementation_constraints: list[str] | None = None,
    persistence_factors: list[str] | None = None,
    escalation_factors: list[str] | None = None,
    reversal_factors: list[str] | None = None,
    economic_duration_inputs: dict | None = None,
    falsifiers: list[str] | None = None,
    evidence_quality: str | None = None,
) -> dict:
    """Assess remaining duration, persistence conditions and scenario paths for one event."""
    event = event if isinstance(event, dict) else {}
    as_of_date = _as_of_date(as_of)
    status = str(event.get("lifecycle_status") or "announced")
    category = str(event.get("event_category") or "unclassified")
    effective = _parse_date(event.get("effective_date"))
    expiration = _parse_date(event.get("expiration_date"))
    announcement = _parse_date(event.get("announcement_date") or event.get("publication_date") or event.get("first_known_at"))
    start = effective or announcement or as_of_date
    survived_months = _months_between(start, as_of_date)

    scheduled_review_dates = []
    if expiration:
        review_days = (expiration - as_of_date).days
        scheduled_review_dates.append(
            {
                "date": expiration.isoformat(),
                "kind": "expiration_or_review",
                "days_remaining": review_days,
                "months_remaining": round(max(0.0, review_days / 30.4375), 2),
            }
        )
    formal_duration = None
    if effective and expiration and expiration > effective:
        formal_duration = {
            "start": effective.isoformat(),
            "end": expiration.isoformat(),
            "months": round(_months_between(effective, expiration), 2),
            "basis": "explicit_legal_effective_and_expiration_dates",
        }
    elif effective:
        formal_duration = {"start": effective.isoformat(), "end": None, "months": None, "basis": "open_ended_or_no_explicit_expiration"}

    evidence_quality = evidence_quality or (
        "primary_document" if any(not claim.get("discovery_only") and claim.get("accessible") for claim in (event.get("claims") or [])) else "secondary_or_discovery"
    )
    confidence_level = (
        "moderate_high" if evidence_quality in {"primary_document", "official_legal_text"} else ("low_to_moderate" if any(claim.get("accessible") for claim in (event.get("claims") or [])) else "low")
    )

    dimensions = {
        "formal_effective_duration": formal_duration,
        "legal_expiration": expiration.isoformat() if expiration else None,
        "scheduled_review_dates": scheduled_review_dates,
        "political_dependencies": list(political_dependencies or event.get("political_dependencies") or []),
        "implementation_constraints": list(implementation_constraints or event.get("implementation_constraints") or []),
        "persistence_of_underlying_incentives": list(persistence_factors or event.get("persistence_factors") or []),
        "historical_precedents": list(historical_analogues or event.get("historical_analogues") or []),
        "potential_escalation": list(escalation_factors or []),
        "potential_reversal": list(reversal_factors or []),
    }

    basis = "unweighted_scenario_paths"
    if external_probabilities:
        basis = "externally_sourced_probabilities"
    elif analyst_branches:
        basis = "analyst_assumption_branches"
    elif comparable_durations_months:
        basis = "empirical_duration_distribution_from_comparable_events"

    branches: list[DurationBranch] = []
    branch_labels: list[str] = []
    if external_probabilities:
        for row in external_probabilities:
            if isinstance(row, dict) and row.get("resolution_month") and float(row.get("weight") or 0) > 0:
                branches.append(DurationBranch(float(row["resolution_month"]), float(row["weight"]), str(row.get("scenario") or row.get("label") or "external")))
                branch_labels.append(str(row.get("source") or "external_probability_source"))
    elif analyst_branches:
        for row in analyst_branches:
            if isinstance(row, dict) and row.get("resolution_month"):
                weight = float(row.get("weight") or 1.0)
                branches.append(DurationBranch(float(row["resolution_month"]), max(1e-9, weight), str(row.get("scenario") or row.get("label") or "analyst_assumption")))
                branch_labels.append(str(row.get("basis_type") or "analyst_assumption"))
    elif comparable_durations_months:
        for index, months in enumerate(comparable_durations_months):
            if isinstance(months, (int, float)) and months > 0:
                branches.append(DurationBranch(float(months), 1.0, f"comparable_event_{index + 1}"))
        branch_labels.append("empirical_comparable_durations")
    else:
        months_map = _branch_months(event, status, category)
        for scenario in SCENARIO_PATHS:
            branches.append(DurationBranch(months_map[scenario], 1.0, scenario))
        branch_labels.append("unweighted_labeled_scenarios")

    ended = _status_ended(status)
    if ended:
        branches = [DurationBranch(max(0.0, survived_months), 1.0, f"ended_{status}")]

    metrics = event_duration_metrics(branches, horizons=(1.0, 3.0, 6.0, 12.0), survived_months=survived_months if not ended else 0.0)
    if basis == "empirical_duration_distribution_from_comparable_events":
        basis_description = "Equal-weighted resolution months of comparable historical events (empirical reference distribution, not a forecast probability)."
        calibrated_probability = False
    elif basis == "externally_sourced_probabilities":
        basis_description = "Externally supplied probabilities; provenance is recorded and not generated internally."
        calibrated_probability = True
    elif basis == "analyst_assumption_branches":
        basis_description = "Analyst-provided branch assumptions, explicitly not empirical probabilities."
        calibrated_probability = False
    else:
        basis_description = "Unweighted labelled scenario paths; weights are deliberately equal rather than unsupported judgments."
        calibrated_probability = False

    economic_inputs = dict(economic_duration_inputs or {})
    economic_duration = {
        "event_duration_months": {
            "median_remaining": metrics.get("median_duration_months"),
            "range": metrics.get("range_months"),
            "basis": basis,
        },
        "economic_impact_duration_months": economic_inputs.get("economic_impact_duration_months", metrics.get("median_duration_months")),
        "inventory_absorption": economic_inputs.get("inventory_absorption"),
        "contractual_protection": economic_inputs.get("contractual_protection"),
        "customer_substitution": economic_inputs.get("customer_substitution"),
        "capacity_replacement": economic_inputs.get("capacity_replacement"),
        "supply_chain_adjustment": economic_inputs.get("supply_chain_adjustment"),
        "accounting_recognition_lag": economic_inputs.get("accounting_recognition_lag"),
        "note": "event duration is distinct from economic-impact duration; a temporary disruption can have multi-year consequences and a permanent legal restriction can have diminishing economic effects",
    }

    likelihood = (
        "ended"
        if ended
        else {
            "rumored": "uncertain_unverified",
            "proposed": "uncertain_pending_formal_action",
            "announced": "announced_not_yet_effective",
            "formally_adopted": "adopted_implementation_pending",
            "enacted": "enacted_implementation_pending",
            "effective": "effective_active",
            "partially_implemented": "partially_operational",
            "delayed": "deferred_uncertain_timing",
            "challenged": "legally_or_politically_contested",
            "suspended": "temporarily_suspended",
            "amended": "amended_active_state",
            "extended": "extended_active",
        }.get(status, "qualitative_unclassified")
    )

    return {
        "schema": "m7_5_4b_event_duration_v1",
        "event_id": event.get("canonical_event_id"),
        "as_of": as_of_date.isoformat(),
        "event_category": category,
        "lifecycle_status": status,
        "event_start_date": start.isoformat(),
        "event_age_months": round(survived_months, 2),
        "status_assessment": {
            "current_legal_and_factual_status": status,
            "anticipated_effects_distinct_from_observed": True,
            "qualitative_likelihood": likelihood,
        },
        "dimensions": dimensions,
        "duration_model": metrics,
        "probability_basis": {
            "type": basis,
            "calibrated_empirical_probability": calibrated_probability,
            "ai_confidence_is_not_probability": True,
            "branch_basis_labels": sorted(set(branch_labels)),
            "description": basis_description,
        },
        "economic_duration": economic_duration,
        "confidence": {"level": confidence_level, "evidence_quality": evidence_quality, "note": "confidence is not a probability"},
        "falsifiers": list(
            falsifiers
            or event.get("invalidation_conditions")
            or [
                "official repeal, suspension, reversal or replacement",
                "binding legal ruling invalidating the measure",
                "observed implementation failure contradicting the stated scope",
            ]
        ),
        "next_recommended_review": expiration.isoformat() if expiration else None,
        "limitations": [
            "scenario months are unweighted labelled paths unless an explicit empirical/external/analyst basis is supplied",
            "duration is not economic impact duration",
            "no precise probability is invented; AI confidence is not an empirical probability",
        ],
    }
