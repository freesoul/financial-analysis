"""Event duration, lifecycle persistence and conditional scenario analysis (Milestone 7.5.4B.1).

Reuses the Milestone 3 ``event_duration_metrics`` machinery (``invest.conditions.model``) while
keeping four things distinct: the event's formal legal duration, its economic-impact duration,
evidence-supported duration distributions, and qualitative conditional scenario paths.

Evidence hierarchy (highest first):
1. explicit effective and expiration/review dates in primary legal/contract text;
2. externally supplied probabilities with provenance;
3. analyst-assumption branches;
4. comparable historical event durations with documented comparability;
5. qualitative conditional scenario paths only - never a numeric median.

A generic category default is never used as an empirical duration. Where quantitative persistence
is unsupported the duration model is explicitly unavailable and scenario paths carry conditions,
observable indicators, upcoming decisions and confidence limitations instead of invented months.
"""
# pylint: disable=too-many-lines,line-too-long,too-many-return-statements,too-many-statements,too-many-branches,too-many-locals,too-many-arguments,too-many-positional-arguments,too-many-instance-attributes,duplicate-code,unused-argument
# ruff: noqa: E501

from __future__ import annotations

import re
from datetime import UTC, date, datetime

from ..conditions.model import DurationBranch, event_duration_metrics
from .event_understanding import classify_event_kind

SCENARIO_PATHS = (
    "rapid_normalization",
    "temporary_disruption",
    "persistent_baseline",
    "partial_escalation",
    "severe_escalation",
    "structural_regime_change",
)

SCENARIO_PATH_CONDITIONS = {
    "rapid_normalization": {
        "condition": "formal reversal, settlement, exemption or rapid operational normalization occurs and no persistent economic adjustment remains",
        "observable_indicators": ["official reversal/repeal/settlement", "restored shipment or licensing approvals", "normalizing spreads/lead times"],
    },
    "temporary_disruption": {
        "condition": "short interruption or transition period is bounded by buffers, inventory, contractual protection or replacement capacity",
        "observable_indicators": ["inventory coverage", "carry-over capacity", "temporary licensing/waiver", "normalization of volumes"],
    },
    "persistent_baseline": {
        "condition": "the announced or enacted condition persists under its current formal basis without material escalation or reversal",
        "observable_indicators": ["formal status unchanged", "compliance/implementation milestones met", "sustained affected volumes/costs"],
    },
    "partial_escalation": {
        "condition": "scope, enforcement, duration or geographic reach is broadened while some exemptions or mitigation remain",
        "observable_indicators": ["expanded covered products/jurisdictions", "stricter licensing/enforcement", "countermeasures announced"],
    },
    "severe_escalation": {
        "condition": "broad escalation, retaliation, conflict or supply loss materially extends the mechanism across products or counterparties",
        "observable_indicators": ["wider restrictions", "retaliatory measures", "physical/contractual supply interruption"],
    },
    "structural_regime_change": {
        "condition": "the mechanism becomes a durable institutional, trade-route or market-structure change rather than a temporary episode",
        "observable_indicators": ["codified long-term policy", "permanent supply-chain redesign", "new recurring compliance regime"],
    },
}

_EVENT_KIND_DURATION_STATUS = {
    "reported_financial_result": "not_applicable_for_disclosed_result",
    "commodity_price_movement": "not_applicable_for_market_observation",
    "economic_observation": "not_applicable_for_market_observation",
    "document_publication": "not_applicable_for_non_event",
    "market_commentary": "not_applicable_for_non_event",
    "speculation": "not_applicable_for_non_event",
    "unverified_claim": "not_applicable_for_non_event",
}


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


def _event_kind_of(event: dict) -> str:
    if event.get("event_kind"):
        return str(event["event_kind"])
    for claim in event.get("claims") or []:
        if isinstance(claim, dict) and claim.get("event_kind"):
            return str(claim["event_kind"])
    claim = {
        "title": event.get("title") or (event.get("claims") or [{}])[0].get("title") if event.get("claims") else event.get("title") or "",
        "summary": event.get("summary") or (event.get("claims") or [{}])[0].get("summary") if event.get("claims") else event.get("summary") or "",
        "text": event.get("raw_text") or event.get("text") or "",
        "event_category": event.get("event_category"),
        "metadata": event.get("metadata") if isinstance(event.get("metadata"), dict) else {},
        "published_at": event.get("published_at") or event.get("announcement_date"),
    }
    if not (claim["title"] or claim["summary"] or claim["text"]):
        return "unverified_claim" if not event.get("event_category") else "material_economic_development"
    return classify_event_kind(claim, as_of=str(event.get("as_of") or "") or None)


def _extract_dates(event: dict) -> tuple[date | None, date | None]:
    parameters = event.get("parameters") if isinstance(event.get("parameters"), dict) else {}
    metadata = event.get("metadata") if isinstance(event.get("metadata"), dict) else {}
    effective = _parse_date(event.get("effective_date") or parameters.get("effective_date") or metadata.get("effective_on") or metadata.get("effective_date"))
    expiration = _parse_date(event.get("expiration_date") or parameters.get("expiration_date") or event.get("review_date") or metadata.get("expiration_date") or metadata.get("review_date"))
    text = " ".join(str(event.get(key) or "") for key in ("title", "summary", "raw_text", "text"))
    if not text and event.get("claims"):
        text = " ".join(str(claim.get("title") or "") + " " + str(claim.get("summary") or "") + " " + str(claim.get("text_excerpt") or "") for claim in event["claims"] if isinstance(claim, dict))
    if effective is None:
        match = re.search(r"(?:effective|takes? effect|in force)\s*(?:on|from|by)?\s*(\d{4}-\d{2}-\d{2})", text, re.IGNORECASE)
        if match:
            effective = _parse_date(match.group(1))
    if expiration is None:
        match = re.search(r"(?:expires?|expiration|sunset|until|through)\s*(?:on|by)?\s*(\d{4}-\d{2}-\d{2})", text, re.IGNORECASE)
        if match:
            expiration = _parse_date(match.group(1))
    return effective, expiration


def _conditional_scenario_paths(
    *,
    event: dict,
    status: str,
    formal_duration_months: float | None,
    evidence_basis: str,
    persistence_factors: list[str],
    escalation_factors: list[str],
    reversal_factors: list[str],
) -> list[dict]:
    paths = []
    for scenario in SCENARIO_PATHS:
        template = SCENARIO_PATH_CONDITIONS[scenario]
        indicator_notes = list(template["observable_indicators"])
        if scenario in {"temporary_disruption", "rapid_normalization"} and reversal_factors:
            indicator_notes = indicator_notes + reversal_factors[:2]
        if scenario in {"partial_escalation", "severe_escalation"} and escalation_factors:
            indicator_notes = indicator_notes + escalation_factors[:2]
        if scenario in {"persistent_baseline", "structural_regime_change"} and persistence_factors:
            indicator_notes = indicator_notes + persistence_factors[:2]
        paths.append(
            {
                "scenario": scenario,
                "condition": template["condition"],
                "observable_indicators": indicator_notes,
                "indicative_resolution_months": formal_duration_months if scenario == "persistent_baseline" and formal_duration_months is not None else None,
                "unweighted": True,
                "is_empirical_probability": False,
                "evidence_basis": evidence_basis if formal_duration_months is not None else "untested_conditional_path",
                "confidence": "conditional_scenario_not_forecast",
            }
        )
    return paths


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
    comparability_evidence: dict | None = None,
) -> dict:
    """Assess remaining duration, persistence conditions and conditional scenario paths for one event."""
    event = event if isinstance(event, dict) else {}
    as_of_date = _as_of_date(as_of)
    status = str(event.get("lifecycle_status") or "announced")
    category = str(event.get("event_category") or "unclassified")
    event_kind = _event_kind_of(event)
    effective, expiration = _extract_dates(event)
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
    formal_duration_months: float | None = None
    open_ended = False
    if effective and expiration and expiration > effective:
        formal_duration_months = round(_months_between(effective, expiration), 2)
        formal_duration = {
            "start": effective.isoformat(),
            "end": expiration.isoformat(),
            "months": formal_duration_months,
            "basis": "explicit_legal_effective_and_expiration_dates",
            "primary_evidence_required": True,
        }
    elif effective and not expiration:
        open_ended = True
        formal_duration = {"start": effective.isoformat(), "end": None, "months": None, "basis": "open_ended_or_no_explicit_expiration", "open_ended": True}

    evidence_quality = evidence_quality or (
        "primary_document" if any(not claim.get("discovery_only") and claim.get("accessible") for claim in (event.get("claims") or [])) else "secondary_or_discovery"
    )
    confidence_level = (
        "moderate_high" if evidence_quality in {"primary_document", "official_legal_text"} else ("low_to_moderate" if any(claim.get("accessible") for claim in (event.get("claims") or [])) else "low")
    )

    persistence = list(persistence_factors or event.get("persistence_factors") or [])
    escalation = list(escalation_factors or event.get("escalation_factors") or [])
    reversal = list(reversal_factors or event.get("reversal_factors") or [])
    dimensions = {
        "formal_effective_duration": formal_duration,
        "legal_expiration": expiration.isoformat() if expiration else None,
        "scheduled_review_dates": scheduled_review_dates,
        "political_dependencies": list(political_dependencies or event.get("political_dependencies") or []),
        "implementation_constraints": list(implementation_constraints or event.get("implementation_constraints") or []),
        "persistence_of_underlying_incentives": persistence,
        "historical_precedents": list(historical_analogues or event.get("historical_analogues") or []),
        "potential_escalation": escalation,
        "potential_reversal": reversal,
    }

    ended = _status_ended(status)
    not_applicable_status = _EVENT_KIND_DURATION_STATUS.get(event_kind)

    # Evidence hierarchy. A generic category default is never used.
    supported_branches: list[DurationBranch] = []
    basis = "unsupported_unknown_duration"
    basis_description = "No evidence-supported quantitative duration exists; no generic category median is presented."
    calibrated_probability = False
    branch_labels: list[str] = []
    evidence_hierarchy_used = "none_quantitative_supported"

    if ended:
        basis = "ended_status_observed"
        basis_description = "The event has ended; remaining duration is observed as zero rather than forecast."
        supported_branches = [DurationBranch(0.0, 1.0, f"ended_{status}")]
        branch_labels = [f"ended_{status}"]
        calibrated_probability = False
        evidence_hierarchy_used = "explicit_status_and_dates"
    elif external_probabilities:
        basis = "externally_sourced_probabilities"
        basis_description = "Externally supplied probabilities; provenance is recorded and not generated internally."
        calibrated_probability = True
        evidence_hierarchy_used = "level_2_external_probabilities_with_provenance"
        for row in external_probabilities:
            if isinstance(row, dict) and row.get("resolution_month") and float(row.get("weight") or 0) > 0:
                supported_branches.append(DurationBranch(float(row["resolution_month"]), float(row["weight"]), str(row.get("scenario") or row.get("label") or "external")))
                branch_labels.append(str(row.get("source") or "external_probability_source"))
    elif analyst_branches:
        basis = "analyst_assumption_branches"
        basis_description = "Analyst-provided branch assumptions, explicitly not empirical probabilities."
        calibrated_probability = False
        evidence_hierarchy_used = "level_3_analyst_assumption_branches"
        for row in analyst_branches:
            if isinstance(row, dict) and row.get("resolution_month") and float(row.get("resolution_month")) > 0:
                weight = float(row.get("weight") or 1.0)
                supported_branches.append(DurationBranch(float(row["resolution_month"]), max(1e-9, weight), str(row.get("scenario") or row.get("label") or "analyst_assumption")))
                branch_labels.append(str(row.get("basis_type") or "analyst_assumption"))
    elif comparable_durations_months:
        basis = "empirical_duration_distribution_from_comparable_events"
        basis_description = "Equal-weighted resolution months of comparable historical events (empirical reference distribution, not a forecast probability)."
        calibrated_probability = False
        evidence_hierarchy_used = "level_4_comparable_event_durations"
        for index, months in enumerate(comparable_durations_months):
            if isinstance(months, (int, float)) and months > 0:
                supported_branches.append(DurationBranch(float(months), 1.0, f"comparable_event_{index + 1}"))
        branch_labels.append("empirical_comparable_durations")
    elif formal_duration_months is not None and not open_ended:
        # Explicit legal dates define formal duration. The probability-basis type remains the legacy
        # unweighted_scenario_paths label for compatibility, while the numeric model is anchored to
        # the explicit dates rather than category defaults.
        basis = "unweighted_scenario_paths"
        basis_description = (
            "Explicit effective and expiration dates define formal duration; unweighted labelled scenarios are conditional "
            "paths, not empirical probabilities or an expected remaining duration distribution."
        )
        calibrated_probability = False
        evidence_hierarchy_used = "level_1_explicit_effective_and_expiration_dates"
        supported_branches = [DurationBranch(formal_duration_months, 1.0, "explicit_formal_effective_duration")]
        branch_labels = ["explicit_formal_effective_duration", "unweighted_labeled_scenarios"]

    duration_available = bool(supported_branches) and not open_ended and not ended
    if ended:
        duration_available = False
    if not_applicable_status:
        duration_available = False
        basis = not_applicable_status
        basis_description = {
            "not_applicable_for_disclosed_result": "A published financial result is a point-in-time disclosure and does not intrinsically require an event-duration model.",
            "not_applicable_for_market_observation": "A statistical or commodity price observation is a market observation and has no intrinsic event duration.",
            "not_applicable_for_non_event": "Commentary, publication or unverified reporting is not an event with a duration.",
        }.get(not_applicable_status, basis_description)
        supported_branches = []
        branch_labels = []
        evidence_hierarchy_used = not_applicable_status
    if open_ended and not supported_branches:
        basis = "open_ended_or_no_explicit_expiration"
        basis_description = "The formal restriction is open-ended (no explicit expiration). Open-ended legal restrictions remain open-ended; no numeric duration is invented."
        evidence_hierarchy_used = "level_1_open_ended_formal_status"
        duration_available = False
    if not supported_branches and basis in {"unsupported_unknown_duration", "open_ended_or_no_explicit_expiration"}:
        basis_description = (
            "Quantitative persistence is unsupported by explicit dates, external probabilities, analyst branches or comparable evidence; "
            "duration is unknown and only conditional scenarios are provided."
        )

    metrics = None
    if supported_branches:
        metrics = event_duration_metrics(supported_branches, horizons=(1.0, 3.0, 6.0, 12.0), survived_months=survived_months if not ended else 0.0)
    elif ended:
        metrics = {"median_duration_months": 0.0, "range_months": [0.0, 0.0], "survived_months": 0.0, "horizons": {}, "basis": basis, "branch_count": 1}

    economic_inputs = dict(economic_duration_inputs or {})
    economic_duration = {
        "event_duration_months": {
            "median_remaining": metrics.get("median_duration_months") if metrics else None,
            "range": metrics.get("range_months") if metrics else None,
            "basis": basis,
            "available": duration_available or ended,
        },
        "economic_impact_duration_months": economic_inputs.get("economic_impact_duration_months", (metrics.get("median_duration_months") if metrics and duration_available else None)),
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
    # Conditional paths are only for events that can have a duration. A reported result,
    # market observation or non-event has no intrinsic duration, so no generic scenario
    # paths or duration descriptions are emitted for it.
    conditional_paths = (
        []
        if not_applicable_status
        else _conditional_scenario_paths(
            event=event,
            status=status,
            formal_duration_months=formal_duration_months,
            evidence_basis=evidence_hierarchy_used,
            persistence_factors=persistence,
            escalation_factors=escalation,
            reversal_factors=reversal,
        )
    )
    observable_indicators = []
    for path in conditional_paths:
        for indicator in path["observable_indicators"]:
            if indicator not in observable_indicators:
                observable_indicators.append(indicator)
    upcoming_decisions = []
    if expiration:
        upcoming_decisions.append({"decision": "scheduled expiration_or_review", "date_or_trigger": expiration.isoformat()})
    for review in scheduled_review_dates:
        if review["date"] not in {row.get("date_or_trigger") for row in upcoming_decisions}:
            upcoming_decisions.append({"decision": "scheduled_review", "date_or_trigger": review["date"], "days_remaining": review["days_remaining"]})
    # Only explicitly supplied upcoming decisions are recorded; no generic milestone
    # ("formal adoption/implementation/appeal") is invented when no date/trigger is known.
    for row in event.get("upcoming_decisions") or []:
        if isinstance(row, dict) and (row.get("decision") or row.get("date_or_trigger")):
            upcoming_decisions.append({"decision": str(row.get("decision") or "explicit_upcoming_decision"), "date_or_trigger": str(row.get("date_or_trigger") or "") or None})
        elif isinstance(row, str) and row.strip():
            upcoming_decisions.append({"decision": row.strip(), "date_or_trigger": None})

    limitations = [
        "duration is not economic-impact duration",
        "no precise probability is invented; AI confidence is not an empirical probability",
    ]
    if not duration_available:
        limitations.append("quantitative persistence is unavailable; conditional scenario paths must not be interpreted as an empirical median or expected duration")
    else:
        limitations.append("scenario paths are conditional and unweighted unless an explicit empirical/external/analyst basis is supplied")
    if basis == "unweighted_scenario_paths":
        limitations.append("numeric duration model is anchored only to explicit legal effective/expiration dates, not to category defaults")

    return {
        "schema": "m7_5_4b_1_event_duration_v2",
        "event_id": event.get("canonical_event_id") or event.get("event_id"),
        "as_of": as_of_date.isoformat(),
        "event_category": category,
        "event_kind": event_kind,
        "lifecycle_status": status,
        "event_start_date": start.isoformat(),
        "event_age_months": round(survived_months, 2),
        "status_assessment": {
            "current_legal_and_factual_status": status,
            "anticipated_effects_distinct_from_observed": True,
            "qualitative_likelihood": likelihood,
            "duration_applicability": not_applicable_status or ("open_ended" if open_ended else ("available" if duration_available else "unknown")),
        },
        "dimensions": dimensions,
        "duration_available": duration_available,
        "duration_model": metrics,
        "probability_basis": {
            "type": basis,
            "calibrated_empirical_probability": calibrated_probability,
            "ai_confidence_is_not_probability": True,
            "branch_basis_labels": sorted(set(branch_labels)),
            "description": basis_description,
            "evidence_hierarchy_used": evidence_hierarchy_used,
            "generic_category_default_used": False,
            "unweighted_paths_presented_as_empirical_median": False,
            "comparability_evidence": comparability_evidence or ({"status": "provided_without_documented_comparability"} if comparable_durations_months else None),
        },
        "conditional_scenario_paths": conditional_paths,
        "persistence_conditions": persistence,
        "reversal_conditions": reversal,
        "observable_indicators": observable_indicators,
        "upcoming_decisions": upcoming_decisions,
        "economic_duration": economic_duration,
        "confidence": {"level": confidence_level, "evidence_quality": evidence_quality, "note": "confidence is not a probability"},
        "falsifiers": list(falsifiers or event.get("invalidation_conditions") or [])
        if not_applicable_status
        else list(
            falsifiers
            or event.get("invalidation_conditions")
            or [
                "official repeal, suspension, reversal or replacement",
                "binding legal ruling invalidating the measure",
                "observed implementation failure contradicting the stated scope",
            ]
        ),
        "next_recommended_review": expiration.isoformat() if expiration else None,
        "limitations": limitations,
    }
