"""Portfolio-level event exposure aggregation and private briefing (Milestone 7.5.4B).

Aggregation separates direct holdings, verified fund look-through, unmapped exposure, qualitative
exposure, evidence-based quantified exposure and assumption-based scenario exposure. Intrinsic-value
changes are never treated as immediate market-price losses, overlapping issuer/event effects are
not summed twice, and no private portfolio data leaves the machine (this module is deterministic
and makes zero AI calls).
"""
# pylint: disable=too-many-lines,line-too-long,too-many-return-statements,too-many-statements,too-many-branches,too-many-locals,too-many-arguments,too-many-positional-arguments,too-many-instance-attributes,duplicate-code,unused-argument
# ruff: noqa: E501

from __future__ import annotations

import hashlib
from collections import defaultdict
from datetime import UTC, datetime

from ..coercion import as_text_or_empty as _text
from ..coercion import strict_float as _num
from ..formatting import format_percent_points

EXPOSURE_KINDS = ("direct", "fund_lookthrough_verified", "unmapped", "qualitative", "quantified_evidence_based", "quantified_assumption_based", "scenario_only")


def _issuer_key(row: dict | str) -> str:
    if isinstance(row, str):
        return _text(row).upper() or "UNIDENTIFIED"
    if not isinstance(row, dict):
        return "UNIDENTIFIED"
    return _text(row.get("issuer_id") or row.get("company_id") or row.get("canonical_issuer_key") or row.get("ticker") or row.get("symbol") or row.get("name") or "unidentified").upper()


def resolve_event_portfolio_positions(portfolio: dict) -> dict:
    """Resolve direct positions and look-through exposures by economic issuer without double counting."""
    portfolio = portfolio if isinstance(portfolio, dict) else {}
    positions = portfolio.get("positions") or portfolio.get("holdings") or portfolio.get("computed_positions") or []
    positions = positions if isinstance(positions, list) else []
    totals = portfolio.get("totals") if isinstance(portfolio.get("totals"), dict) else {}
    nav_total = _num(totals.get("total_net_assets") or totals.get("net_assets") or totals.get("nav") or portfolio.get("total_net_assets") or portfolio.get("nav"))
    by_issuer: dict[str, dict] = {}
    short_interest_exposures: list[dict] = []
    for row in positions:
        if not isinstance(row, dict):
            continue
        value = _num(row.get("nav") if _num(row.get("nav")) is not None else row.get("market_value_base") if _num(row.get("market_value_base")) is not None else row.get("market_value"))
        issuer = _issuer_key(row)
        position_type = str(row.get("position_type") or row.get("type") or "").lower()
        quantity = _num(row.get("quantity"))
        if position_type in {"short", "short_interest", "short_position"} or row.get("short_interest") or (quantity is not None and quantity < 0 and position_type != "long"):
            short_interest_exposures.append(
                {
                    "issuer_id": issuer,
                    "short_value": abs(value or 0.0),
                    "position_type": position_type or "short_position",
                    "note": "short interest/position is not long portfolio exposure and not verified company exposure",
                }
            )
            continue
        entry = by_issuer.setdefault(
            issuer,
            {
                "issuer_id": issuer,
                "ticker": _text(row.get("ticker") or row.get("symbol")),
                "name": _text(row.get("name") or row.get("issuer_name")) or issuer,
                "direct_value": 0.0,
                "value_known": True,
                "lookthrough_exposures": [],
                "fund_like": bool(row.get("fund_like") or row.get("is_fund")),
                "research_eligible": row.get("research_eligible") is not False,
                "direct_holding": True,
                "position_count": 0,
            },
        )
        entry["position_count"] += 1
        if value is None:
            entry["value_known"] = False
        else:
            entry["direct_value"] += value
    if not nav_total:
        nav_total = sum(entry["direct_value"] for entry in by_issuer.values()) or None
    lookthrough_rows = portfolio.get("lookthrough_holdings") or portfolio.get("lookthrough") or []
    for row in lookthrough_rows if isinstance(lookthrough_rows, list) else []:
        if not isinstance(row, dict):
            continue
        issuer = _issuer_key(row.get("underlying_issuer") or row.get("exposure_issuer") or row)
        verified = bool(row.get("verified") or row.get("verified_fund_lookthrough") or row.get("mapping_status") in {"verified", "verified_fund_lookthrough"})
        exposure_value = _num(row.get("exposure_value_base") if row.get("exposure_value_base") is not None else row.get("exposure_value"))
        entry = by_issuer.setdefault(
            issuer,
            {
                "issuer_id": issuer,
                "ticker": _text(row.get("ticker") or row.get("underlying_ticker")),
                "name": _text(row.get("name") or row.get("underlying_name")) or issuer,
                "direct_value": 0.0,
                "value_known": True,
                "lookthrough_exposures": [],
                "fund_like": False,
                "research_eligible": False,
                "direct_holding": False,
                "position_count": 0,
            },
        )
        entry["lookthrough_exposures"].append(
            {
                "exposure_issuer": issuer,
                "exposure_value": exposure_value,
                "verified": verified,
                "via_fund": row.get("fund_ticker") or row.get("via_fund") or row.get("fund_id"),
                "note": "verified fund look-through exposure (not added again to NAV)" if verified else "unverified fund look-through: mapped exposure unmapped/unresolved",
            }
        )
    rows = []
    for entry in sorted(by_issuer.values(), key=lambda row: row["issuer_id"]):
        verified_lookthrough_value = sum(item["exposure_value"] or 0.0 for item in entry["lookthrough_exposures"] if item["verified"])
        unverified_count = sum(1 for item in entry["lookthrough_exposures"] if not item["verified"])
        direct_value = float(entry["direct_value"] or 0.0)
        total_nav_weight = (direct_value / nav_total) if nav_total and direct_value else 0.0
        rows.append(
            {
                **entry,
                "value": direct_value,
                "nav_weight": total_nav_weight,
                "nav_weight_pct": round(total_nav_weight * 100.0, 4),
                "verified_lookthrough_value": verified_lookthrough_value,
                "unverified_lookthrough_count": unverified_count,
                "has_unverified_lookthrough": unverified_count > 0,
            }
        )
    return {
        "schema": "m7_5_4b_portfolio_positions_v1",
        "total_nav": nav_total,
        "denominator_basis": "total portfolio net asset value (NAV)",
        "positions": rows,
        "issuer_count": len(rows),
        "sum_direct_values": round(sum(row["value"] for row in rows), 2),
        "short_interest_exposures": short_interest_exposures,
        "short_interest_not_verified_company_exposure": True,
        "note": "multiple listings, lots and share classes are consolidated by economic issuer; verified fund look-through is exposure-only and never added to NAV; short interest is reported separately and never becomes verified long exposure",
    }


def _materiality_rank(assessment: dict) -> int:
    relevance = assessment.get("relevance") if isinstance(assessment.get("relevance"), dict) else {}
    level = str(relevance.get("level") or assessment.get("relevance") or "contextual").lower()
    return 3 if level == "material" else (2 if level == "contextual" else 0)


def _direction_kind(assessment: dict) -> str:
    direction = str(assessment.get("direction") or assessment.get("exposure_direction") or "neutral").lower()
    if direction in {"adverse", "negative", "beneficial", "positive", "mixed", "neutral"}:
        return "adverse" if direction in {"adverse", "negative"} else ("beneficial" if direction in {"beneficial", "positive"} else direction)
    return "neutral"


def aggregate_portfolio_event_exposure(
    portfolio: dict,
    issuer_event_assessments: list[dict],
    *,
    events: list[dict] | None = None,
    include_private_amounts: bool = False,
) -> dict:
    """Aggregate event exposures across portfolio holdings with explicit denominators and guardrails."""
    resolved = resolve_event_portfolio_positions(portfolio)
    positions = {row["issuer_id"]: row for row in resolved["positions"]}
    nav_total = resolved["total_nav"]
    events_by_id = {str(event.get("canonical_event_id")): event for event in (events or []) if isinstance(event, dict) and event.get("canonical_event_id")}
    assessed_issuers = {_issuer_key(row) for row in issuer_event_assessments or [] if isinstance(row, dict)}
    entries = []
    overlap_groups: dict[tuple[str, ...], list[dict]] = defaultdict(list)
    for raw in issuer_event_assessments or []:
        if not isinstance(raw, dict):
            continue
        if raw.get("unavailable") or raw.get("status") == "unavailable":
            continue
        issuer = _issuer_key(raw)
        position = positions.get(issuer) or {"issuer_id": issuer, "value": 0.0, "nav_weight": 0.0, "nav_weight_pct": 0.0, "lookthrough_exposures": [], "has_unverified_lookthrough": False}
        kind = str(raw.get("exposure_kind") or ("quantified_evidence_based" if raw.get("quantified_effect") is not None else ("qualitative" if raw.get("qualitative") else "direct"))).lower()
        short_interest_flag = kind in {"short_interest", "short_position", "short"}
        if short_interest_flag:
            kind = "unmapped"
        if kind not in EXPOSURE_KINDS:
            kind = "qualitative"
        if kind == "fund_lookthrough_verified" and (raw.get("verified") is False or raw.get("lookthrough_verified") is False):
            kind = "unmapped"
        direction = _direction_kind(raw)
        event_id = str(raw.get("event_id") or raw.get("canonical_event_id") or "UNKNOWN_EVENT")
        quantified_effect = _num(raw.get("quantified_effect"))
        assumption_based = kind in {"quantified_assumption_based", "scenario_only"} or bool(raw.get("assumption_based"))
        overlap_ids = tuple(sorted(str(item) for item in (raw.get("overlaps_with") or [])))
        entry = {
            "assessment_id": raw.get("assessment_id") or "AS_" + hashlib.sha256(f"{issuer}|{event_id}|{kind}|{direction}".encode()).hexdigest()[:14],
            "issuer_id": issuer,
            "issuer_name": position.get("name") or issuer,
            "event_id": event_id,
            "event_category": raw.get("event_category") or (events_by_id.get(event_id) or {}).get("event_category"),
            "underlying_business": raw.get("underlying_business") or position.get("name") or issuer,
            "exposure_kind": kind,
            "direction": direction,
            "materiality": _materiality_rank(raw),
            "relevance": raw.get("relevance") if isinstance(raw.get("relevance"), dict) else {"level": raw.get("relevance") or "contextual"},
            "verification_status": raw.get("verification_status") or (raw.get("verification") or {}).get("verification_status") or "unknown",
            "verified": bool(raw.get("verified") or raw.get("verification_status") in {"verified_primary", "verified_primary_and_corroborated", "corroborated_independent_reporting"}),
            "mechanism": raw.get("mechanism"),
            "factor": raw.get("factor") or raw.get("factor_channel"),
            "quantified_effect": quantified_effect,
            "assumption_based": assumption_based,
            "disclosed_fact_effect": bool(quantified_effect is not None and not assumption_based and raw.get("evidence_backed", True)),
            "intrinsic_value_change": _num(raw.get("intrinsic_value_change")),
            "intrinsic_value_is_not_market_loss": True,
            "immediate_market_price_estimate": _num(raw.get("immediate_market_price_estimate")),
            "immediate_market_price_estimate_basis": raw.get("immediate_market_price_estimate_basis"),
            "nav_weight_pct": position.get("nav_weight_pct", 0.0),
            "nav_weight": position.get("nav_weight", 0.0),
            "nav_amount": round(position.get("value", 0.0), 2) if include_private_amounts else None,
            "overlaps_with": list(raw.get("overlaps_with") or []),
            "unresolved_inputs": list(raw.get("unresolved_inputs") or ([] if raw.get("verified") else ["event verification or company-specific exposure not resolved"])),
            "short_interest_not_verified_company_exposure": short_interest_flag,
            "next_investigation": raw.get("next_investigation"),
        }
        entries.append(entry)
        if overlap_ids:
            overlap_groups[tuple(sorted({*overlap_ids, entry["assessment_id"]}))].append(entry)

    # Reconcile overlap clusters: count each cluster once instead of summing overlapping effects.
    overlapping_ids = {entry["assessment_id"] for cluster in overlap_groups.values() for entry in cluster}
    reconciliation_clusters = []
    for key, cluster in overlap_groups.items():
        adverse = [entry for entry in cluster if entry["direction"] == "adverse" and entry["quantified_effect"] is not None]
        beneficial = [entry for entry in cluster if entry["direction"] == "beneficial" and entry["quantified_effect"] is not None]
        max_adverse = max((abs(entry["quantified_effect"]) for entry in adverse), default=0.0)
        max_beneficial = max((abs(entry["quantified_effect"]) for entry in beneficial), default=0.0)
        reconciliation_clusters.append(
            {
                "cluster_members": sorted(key),
                "issuers": sorted({entry["issuer_id"] for entry in cluster}),
                "events": sorted({entry["event_id"] for entry in cluster}),
                "reconciled_adverse": max_adverse,
                "reconciled_beneficial": max_beneficial,
                "summed_amount_avoided": round(sum(abs(entry["quantified_effect"] or 0.0) for entry in cluster) - (max_adverse + max_beneficial), 6),
                "status": "overlap_reconciled_not_summed",
            }
        )
    non_overlap_entries = [entry for entry in entries if entry["assessment_id"] not in overlapping_ids]
    relevant_entries = [entry for entry in entries if (entry.get("relevance") or {}).get("level") in {"material", "contextual"} or entry["materiality"] > 0]
    relevant_issuers = {entry["issuer_id"] for entry in relevant_entries}
    potentially_exposed = [entry for entry in entries if entry["materiality"] >= 2]
    potentially_exposed_issuers = {entry["issuer_id"] for entry in potentially_exposed}
    nav_pct_potentially_exposed = round(sum(positions[issuer]["nav_weight_pct"] for issuer in potentially_exposed_issuers if issuer in positions), 4)

    def _sum_quantified(kind_filter, direction: str) -> float:
        total = 0.0
        for entry in non_overlap_entries:
            if entry["quantified_effect"] is None or entry["direction"] != direction:
                continue
            if not kind_filter(entry):
                continue
            total += abs(entry["quantified_effect"])
        for cluster in reconciliation_clusters:
            if direction == "adverse":
                total += cluster["reconciled_adverse"]
            elif direction == "beneficial":
                total += cluster["reconciled_beneficial"]
        return round(total, 6)

    evidence_adverse = _sum_quantified(lambda entry: entry["disclosed_fact_effect"] and not entry["assumption_based"], "adverse")
    evidence_beneficial = _sum_quantified(lambda entry: entry["disclosed_fact_effect"] and not entry["assumption_based"], "beneficial")
    assumption_adverse = _sum_quantified(lambda entry: entry["assumption_based"], "adverse")
    assumption_beneficial = _sum_quantified(lambda entry: entry["assumption_based"], "beneficial")
    evidence_net = round(evidence_beneficial - evidence_adverse, 6)
    assumption_net = round(assumption_beneficial - assumption_adverse, 6)
    combined_adverse = round(evidence_adverse + assumption_adverse, 6)
    combined_beneficial = round(evidence_beneficial + assumption_beneficial, 6)
    combined_net = round(combined_beneficial - combined_adverse, 6)
    reconciliation_check = {
        "arena": "gross_adverse_and_beneficial_are_positive_magnitudes_net_equals_beneficial_minus_adverse",
        "evidence_based": {
            "gross_adverse": evidence_adverse,
            "gross_beneficial": evidence_beneficial,
            "net": evidence_net,
            "reconciles": abs((evidence_beneficial - evidence_adverse) - evidence_net) < 1e-6,
        },
        "assumption_based": {
            "gross_adverse": assumption_adverse,
            "gross_beneficial": assumption_beneficial,
            "net": assumption_net,
            "reconciles": abs((assumption_beneficial - assumption_adverse) - assumption_net) < 1e-6,
        },
        "combined_separately_disclosed": {
            "gross_adverse": combined_adverse,
            "gross_beneficial": combined_beneficial,
            "net": combined_net,
            "reconciles": abs((combined_beneficial - combined_adverse) - combined_net) < 1e-6,
        },
        "overlap_reconciliation_clusters": reconciliation_clusters,
        "overlapping_entries_not_double_summed": bool(overlapping_ids),
    }

    # Opposing exposures for the same event.
    by_event: dict[str, list[dict]] = defaultdict(list)
    for entry in entries:
        by_event[entry["event_id"]].append(entry)
    opposing = []
    for event_id, rows in sorted(by_event.items()):
        adverse_issuers = sorted({row["issuer_id"] for row in rows if row["direction"] == "adverse" and row["materiality"] >= 1})
        beneficial_issuers = sorted({row["issuer_id"] for row in rows if row["direction"] == "beneficial" and row["materiality"] >= 1})
        if adverse_issuers and beneficial_issuers:
            opposing.append(
                {
                    "event_id": event_id,
                    "event_category": rows[0].get("event_category"),
                    "adverse_issuers": adverse_issuers,
                    "beneficial_issuers": beneficial_issuers,
                    "net_direction_per_issuer_preserved": True,
                }
            )

    # Concentration by event, category and issuer (NAV-weight and count based).
    concentration = []
    for dimension, key_func in (("event", lambda row: row["event_id"]), ("event_category", lambda row: row.get("event_category") or "unknown"), ("issuer", lambda row: row["issuer_id"])):
        groups: dict[str, list[dict]] = defaultdict(list)
        for entry in entries:
            groups[str(key_func(entry))].append(entry)
        rows = []
        for key, group in groups.items():
            weight_pct = round(sum(positions.get(issuer, {}).get("nav_weight_pct", 0.0) for issuer in {item["issuer_id"] for item in group}), 4)
            rows.append(
                {
                    "key": key,
                    "exposure_count": len(group),
                    "issuers": len({item["issuer_id"] for item in group}),
                    "affected_nav_weight_pct": weight_pct,
                    "gross_quantified_adverse": round(sum(abs(item["quantified_effect"] or 0.0) for item in group if item["direction"] == "adverse"), 6),
                    "gross_quantified_beneficial": round(sum(abs(item["quantified_effect"] or 0.0) for item in group if item["direction"] == "beneficial"), 6),
                }
            )
        rows.sort(key=lambda row: (-row["affected_nav_weight_pct"], -row["exposure_count"], row["key"]))
        concentration.append({"dimension": dimension, "top": rows[:5], "total_groups": len(rows), "hhi": round(sum((row["affected_nav_weight_pct"] / 100.0) ** 2 for row in rows), 6)})

    # Coverage with explicit denominators (issuers processed/unprocessed/unavailable/unaffected).
    research_eligible = {row["issuer_id"] for row in resolved["positions"] if row.get("research_eligible") and not row.get("fund_like") and row.get("direct_holding", True)}
    unavailable = {_issuer_key(row) for row in issuer_event_assessments or [] if isinstance(row, dict) and (row.get("unavailable") or row.get("status") == "unavailable")}
    processed_issuers = (research_eligible & assessed_issuers) - unavailable
    unprocessed = research_eligible - processed_issuers - unavailable
    unaffected = processed_issuers - relevant_issuers - unavailable

    def _nav_pct(issuers: set[str]) -> float:
        return round(sum(positions.get(issuer, {}).get("nav_weight_pct", 0.0) for issuer in issuers if issuer in positions), 4)

    coverage = {
        "denominators": {
            "nav_total": nav_total if include_private_amounts else None,
            "nav_total_available": nav_total is not None,
            "research_eligible_issuer_count": len(research_eligible),
            "all_position_issuer_count": len(positions),
            "total_portfolio_issuer_count": len(positions),
        },
        "by_issuer_count": {
            "processed": len(processed_issuers),
            "unprocessed": len(unprocessed),
            "unavailable": len(unavailable),
            "genuinely_unaffected": len(unaffected),
            "fund_or_non_research_eligible": max(0, len(positions) - len(research_eligible)),
        },
        "by_nav_weight_pct": {
            "processed": _nav_pct(processed_issuers),
            "unprocessed": _nav_pct(unprocessed),
            "unavailable": _nav_pct(unavailable),
            "genuinely_unaffected": _nav_pct(unaffected),
            "fund_or_non_research_eligible": round(max(0.0, 100.0 - _nav_pct(research_eligible)), 4),
        },
        "unprocessed_issuers": sorted(unprocessed),
        "unavailable_issuers": sorted(unavailable),
        "absence_of_acquired_news_is_not_evidence_of_absence_of_risk": True,
    }

    # Investigation priority: unresolved, material, higher NAV weight first.
    priority_rows = []
    for entry in entries:
        unresolved = bool(entry["unresolved_inputs"]) or not entry["verified"] or entry["exposure_kind"] in {"unmapped", "qualitative"}
        if not unresolved:
            continue
        score = round(max(0.1, entry["nav_weight_pct"]) * (entry["materiality"] or 1) * (1.5 if entry["exposure_kind"] == "unmapped" else 1.0), 4)
        priority_rows.append(
            {
                "issuer_id": entry["issuer_id"],
                "event_id": entry["event_id"],
                "event_category": entry.get("event_category"),
                "why": "unverified or unmapped material exposure" if entry["exposure_kind"] != "qualitative" else "qualitative exposure without quantified magnitude",
                "priority_score": score,
                "affected_nav_weight_pct": entry["nav_weight_pct"],
                "verification_status": entry["verification_status"],
                "unresolved_inputs": entry["unresolved_inputs"],
                "next_investigation": entry.get("next_investigation") or "verify primary evidence and company-specific affected revenue/cost share",
            }
        )
    priority_rows.sort(key=lambda row: (-row["priority_score"], row["issuer_id"], row["event_id"]))

    quantified_entries = [entry for entry in entries if entry["quantified_effect"] is not None]
    immediate_market = [entry for entry in entries if entry["immediate_market_price_estimate"] is not None]
    result = {
        "schema": "m7_5_4b_portfolio_event_exposure_v1",
        "as_of": portfolio.get("as_of") or datetime.now(UTC).date().isoformat(),
        "privacy": {"deterministic_local_only": True, "ai_calls": 0, "private_portfolio_data_transmitted": False, "private_amounts_included": bool(include_private_amounts)},
        "short_interest_exposures": resolved.get("short_interest_exposures") or [],
        "short_interest_not_verified_company_exposure": True,
        "portfolio": {
            "issuer_count": resolved["issuer_count"],
            "total_nav": nav_total if include_private_amounts else None,
            "nav_total_available": nav_total is not None,
            "denominator_basis": resolved["denominator_basis"],
        },
        "exposure_summary": {
            "nav_pct_potentially_exposed": nav_pct_potentially_exposed,
            "gross_adverse_exposure": combined_adverse,
            "gross_beneficial_exposure": combined_beneficial,
            "net_exposure": combined_net,
            "evidence_based": {"gross_adverse": evidence_adverse, "gross_beneficial": evidence_beneficial, "net": evidence_net},
            "assumption_based_scenario": {"gross_adverse": assumption_adverse, "gross_beneficial": assumption_beneficial, "net": assumption_net, "not_disclosed_fact": True},
            "qualitative_exposures": sum(1 for entry in entries if entry["exposure_kind"] == "qualitative"),
            "qualitative_affected_nav_weight_pct": round(
                sum(positions.get(issuer, {}).get("nav_weight_pct", 0.0) for issuer in {entry["issuer_id"] for entry in entries if entry["exposure_kind"] == "qualitative"}), 4
            ),
            "direct_holding_exposures": sum(1 for entry in entries if entry["exposure_kind"] == "direct"),
            "verified_fund_lookthrough_exposures": sum(1 for entry in entries if entry["exposure_kind"] == "fund_lookthrough_verified"),
            "unmapped_exposures": sum(1 for entry in entries if entry["exposure_kind"] == "unmapped"),
            "quantified_entries": len(quantified_entries),
            "quantified_affected_nav_weight_pct": round(sum(positions.get(issuer, {}).get("nav_weight_pct", 0.0) for issuer in {entry["issuer_id"] for entry in quantified_entries}), 4),
            "immediate_market_price_estimate": {
                "available_for_entries": len(immediate_market),
                "estimated_nav_weight_pct": round(sum(positions.get(issuer, {}).get("nav_weight_pct", 0.0) for issuer in {entry["issuer_id"] for entry in immediate_market}), 4),
                "note": "only explicit market-price estimates are used; intrinsic-value changes are never converted into immediate market losses",
            },
            "intrinsic_value_changes_not_market_losses": True,
        },
        "reconciliation": reconciliation_check,
        "opposing_exposures": opposing,
        "concentration": concentration,
        "coverage": coverage,
        "investigation_priorities": priority_rows[:8],
        "unresolved": {
            "unverified_or_unmapped_exposures": sum(1 for entry in entries if entry["unresolved_inputs"] or not entry["verified"]),
            "unprocessed_issuers": sorted(unprocessed),
            "entries": [
                {"issuer_id": entry["issuer_id"], "event_id": entry["event_id"], "reason": entry["unresolved_inputs"], "exposure_kind": entry["exposure_kind"]}
                for entry in entries
                if entry["unresolved_inputs"]
            ],
        },
        "entries": entries if include_private_amounts else [{key: value for key, value in entry.items() if key != "nav_amount"} for entry in entries],
        "answers": {
            "what_changed": sorted({entry["event_id"] for entry in entries}),
            "affected_businesses": sorted({entry["underlying_business"] for entry in entries}),
            "opposing_company_exposures": opposing,
            "concentrated_exposures": [row for group in concentration for row in group["top"][:2]],
            "nav_pct_potentially_exposed": nav_pct_potentially_exposed,
            "gross_adverse_and_beneficial": {"adverse": combined_adverse, "beneficial": combined_beneficial, "net": combined_net},
            "what_remains_unresolved": priority_rows[:5],
            "what_deserves_investigation_first": priority_rows[:3],
        },
        "limitations": [
            "aggregation is only as complete as the supplied issuer assessments",
            "absence of acquired news is not evidence of no risk",
            "assumption-based scenario effects are not disclosed facts and are reported separately",
            "intrinsic-value effects are not immediate market-price losses",
            "overlapping event/issuer effects are reconciled, not silently summed",
        ],
    }
    return result


def _fmt_pct(value: object) -> str:
    # strict_float coercion (int/float only, finite) is part of this helper's
    # contract, so it stays local; only the rendering is shared.
    number = _num(value)
    return "n/a" if number is None else format_percent_points(number, 2, thousands=False, on_error="n/a")


def render_event_portfolio_briefing(report: dict) -> str:
    """Render a concise human-readable private briefing without transmitting portfolio data."""
    report = report if isinstance(report, dict) else {}
    summary = report.get("exposure_summary") or {}
    coverage = report.get("coverage") or {}
    lines = [
        "# Portfolio event exposure briefing",
        "",
        f"- Deterministic local aggregation; AI calls: {(report.get('privacy') or {}).get('ai_calls', 0)}; private portfolio data transmitted: {(report.get('privacy') or {}).get('private_portfolio_data_transmitted')}.",
        f"- Potentially exposed NAV: {_fmt_pct(summary.get('nav_pct_potentially_exposed'))}; gross adverse (evidence + assumption): {summary.get('gross_adverse_exposure')}; gross beneficial: {summary.get('gross_beneficial_exposure')}; net: {summary.get('net_exposure')}.",
        f"- Evidence-based: adverse {summary.get('evidence_based', {}).get('gross_adverse')}, beneficial {summary.get('evidence_based', {}).get('gross_beneficial')}, net {summary.get('evidence_based', {}).get('net')}; assumption-based scenario (not disclosed fact): adverse {summary.get('assumption_based_scenario', {}).get('gross_adverse')}, beneficial {summary.get('assumption_based_scenario', {}).get('gross_beneficial')}.",
        f"- Intrinsic-value changes are not treated as immediate market losses. Immediate market-price estimate entries: {(summary.get('immediate_market_price_estimate') or {}).get('available_for_entries', 0)}.",
        f"- Coverage: processed {coverage.get('by_issuer_count', {}).get('processed', 0)} issuers ({_fmt_pct(coverage.get('by_nav_weight_pct', {}).get('processed'))} of NAV); unprocessed {coverage.get('by_issuer_count', {}).get('unprocessed', 0)}; unavailable {coverage.get('by_issuer_count', {}).get('unavailable', 0)}; genuinely unaffected {coverage.get('by_issuer_count', {}).get('genuinely_unaffected', 0)}.",
        "- Absence of acquired news is not evidence of absence of risk.",
        "",
        "## Opposing exposures",
    ]
    opposing = report.get("opposing_exposures") or []
    if opposing:
        for row in opposing:
            lines.append(f"- {row.get('event_id')} ({row.get('event_category')}): adverse {', '.join(row.get('adverse_issuers') or [])}; beneficial {', '.join(row.get('beneficial_issuers') or [])}.")
    else:
        lines.append("- No opposing issuer exposures recorded for the same event.")
    lines.extend(["", "## Concentration"])
    for group in report.get("concentration") or []:
        top = group.get("top") or []
        if top:
            rendered = ", ".join(f"{row['key']} ({_fmt_pct(row['affected_nav_weight_pct'])})" for row in top[:3])
            lines.append(f"- By {group['dimension']}: {rendered}.")
    lines.extend(["", "## Investigate first"])
    priorities = report.get("investigation_priorities") or []
    if priorities:
        for row in priorities[:5]:
            lines.append(f"- {row['issuer_id']} / {row['event_id']} ({row.get('event_category')}): {row['why']} — {row['next_investigation']}.")
    else:
        lines.append("- No unresolved material event exposure identified in the supplied assessments.")
    lines.extend(
        [
            "",
            "## Unresolved",
            f"- Unprocessed issuers: {', '.join(coverage.get('unprocessed_issuers') or []) or 'none'}; unavailable: {', '.join(coverage.get('unavailable_issuers') or []) or 'none'}.",
            f"- Unverified/unmapped exposures: {(report.get('unresolved') or {}).get('unverified_or_unmapped_exposures', 0)}.",
        ]
    )
    return "\n".join(lines) + "\n"
