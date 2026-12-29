"""Economic validation of AI forecasts, peer/history/capacity challenge and adversarial review."""

from __future__ import annotations

import json
import math
import re

from ..coercion import median, to_float
from ..company.ai import OpenAIClient
from ..errors import ProviderError, ValidationError
from ..resources import data_json
from ..valuation.forecasting import OPERATING_FORECAST_METRICS, build_fcff_forecast, historical_incremental_nwc
from .support import containment

_ECONOMIC_VALIDATION_RULES = data_json("analysis/economic_validation_rules.json")
ADVERSARIAL_SYSTEM_PROMPT = _ECONOMIC_VALIDATION_RULES["adversarial_system_prompt"]


def _history_anchors(history: list[dict], actuals: dict) -> dict:
    rows = sorted(history or [], key=lambda row: str(row.get("period_end")))
    revenues = [(float(row["metrics"]["revenue"]), str(row["period_end"])) for row in rows if (row.get("metrics") or {}).get("revenue")]
    growth = None
    if len(revenues) >= 2 and revenues[0][0] > 0:
        years = max(1, int(revenues[-1][1][:4]) - int(revenues[0][1][:4]))
        growth = (revenues[-1][0] / revenues[0][0]) ** (1.0 / years) - 1.0
    margins = []
    capex_ratios = []
    da_ratios = []
    maintenance_da_ratios = []
    rd_ratios = []
    roics = []
    for row in rows:
        m = row.get("metrics") or {}
        if m.get("revenue") and m.get("operating_income") is not None:
            margins.append(float(m["operating_income"]) / float(m["revenue"]))
        if m.get("revenue") and m.get("capex") is not None:
            capex_ratios.append(float(m["capex"]) / float(m["revenue"]))
        if m.get("revenue") and m.get("depreciation_amortization") is not None:
            da = float(m["depreciation_amortization"])
            da_ratios.append(da / float(m["revenue"]))
            amort = float(m.get("amortization_intangible") or 0.0)
            if m.get("amortization_intangible") is not None and da >= amort >= 0:
                maintenance_da_ratios.append((da - amort) / float(m["revenue"]))
        if m.get("revenue") and m.get("rd_expense") is not None:
            rd_ratios.append(float(m["rd_expense"]) / float(m["revenue"]))
    revenue = to_float(actuals.get("revenue"), 0.0)
    operating = to_float(actuals.get("operating_income"), 0.0)
    tax = to_float(actuals.get("cash_tax_rate"), 0.21)
    equity = to_float(actuals.get("stockholders_equity"), 0.0)
    debt = to_float(actuals.get("total_debt"), 0.0)
    cash = to_float(actuals.get("cash_and_investments", actuals.get("cash_and_equivalents")), 0.0)
    invested = equity + debt - cash
    roic = (operating * (1.0 - tax) / invested) if invested > 0 and operating > 0 else None
    if roic is not None:
        roics.append(roic)
    nwc_ratios = []
    for row in rows:
        m = row.get("metrics") or {}
        if m.get("revenue") and m.get("receivables") is not None and m.get("payables") is not None:
            inv = float(m.get("inventory") or 0.0)
            nwc_ratios.append((float(m["receivables"]) + inv - float(m["payables"])) / float(m["revenue"]))
    # Comparable comparator for nwc_pct_incremental_revenue (a delta/delta forecast): matched
    # historical Δoperating-NWC/Δrevenue. The balance/revenue level above is retained only as an
    # explicitly labelled non-comparable diagnostic and is never used for the departure check.
    nwc_incremental = historical_incremental_nwc(rows)
    return {
        "revenue_cagr": growth,
        "operating_margin_avg": median(margins),
        "operating_margin_latest": (operating / revenue) if revenue else None,
        "capex_pct_revenue_median": median(capex_ratios),
        "da_pct_revenue_median": median(da_ratios),
        "da_ex_acq_intangibles_pct_revenue_median": median(maintenance_da_ratios),
        "rd_pct_revenue_median": median(rd_ratios),
        "nwc_pct_incremental_revenue_median": nwc_incremental.get("estimate"),
        "nwc_pooled_incremental": nwc_incremental.get("pooled_estimate"),
        "nwc_incremental_pair_count": nwc_incremental.get("pair_count", 0),
        "nwc_incremental_evidence": nwc_incremental,
        "nwc_balance_pct_revenue_median": median(nwc_ratios),
        "current_roic": roic,
        "roic_median": median(roics),
        "history_years": len(rows),
    }


def _evidence_text(evidence: list[dict], keywords: tuple[str, ...]) -> list[dict]:
    rows = []
    for record in evidence:
        text = str(record.get("text") or "").lower()
        if any(keyword in text for keyword in keywords):
            rows.append(record)
    return rows


def _mechanism_ok(row: dict) -> bool:
    rationale = str(row.get("rationale") or "").strip()
    mechanism = str(row.get("mechanism") or row.get("economic_mechanism") or "").strip()
    return len(rationale) >= 25 and len(mechanism) >= 25


_METRIC_EVIDENCE_KEYWORDS = {
    "capex_pct_revenue": ("capex", "capital expenditure", "capital expenditures", "property and equipment", "purchases of property", "investment in property"),
    "dep_amort_pct_revenue": ("depreciation", "amortization", "amortisation", "d&a"),
    "nwc_pct_incremental_revenue": ("working capital", "receivables", "inventory", "payables", "deferred revenue", "contract liabilit"),
    "revenue_growth": ("backlog", "capacity", "guidance", "outlook", "demand", "subscriber", "customer", "volume", "shipment", "market share", "production"),
    "ebit_margin": ("margin", "pricing", "mix", "operating leverage", "gross profit", "cost pressure", "costs"),
    "cash_tax_rate": ("tax",),
}


_QUANTITATIVE_EVIDENCE_METRICS = {"capex_pct_revenue", "dep_amort_pct_revenue", "nwc_pct_incremental_revenue"}
_NEGATION_TOKENS = {"not", "no", "never", "without", "none", "n't"}


def _sentence_supports_metric(sentence: str, keywords, *, quantitative: bool) -> bool:
    """One sentence supports a metric only affirmatively (and quantitatively where required).

    A keyword-only mention never counts: negated/non-disclosure sentences ("we do not disclose
    forward capex") are excluded by a negation token shortly before the keyword (or anywhere in
    a disclosure sentence), and reinvestment/working-capital support must carry a number.
    """
    if quantitative and not re.search(r"\d", sentence):
        return False
    words = re.findall(r"[a-z']+", sentence)
    for keyword in keywords:
        start = sentence.find(keyword)
        if start < 0:
            continue
        preceding = re.findall(r"[a-z']+", sentence[:start])[-4:]
        if any(word in _NEGATION_TOKENS for word in preceding):
            continue
        if "disclos" in sentence and any(word in _NEGATION_TOKENS for word in words):
            continue
        return True
    return False


def _metric_specific_evidence_ids(row: dict, evidence: list[dict]) -> list[str]:
    """Cited ids whose records affirmatively support this metric in at least one sentence.

    Unknown ids, generic citations, keyword-only mentions, and negated non-disclosure sentences
    never corroborate. Reinvestment/working-capital metrics additionally require a quantitative
    sentence. For revenue/margin replacements only these ids are carried forward.
    """
    metric = str(row.get("metric") or "")
    keywords = _METRIC_EVIDENCE_KEYWORDS.get(metric, ())
    if not keywords:
        return [str(item) for item in (row.get("evidence_ids") or []) if str(item)]
    registry = _evidence_registry(evidence) or {}
    specific: list[str] = []
    for eid in row.get("evidence_ids") or []:
        record = registry.get(str(eid))
        if record is None:
            continue
        haystack = " ".join(str(record.get(key) or "") for key in ("text", "title", "summary", "excerpt", "body", "description", "content")).lower()
        sentences = [part.strip() for part in re.split(r"[.;\n]+", haystack) if part.strip()]
        if any(_sentence_supports_metric(sentence, keywords, quantitative=metric in _QUANTITATIVE_EVIDENCE_METRICS) for sentence in sentences):
            specific.append(str(eid))
    return specific


def _peer_medians(peers: dict) -> dict:
    """Prefer operating medians from direct/verified operating peers when available.

    Broad discovered-peer lists may mix unrelated business models; the peer module already
    separates direct operating competitors from economic analogues. Using the direct basket for
    operating departure checks (and falling back to all included peers only when <3 direct peers
    exist) avoids false departures driven by heterogeneous comparables. Valuation multiples are not
    affected by this selection.
    """
    keys = ("revenue_cagr", "operating_margin", "capex_pct_revenue", "ev_ebitda")
    competitive = peers.get("competitive_analysis") or {}
    direct_tickers = [str(t) for t in (competitive.get("direct_operating_competitors") or []) if t]
    direct_medians = competitive.get("operating_medians_direct") or {}
    if len(dict.fromkeys(direct_tickers)) >= 3 and any(direct_medians.get(key) is not None for key in keys):
        return {key: direct_medians.get(key) for key in keys}
    basket = (peers.get("baskets") or {}).get("direct_operating_competitors") or {}
    members = [str(t) for t in (basket.get("included") or basket.get("members") or []) if t]
    basket_median = basket.get("median") or {}
    if len(dict.fromkeys(members)) >= 3 and any(basket_median.get(key) is not None for key in keys):
        return {key: basket_median.get(key) for key in keys}
    peer_rows = [peer for peer in (peers.get("peer_metrics") or {}).values() if peer.get("included")]
    return {
        "revenue_cagr": median([p.get("revenue_cagr") for p in peer_rows]),
        "operating_margin": median([p.get("operating_margin") for p in peer_rows]),
        "capex_pct_revenue": median([p.get("capex_pct_revenue") for p in peer_rows]),
        "ev_ebitda": median([p.get("ev_ebitda") for p in peer_rows]),
    }


def validate_economic_forecast(  # pylint: disable=too-many-branches,too-many-statements,too-many-locals,unused-argument
    *,
    profile: dict,
    assumptions: list[dict],
    ai_validation: dict,
    history: list[dict],
    peers: dict,
    evidence: list[dict],
    conditions: dict,
    dependencies: dict,
    horizon: int = 5,
) -> dict:
    """Challenge forecast assumptions against history, peers, guidance/capacity evidence and dependencies."""
    anchors = _history_anchors(history, profile.get("actuals", {}))
    assumption_map = {row["metric"]: row for row in assumptions}
    peer_med = _peer_medians(peers)
    guidance_evidence = _evidence_text(evidence, ("guidance", "outlook", "expects", "target", "full year", "backlog"))
    capacity_evidence = _evidence_text(evidence, ("capacity", "utilization", "market share", "backlog", "customers", "production", "shipment", "subscribers", "paid members", "volume"))
    pricing_evidence = _evidence_text(evidence, ("price", "pricing", "yield", "take rate", "asp", "average selling"))
    competitive_evidence = _evidence_text(evidence, ("competition", "competitor", "moat", "switching", "ecosystem", "network"))
    departures = []
    revisions = []
    accepted = []
    material_validation_failures: list[str] = []
    for row in assumptions:
        metric = row.get("metric")
        if metric not in OPERATING_FORECAST_METRICS:
            accepted.append(row)
            continue
        values = [float(v) for v in row.get("values", [])]
        material_reasons = []
        comparator_missing = False
        if metric == "revenue_growth":
            start = values[0] if values else 0.0
            hist = anchors.get("revenue_cagr")
            comparator_missing = hist is None
            if hist is not None and abs(start - hist) > 0.08:
                material_reasons.append(f"start_growth_{start:.1%}_vs_historical_cagr_{hist:.1%}")
            elif hist is None:
                material_reasons.append("revenue_growth_no_historical_comparator")
            if peer_med.get("revenue_cagr") is not None and abs(start - peer_med["revenue_cagr"]) > 0.12:
                material_reasons.append(f"start_growth_{start:.1%}_vs_peer_median_{peer_med['revenue_cagr']:.1%}")
            if max(values, default=0.0) > 0.35:
                material_reasons.append("revenue_growth_above_35pct")
        elif metric == "ebit_margin":
            max_margin = max(values) if values else 0.0
            hist = anchors.get("operating_margin_avg")
            comparator_missing = hist is None
            if hist is not None and abs(max_margin - hist) > 0.06:
                material_reasons.append(f"margin_{max_margin:.1%}_vs_historical_{hist:.1%}")
            elif hist is None:
                material_reasons.append("margin_no_historical_comparator")
            if peer_med.get("operating_margin") is not None and abs(max_margin - peer_med["operating_margin"]) > 0.12:
                material_reasons.append(f"margin_{max_margin:.1%}_vs_peer_median_{peer_med['operating_margin']:.1%}")
        elif metric == "capex_pct_revenue":
            hist = anchors.get("capex_pct_revenue_median")
            comparator_missing = hist is None
            mean_capex = sum(values) / len(values) if values else 0.0
            if hist is not None and abs(mean_capex - hist) > 0.10:
                material_reasons.append(f"capex_{mean_capex:.1%}_vs_historical_{hist:.1%}")
            elif hist is None:
                material_reasons.append("capex_no_historical_comparator")
            da = anchors.get("da_pct_revenue_median")
            maintenance_da = anchors.get("da_ex_acq_intangibles_pct_revenue_median")
            rd_intensity = anchors.get("rd_pct_revenue_median") or 0.0
            # Compare tangible capex with depreciation after stripping acquisition-related intangible
            # amortisation when disclosed; expensed R&D is genuine reinvestment for asset-light firms
            # and is already reflected in EBIT margin, so it prevents a false under-reinvestment flag.
            da_floor = maintenance_da if maintenance_da is not None and da is not None and maintenance_da < da else da
            if (
                da_floor is not None
                and mean_capex < da_floor * 0.5
                and (mean_capex + rd_intensity) < da_floor * 0.5
                and (assumption_map.get("revenue_growth", {}).get("values", [0])[0] or 0) > 0.05
            ):
                material_reasons.append("capex_below_half_of_da_while_growing")
        elif metric == "cash_tax_rate":
            if values and (min(values) < 0.05 or max(values) > 0.40):
                material_reasons.append(f"tax_rate_outside_5_40pct:{min(values):.1%}-{max(values):.1%}")
        elif metric == "nwc_pct_incremental_revenue":
            # Like-for-like: forecast is ΔNWC/Δrevenue, so compare with matched historical
            # Δoperating-NWC/Δrevenue (never a balance/revenue level proxy).
            hist = anchors.get("nwc_pct_incremental_revenue_median")
            comparator_missing = hist is None
            mean_nwc = sum(values) / len(values) if values else 0.0
            # Fail closed on a missing comparator: with zero matched historical pairs a material
            # incremental path (e.g. 27.7%) is never "within envelope"; it departs and can only be
            # accepted via mechanism plus metric-specific evidence below.
            if hist is not None and abs(mean_nwc - hist) > 0.10:
                material_reasons.append(f"nwc_incremental_{mean_nwc:.1%}_vs_historical_incremental_{hist:.1%}")
                instability = (anchors.get("nwc_incremental_evidence") or {}).get("instability") or {}
                if instability.get("unstable"):
                    material_reasons.append("nwc_incremental_history_unstable")
            elif hist is None:
                material_reasons.append("nwc_incremental_no_matched_historical_pairs")
        elif metric == "dep_amort_pct_revenue":
            hist = anchors.get("da_pct_revenue_median")
            comparator_missing = hist is None
            mean_da = sum(values) / len(values) if values else 0.0
            if hist is not None and abs(mean_da - hist) > 0.08:
                material_reasons.append(f"da_{mean_da:.1%}_vs_historical_{hist:.1%}")
            elif hist is None:
                material_reasons.append("da_no_historical_comparator")
        # Terminal assumptions are validated separately from operating rows.
        if material_reasons:
            mechanism_ok = _mechanism_ok(row)
            specific_evidence_ids = _metric_specific_evidence_ids(row, evidence)
            if metric in {"capex_pct_revenue", "dep_amort_pct_revenue", "nwc_pct_incremental_revenue"}:
                # Reinvestment/working-capital departures need citations that exist in the
                # registry and affirmatively (quantitatively) support this metric.
                mechanism_ok = mechanism_ok and bool(specific_evidence_ids)
            elif comparator_missing:
                # No historical comparator: mechanism prose alone cannot justify the path;
                # preserved only when metric-specific evidence actually supports it.
                mechanism_ok = mechanism_ok and bool(specific_evidence_ids)
            has_capacity = bool(capacity_evidence or pricing_evidence or competitive_evidence or guidance_evidence)
            record = {
                "metric": metric,
                "values": values,
                "provenance": row.get("provenance"),
                "material_reasons": material_reasons,
                "mechanism_present": mechanism_ok,
                "rationale": row.get("rationale"),
                "mechanism": row.get("mechanism"),
                "evidence_ids": row.get("evidence_ids", []),
                "metric_specific_evidence_ids": specific_evidence_ids,
                "comparator_missing": comparator_missing,
                "generic_evidence_ids_only": bool(row.get("evidence_ids")) and not specific_evidence_ids,
                "supporting_evidence_found": has_capacity,
            }
            departures.append(record)
            if not mechanism_ok:
                # Require explicit evidence/justification for material departures; fall back to
                # historical anchors for the departing metric rather than trusting an unexplained jump.
                # Replacement is consumed only when it is the unmodified historical anchor:
                # a clamped value different from the anchor has no path-specific support.
                if metric == "revenue_growth" and anchors.get("revenue_cagr") is not None and -0.05 <= float(anchors["revenue_cagr"]) <= 0.25:
                    fallback_value = float(anchors["revenue_cagr"])
                    revised = {
                        **row,
                        "values": [fallback_value] * horizon,
                        "provenance": "derived_calculation",
                        "rationale": "Economic validation fallback: unexplained material departure from historical revenue growth; anchored to historical CAGR.",
                        "mechanism": "Historical growth anchor after rejecting unsupported departure.",
                        "evidence_ids": specific_evidence_ids,
                    }
                elif metric == "ebit_margin" and anchors.get("operating_margin_avg") is not None and 0.0 <= float(anchors["operating_margin_avg"]) <= 0.65:
                    fallback_value = float(anchors["operating_margin_avg"])
                    revised = {
                        **row,
                        "values": [fallback_value] * horizon,
                        "provenance": "derived_calculation",
                        "rationale": "Economic validation fallback: unexplained material departure from historical margin; anchored to historical median margin.",
                        "mechanism": "Historical margin anchor after rejecting unsupported departure.",
                        "evidence_ids": specific_evidence_ids,
                    }
                else:
                    revised = None
                if revised is not None:
                    revisions.append(
                        {
                            "metric": metric,
                            "action": "replaced_with_historical_anchor",
                            "original_values": values,
                            "revised_values": revised["values"],
                            "reasons": material_reasons,
                            "metric_specific_evidence_ids": specific_evidence_ids,
                            "anchor_replacement_support": {"anchor_value": revised["values"][0] if revised["values"] else None, "basis": "unmodified_historical_anchor"},
                        }
                    )
                    accepted.append(revised)
                else:
                    # One bounded anchor replacement is recorded as a sensitivity for traceability.
                    # It is NOT consumed by valuation and does not clear the material failure: an
                    # unsubstantiated reinvestment/working-capital departure stays withheld until
                    # metric-specific evidence supports a path (no gate weakening).
                    _anchor_values = {
                        "capex_pct_revenue": anchors.get("capex_pct_revenue_median"),
                        "dep_amort_pct_revenue": anchors.get("da_pct_revenue_median"),
                        "nwc_pct_incremental_revenue": anchors.get("nwc_pct_incremental_revenue_median"),
                    }
                    _anchor = _anchor_values.get(metric)
                    _revision = {
                        "metric": metric,
                        "action": "kept_but_flagged_unsubstantiated",
                        "original_values": values,
                        "reasons": material_reasons,
                        "metric_specific_evidence_ids": specific_evidence_ids,
                    }
                    if _anchor is not None:
                        _revision["anchor_replacement_sensitivity"] = {
                            "values": [float(_anchor)] * horizon,
                            "basis": "historical_anchor_sensitivity_only_not_consumed",
                            "consumed_in_valuation": False,
                            "original_values": values,
                        }
                    revisions.append(_revision)
                    accepted.append({**row, "economic_validation_flag": "unsubstantiated_material_departure"})
                    # Any operating departure kept without mechanism/evidence support or a
                    # supported anchor replacement is withheld: no publishable central path.
                    material_validation_failures.append(f"unsubstantiated_{metric}_departure")
            else:
                accepted.append({**row, "economic_validation_flag": "justified_with_mechanism"})
        else:
            accepted.append({**row, "economic_validation_flag": "within_historical_peer_envelope"})
    # Forward forecast check for incremental ROIC and capital intensity.
    forecast_checks = []
    fc_validation = {row["metric"]: row for row in accepted if row.get("metric") in OPERATING_FORECAST_METRICS}
    if all(metric in fc_validation for metric in ("revenue_growth", "ebit_margin", "cash_tax_rate", "dep_amort_pct_revenue", "capex_pct_revenue", "nwc_pct_incremental_revenue")):
        try:
            # Validate against the SAME evidence registry as the production forecast. Rebuilding with
            # an empty map previously rejected accepted assumptions whose evidence_ids were valid,
            # producing a spurious `unknown_evidence_ids` rebuild failure while a valuation proceeded.
            evidence_by_id = {record["evidence_id"]: record for record in evidence if record.get("evidence_id")}
            forecast = build_fcff_forecast(profile["actuals"], accepted, horizon=horizon, evidence_by_id=evidence_by_id)
            rows = forecast["rows"]
            implied_roics = []
            roic_years: list[dict] = []
            excluded_roic_years: list[dict] = []
            prev_nopat = float(profile["actuals"].get("operating_income") or 0.0) * (1.0 - float(profile["actuals"].get("cash_tax_rate") or 0.21))
            prev_revenue = float(profile["actuals"].get("revenue") or 0.0)
            # Reinvestment base must include intangible/content investment, not just tangible capex, or a
            # capital-light business (e.g. streaming content expensed via amortization) shows an
            # implausibility-high incremental ROIC because invested capital is understated.
            content_base = float(profile["actuals"].get("capex_intangible") or 0.0) + float(profile["actuals"].get("content_additions") or 0.0) + float(profile["actuals"].get("content_cash") or 0.0)
            intangible_included = content_base > 0.0
            for row in rows:
                intangible = float(row.get("capex_intangible") or 0.0) + float(row.get("content_additions") or 0.0)
                if intangible > 0.0:
                    intangible_included = True
                invested_increment = float(row.get("capex", 0.0)) + intangible - float(row.get("depreciation_amortization", 0.0)) + float(row.get("nwc_change", 0.0))
                nopat = float(row.get("ebit", 0.0)) * (1.0 - float(row.get("cash_tax_rate", 0.21)))
                delta_nopat = nopat - prev_nopat
                revenue_year = float(row.get("adjusted_revenue") or row.get("revenue") or prev_revenue)
                # A quotient is only comparable when net reinvestment is materially positive
                # relative to the scale of the business. Immaterial/negative denominators are
                # diagnosed per-year below — neither proof of extreme returns nor a pass.
                denominator_threshold = 0.005 * max(revenue_year, prev_revenue, 0.0)
                year_record = {
                    "year": row.get("year"),
                    "delta_nopat": delta_nopat,
                    "net_reinvestment": invested_increment,
                    "included_components": {
                        "capex": float(row.get("capex", 0.0)),
                        "intangible_investment": intangible,
                        "depreciation_amortization": float(row.get("depreciation_amortization", 0.0)),
                        "nwc_change": float(row.get("nwc_change", 0.0)),
                    },
                    "revenue": revenue_year,
                    "denominator_pct_revenue": (invested_increment / revenue_year) if revenue_year else None,
                    "materiality_threshold": denominator_threshold,
                }
                if invested_increment <= 0:
                    excluded_roic_years.append({**year_record, "exclusion_reason": "nonpositive_net_reinvestment"})
                elif invested_increment <= denominator_threshold:
                    excluded_roic_years.append({**year_record, "exclusion_reason": "immaterial_positive_net_reinvestment"})
                elif delta_nopat <= 0:
                    excluded_roic_years.append({**year_record, "exclusion_reason": "nonpositive_delta_nopat"})
                else:
                    ratio = delta_nopat / invested_increment
                    implied_roics.append(ratio)
                    roic_years.append({**year_record, "incremental_roic": ratio})
                prev_nopat, prev_revenue = nopat, float(row.get("revenue", prev_revenue))
            avg_roic = median(implied_roics)
            pooled_roic = None
            if roic_years:
                _denom_total = sum(float(y["net_reinvestment"]) for y in roic_years)
                if _denom_total > 0:
                    pooled_roic = sum(float(y["delta_nopat"]) for y in roic_years) / _denom_total
            historical_roic = anchors.get("current_roic") or anchors.get("roic_median")
            # Direct economics behind the quotient (margin path, WC release/build, maintenance
            # investment) are reported alongside so an immaterial denominator cannot hide them.
            _margin_values = [float(v) for v in (fc_validation.get("ebit_margin") or {}).get("values") or []]
            roic_diagnostics = {
                "eligible_years": len(roic_years),
                "excluded_years": excluded_roic_years,
                "year_details": roic_years,
                "pooled_value": pooled_roic,
                "included_investment_components": ["capex", "depreciation_amortization", "nwc_change"] + (["intangible_investment"] if intangible_included else []),
                "intangible_investment_included": bool(intangible_included),
                "average_forecast_ebit_margin": (sum(_margin_values) / len(_margin_values)) if _margin_values else None,
                "historical_operating_margin_average": anchors.get("operating_margin_avg"),
                "historical_operating_margin_latest": anchors.get("operating_margin_latest"),
                "forecast_nwc_change_total": sum(float(r.get("nwc_change", 0.0)) for r in rows),
                "forecast_capex_total": sum(float(r.get("capex", 0.0)) for r in rows),
                "forecast_depreciation_amortization_total": sum(float(r.get("depreciation_amortization", 0.0)) for r in rows),
                "denominator_materiality": "net reinvestment must exceed 0.5% of revenue to enter incremental ROIC",
            }
            if avg_roic is None:
                _immaterial = [y for y in excluded_roic_years if y["exclusion_reason"] == "immaterial_positive_net_reinvestment"]
                check = {
                    "name": "implied_incremental_roic",
                    "value": None,
                    "historical_roic": historical_roic,
                    "status": "denominator_immaterial_not_comparable" if _immaterial else "no_eligible_reinvestment_denominator",
                    "reinvestment_base_reliable": False,
                    "note": (
                        "No forecast year has materially positive net reinvestment, so incremental ROIC is not comparable: "
                        "the quotient is diagnosed from numerator/denominator per year and is neither proof of extreme returns "
                        "nor evidence of plausibility. Margin, working-capital and maintenance-investment checks apply directly."
                    ),
                    **roic_diagnostics,
                }
                forecast_checks.append(check)
            else:
                implausibly_high = avg_roic > 1.0 and not intangible_included
                check = {
                    "name": "implied_incremental_roic",
                    "value": avg_roic,
                    "historical_roic": historical_roic,
                    "status": "warning" if historical_roic is not None and abs(avg_roic - historical_roic) > 0.12 else "pass",
                    **roic_diagnostics,
                }
                if implausibly_high:
                    # The reinvestment base omits expensed content/intangible investment; do not present
                    # the inflated figure as a normal ROIC signal. This applies only to materially
                    # positive denominators — immaterial denominators are diagnosed above.
                    check["status"] = "reinvestment_base_incomplete"
                    check["note"] = (
                        "Implied incremental ROIC exceeds 100% because expensed content/intangible investment is not in the tangible-capital base; treat as not comparable to historical ROIC."
                    )
                    check["reinvestment_base_reliable"] = False
                forecast_checks.append(check)
            if float(forecast.get("metric_safeguards", {}).get("double_tax_guard_violations", 0)) > 0:
                forecast_checks.append({"name": "double_tax_guard", "status": "warning", "value": forecast.get("metric_safeguards", {})})
            # Reinvestment/growth consistency: growth ~ reinvestment rate x incremental ROIC.
            # Report a warning when high growth is paired with implausibly low capital reinvestment
            # or an extreme implied incremental ROIC, so reviewers see the economic mechanism.
            growth_values = [float(v) for v in (fc_validation.get("revenue_growth") or {}).get("values") or []]
            avg_growth = sum(growth_values) / len(growth_values) if growth_values else 0.0
            capex_intensity_values = [float(v) for v in (fc_validation.get("capex_pct_revenue") or {}).get("values") or []]
            da_intensity_values = [float(v) for v in (fc_validation.get("dep_amort_pct_revenue") or {}).get("values") or []]
            avg_capex_intensity = sum(capex_intensity_values) / len(capex_intensity_values) if capex_intensity_values else 0.0
            avg_da_intensity = sum(da_intensity_values) / len(da_intensity_values) if da_intensity_values else 0.0
            consistency_status = "pass"
            consistency_note = None
            rd_intensity_actual = float(anchors.get("rd_pct_revenue_median") or 0.0)
            if avg_growth > 0.08 and avg_capex_intensity + 0.01 < avg_da_intensity * 0.6 and rd_intensity_actual < 0.05:
                consistency_status = "reinvestment_below_depreciation_while_growing"
                consistency_note = (
                    f"forecast growth {avg_growth:.1%} with capex {avg_capex_intensity:.1%} of revenue below 60% of "
                    f"D&A {avg_da_intensity:.1%}; capital intensity is not economically consistent without a documented mechanism"
                )
            if avg_roic is not None and avg_roic > 1.0 and not intangible_included:
                # Only materially positive denominators reach avg_roic; immaterial-denominator
                # years are excluded above and never trigger this extreme-return failure.
                consistency_status = "implied_incremental_roic_extreme"
                consistency_note = f"implied incremental ROIC {avg_roic:.1%} is implausibly high relative to historical {historical_roic}; verify reinvestment base and growth mechanism"
            reinvestment_check = {
                "name": "reinvestment_growth_consistency",
                "status": consistency_status,
                "average_growth": avg_growth,
                "average_capex_pct_revenue": avg_capex_intensity,
                "average_da_pct_revenue": avg_da_intensity,
                "historical_capex_pct_revenue": anchors.get("capex_pct_revenue_median"),
                "historical_da_pct_revenue": anchors.get("da_pct_revenue_median"),
                "note": consistency_note,
            }
            forecast_checks.append(reinvestment_check)
            if consistency_status == "reinvestment_below_depreciation_while_growing":
                _capex_row = fc_validation.get("capex_pct_revenue") or {}
                evidence_backed = bool(
                    _capex_row.get("mechanism")
                    and len(str(_capex_row.get("mechanism") or "")) >= 25
                    and _metric_specific_evidence_ids(_capex_row, evidence)
                )
                if not evidence_backed:
                    material_validation_failures.append("reinvestment_below_depreciation_while_growing")
            if consistency_status == "implied_incremental_roic_extreme":
                _growth_row = fc_validation.get("revenue_growth") or {}
                evidence_backed = bool(
                    _growth_row.get("mechanism")
                    and len(str(_growth_row.get("mechanism") or "")) >= 25
                    and _metric_specific_evidence_ids(_growth_row, evidence)
                )
                if not evidence_backed:
                    material_validation_failures.append("implied_incremental_roic_extreme")
        except (ValidationError, ValueError, KeyError, TypeError, ZeroDivisionError) as exc:
            # A rebuild failure means the accepted forecast could not be reconstructed and re-validated,
            # which is a material validation failure (not a recoverable diagnostic): publication must be
            # conditional/refused rather than an unqualified successful valuation.
            forecast_checks.append({"name": "forecast_rebuild", "status": "material_failure", "material": True, "error": f"{type(exc).__name__}: {exc}"})
            material_validation_failures.append(f"forecast_rebuild_failed:{type(exc).__name__}")
    # Dependency/macro/sector checks.
    dependency_coverage = dependencies.get("coverage", {})
    macro_flags = []
    structured = conditions.get("structured_inputs") or {}
    condition_ids = structured.get("condition_ids", {}) if isinstance(structured, dict) else {}
    if condition_ids:
        macro_flags.append({"name": "shared_conditions_used", "condition_count": len(condition_ids), "condition_ids": sorted(condition_ids)[:12]})
    for row in departures:
        if row["metric"] == "revenue_growth" and not capacity_evidence and not guidance_evidence:
            macro_flags.append({"name": "growth_departure_without_capacity_or_guidance_evidence", "metric": row["metric"], "reasons": row["material_reasons"]})
    return {
        "history_anchors": anchors,
        "peer_medians": peer_med,
        "guidance_evidence_count": len(guidance_evidence),
        "capacity_evidence_count": len(capacity_evidence),
        "pricing_evidence_count": len(pricing_evidence),
        "competitive_evidence_count": len(competitive_evidence),
        "material_departures": departures,
        "revisions": revisions,
        "accepted_assumptions": accepted,
        "forecast_checks": forecast_checks,
        "material_validation_failures": material_validation_failures,
        "publication_status": "conditional_valuation" if material_validation_failures else "validated",
        "dependency_coverage": dependency_coverage,
        "macro_sector_checks": macro_flags,
        "warnings": [f"{item['metric']}:{','.join(item['material_reasons'])}" for item in departures],
    }


_WORD_NUMBERS = _ECONOMIC_VALIDATION_RULES["word_numbers"]
_NUMBER_RE = re.compile(
    # Lookahead (not \b) after the unit: a trailing % before whitespace has no word boundary.
    r"(?:\$\s*)?(-?\d{1,3}(?:,\d{3})+(?:\.\d+)?|-?\d+(?:\.\d+)?)\s*(%|percent|bn|billion|mm|million|millions|m)?(?![A-Za-z0-9])",
    re.IGNORECASE,
)
_WORD_NUMBER_RE = re.compile(r"\b(zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty)\b", re.IGNORECASE)
_CONFLICT_RE = re.compile(
    r"\b(conflicts?|conflicting|versus|vs\.?|exceeds?|exceeding|does not equal|do not equal|not equal|divided by|"
    r"well above|materially above|above|below|higher than|lower than|falls? from|declin\w+ from|rises? from|rises? to|"
    r"rising\b[^.]{0,40}\bfrom|rising to|recovers? to|expands? to|expansion to|"
    r"implying|implies|inconsist\w+|unreconciled|contradict\w+)\b",
    re.IGNORECASE,
)
_CONSEQUENCE_RE = re.compile(
    r"\b(overstat\w+|understat\w+|distort\w*|unreliable|inconsist\w+|cannot be assessed|weakens?|misstat\w+|"
    r"exceeds?|falls?|declin\w+|ris\w+ to|higher|lower|overstate|reduc\w+|loss|losing|loses|erod\w+|impair\w+|"
    r"shrink\w*|contract\w*|drop\w*|threaten\w*|jeopard\w*|expos\w+)\b",
    re.IGNORECASE,
)
_IMPACT_NOUN_RE = re.compile(
    r"\b(cash conversion|cash flow|free cash flow|fcf|tax|margin|revenue|growth|capex|depreciation|amortization|"
    r"amortisation|working capital|roic|dilution|share count|liabilit\w+|demand|capacity|content cash|content spending|"
    r"operating leverage|monetization|market share|supply|pricing|volume|subscriber\w*|customer\w*|concentration|churn|"
    r"retention|supplier\w*|backlog|contract\w*|lease\w*|debt|liquidity|covenant\w*|regulatory|litigation|pension)\b",
    re.IGNORECASE,
)
_OMISSION_RE = re.compile(
    r"\b(do not specify|does not specify|not specified|unspecified|omits?|omitted|placeholder|incomplete|"
    r"do not establish|does not establish|not quantify|not quantified|without quantifying)\b",
    re.IGNORECASE,
)
_SELF_UNDERMINE_RE = re.compile(
    r"(without a quantified|asserted generically|generic scepticism|generic skepticism|"
    r"not evidence that|does not change the quantified|do not establish a quantitative|"
    r"linkage[^.]{0,60}(unspecified|unquantified)|without a specific quantified|does not quantify a contradiction|"
    r"challenge does not quantify|objection does not quantify)",
    re.IGNORECASE,
)
_MISSING_ONLY_RE = re.compile(
    r"\b(no third-party|no economist|history is missing|is missing|missing evidence|not included|omitted from|"
    r"does not include|no specific|evidence is incomplete|evidence gap|some footnote)\b",
    re.IGNORECASE,
)
_EDITORIAL_METRICS = frozenset({"disclosure_style", "management_tone", "presentation_style", "disclosure", "tone"})
_GENERIC_METRIC_PREFIXES = ("general_", "generic_")
_SPECIFIC_METRIC_TOKENS_DATA = data_json("analysis/economic_validation_tokens.json")
_SPECIFIC_METRIC_TOKENS = tuple(_SPECIFIC_METRIC_TOKENS_DATA["specific_metric_tokens"])
_VAGUE_METRIC_TOKENS = frozenset(_ECONOMIC_VALIDATION_RULES["vague_metric_tokens"])
_BASELINE_METRIC_ALIASES = frozenset({"base", "starting", "baseline", "history", "historical", "forecast", "revenue", "actuals", "actual"})


def _numeric_tokens(text: str) -> list[dict]:
    """Parse numeric tokens with %/$bn/$m normalization variants (robust, deterministic)."""
    tokens: list[dict] = []
    for match in _NUMBER_RE.finditer(text or ""):
        raw_text, unit = match.group(1), (match.group(2) or "").lower()
        try:
            value = float(raw_text.replace(",", ""))
        except ValueError:
            continue
        # Bare calendar years (2025, 2026) are not quantified economic magnitudes.
        if not unit and 1900 <= value <= 2100 and value == int(value):
            continue
        # Period labels glued to a letter (FY27, Q3) are not economic magnitudes either; the
        # numeric fragment must not enter token counts, context matching or materiality math.
        if not unit and match.start() > 0 and (text or "")[match.start() - 1].isalpha():
            continue
        variants = {value}
        is_pct = unit in {"%", "percent"}
        if is_pct:
            variants.add(value / 100.0)
        if unit in {"bn", "billion"}:
            variants.add(value * 1000.0)
        if 0 < value <= 100:
            variants.add(value / 100.0)
        large = bool((is_pct and value >= 30.0) or (unit in {"bn", "billion"} and abs(value) >= 10.0) or (unit in {"m", "mm", "million", "millions"} and abs(value) >= 10000.0))
        tokens.append({"value": value, "unit": unit, "variants": variants, "large": large})
    word_spans = [(m.start(), m.end()) for m in _NUMBER_RE.finditer(text or "")]
    for match in _WORD_NUMBER_RE.finditer(text or ""):
        if any(start <= match.start() < end for start, end in word_spans):
            continue
        value = _WORD_NUMBERS[match.group(1).lower()]
        tokens.append({"value": value, "unit": "word", "variants": {value}, "large": False})
    return tokens


def _flatten_numbers(value, out: list[float]) -> None:
    if isinstance(value, bool):
        return
    if isinstance(value, (int, float)):
        if math.isfinite(float(value)):
            out.append(float(value))
        return
    if isinstance(value, dict):
        # Include scalar values: dict-style contexts (assumptions/actuals mappings) carry their
        # numbers directly as values, and omitting them silently disabled context corroboration.
        for item in value.values():
            _flatten_numbers(item, out)
        return
    if isinstance(value, (list, tuple)):
        for item in value:
            _flatten_numbers(item, out)


def _context_numbers(assumptions=None, actuals=None, forecast=None) -> list[float]:
    numbers: list[float] = []
    _flatten_numbers(assumptions, numbers)
    _flatten_numbers(actuals, numbers)
    if isinstance(forecast, dict):
        subset = {k: v for k, v in forecast.items() if k not in {"missing_evidence", "warnings", "forecast_warnings", "evidence"}}
        _flatten_numbers(subset, numbers)
    return numbers


def _values_close(left: float, right: float) -> bool:
    if left == 0.0 or right == 0.0:
        return left == right
    return abs(left - right) <= max(1e-6, 0.02 * max(abs(left), abs(right)))


def _token_context_matches(tokens: list[dict], context_numbers: list[float]) -> int:
    if not context_numbers:
        return 0
    matches = 0
    for token in tokens:
        if any(_values_close(variant, ctx) for variant in token["variants"] for ctx in context_numbers):
            matches += 1
    return matches


def _evidence_registry(evidence_by_id) -> dict | None:
    if evidence_by_id is None:
        return None
    if isinstance(evidence_by_id, dict):
        # Could be {evidence_id: record} or a single record mapping.
        if evidence_by_id.get("evidence_id"):
            return {str(evidence_by_id["evidence_id"]): evidence_by_id}
        return {str(k): v for k, v in evidence_by_id.items()}
    if isinstance(evidence_by_id, (list, tuple, set, frozenset)):
        registry: dict[str, object] = {}
        for item in evidence_by_id:
            if isinstance(item, dict) and item.get("evidence_id"):
                registry[str(item["evidence_id"])] = item
            elif isinstance(item, str):
                registry[item] = {}
        return registry
    return {}


def _forecast_warning_unknown_ids(forecast) -> set[str]:
    unknown: set[str] = set()
    sources: list = []
    if isinstance(forecast, dict):
        for key in ("forecast_warnings", "warnings"):
            value = forecast.get(key)
            if isinstance(value, list):
                sources.extend(value)
            elif isinstance(value, str):
                sources.append(value)
    elif isinstance(forecast, list):
        sources.extend(forecast)
    for entry in sources:
        for match in re.finditer(r"unknown_evidence_id[:\s]*([A-Za-z0-9_\-.]+)", str(entry)):
            unknown.add(match.group(1))
    return unknown


def _corrections_from(revalidation) -> list[dict]:
    if revalidation is None:
        return []
    if isinstance(revalidation, list):
        return [row for row in revalidation if isinstance(row, dict)]
    if isinstance(revalidation, dict):
        corrections = revalidation.get("corrections")
        if isinstance(corrections, list):
            return [row for row in corrections if isinstance(row, dict)]
        return [revalidation] if revalidation.get("metric") else []
    return []


def _metric_family(metric: str) -> set[str]:
    return {piece for piece in re.split(r"[^a-z0-9]+", str(metric or "").lower()) if piece}


def _challenge_texts(challenge: dict) -> tuple[str, str, str]:
    challenge_text = str(challenge.get("challenge") or "")
    mechanism = str(challenge.get("mechanism_flaw") or challenge.get("economic_mechanism") or challenge.get("mechanism") or "")
    suggested = str(challenge.get("suggested_review") or "")
    return challenge_text, mechanism, suggested


def _token_set(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", (text or "").lower()))


def _related_metric_tokens(family: set[str]) -> set[str]:
    related = set(family)
    if related & _BASELINE_METRIC_ALIASES:
        related |= _BASELINE_METRIC_ALIASES
    if "tax" in related:
        related |= {"pretax", "income", "taxes"}
    if "growth" in related:
        related |= {"revenue"}
    if "margin" in related:
        related |= {"ebit", "operating"}
    if related & {"capex", "dep_amort", "depreciation", "amortization"}:
        related |= {"revenue"}
    return related


def _keyed_numbers(metric_family: set[str], assumptions=None, actuals=None, forecast=None) -> list[float]:
    """Numbers in active assumptions/actuals/forecast stored under keys related to ``metric_family``.

    Dict-style contexts key numbers by metric-like names; list-style assumption rows carry a
    ``metric`` field with ``values``. Returns [] when no related keyed numbers exist, letting
    callers fall back to global context numbers.
    """
    related = _related_metric_tokens(set(metric_family or set()))
    out: list[float] = []

    def _walk(obj) -> None:
        if isinstance(obj, dict):
            metric_val = obj.get("metric")
            if isinstance(metric_val, str) and (_metric_family(metric_val) & related):
                for key, val in obj.items():
                    if key != "metric":
                        _flatten_numbers(val, out)
                return
            for key, val in obj.items():
                if _metric_family(str(key)) & related:
                    _flatten_numbers(val, out)
                else:
                    _walk(val)
        elif isinstance(obj, (list, tuple)):
            for item in obj:
                _walk(item)

    _walk(assumptions)
    _walk(actuals)
    _walk(forecast)
    return [value for value in out if math.isfinite(value)]


def _evidence_corroboration(valid_ids: list[str], registry, tokens: list[dict], informative_metric_tokens: set[str]) -> tuple[bool, bool, bool]:
    """Check valid evidence records for numeric or metric-keyword corroboration of the challenge.

    Returns (numeric_overlap, metric_overlap, haystack_nonempty). Records carrying only an id
    (empty haystack) corroborate nothing by themselves; callers may treat bare valid ids as weak
    evidence only in combination with other pillars.
    """
    if not valid_ids or registry is None:
        return False, False, False
    haystacks: list[str] = []
    for vid in valid_ids:
        record = registry.get(vid)
        if isinstance(record, dict):
            hay = " ".join(str(record.get(key) or "") for key in ("text", "title", "summary", "excerpt", "body", "description", "content")).strip()
        elif isinstance(record, str):
            hay = record.strip()
        else:
            hay = ""
        haystacks.append(hay)
    nonempty = any(hay.strip() for hay in haystacks)
    if not nonempty:
        return False, False, False
    numeric_overlap = False
    metric_overlap = False
    for hay in haystacks:
        hay_tokens = _numeric_tokens(hay)
        if hay_tokens and tokens:  # noqa: SIM102
            if any(_values_close(hay_variant, tok_variant) for tok in tokens for tok_variant in tok["variants"] for hay_tok in hay_tokens for hay_variant in hay_tok["variants"]):
                numeric_overlap = True
        if informative_metric_tokens and (informative_metric_tokens & _token_set(hay)):
            metric_overlap = True
    return numeric_overlap, metric_overlap, nonempty


def _close_to_any(value: float, numbers: list[float]) -> bool:
    return any(_values_close(value, number) for number in numbers)


_CONCERN_ALIAS_GROUPS = tuple(frozenset(group) for group in _ECONOMIC_VALIDATION_RULES["concern_alias_groups"])


def _expanded_concern_tokens(family: set[str]) -> set[str]:
    expanded = set(family or set())
    for group in _CONCERN_ALIAS_GROUPS:
        if expanded & group:
            expanded |= group
    return expanded


def _valid_evidence_haystacks(valid_ids: list[str], registry) -> list[str]:
    if not valid_ids or registry is None:
        return []
    haystacks: list[str] = []
    for vid in valid_ids:
        record = registry.get(vid)
        if isinstance(record, dict):
            hay = " ".join(str(record.get(key) or "") for key in ("text", "title", "summary", "excerpt", "body", "description", "content")).strip()
        elif isinstance(record, str):
            hay = record.strip()
        else:
            hay = ""
        if hay:
            haystacks.append(hay)
    return haystacks


def _evidence_backed_token_indexes(tokens: list[dict], valid_ids: list[str], registry) -> set[int]:
    haystacks = _valid_evidence_haystacks(valid_ids, registry)
    if not haystacks or not tokens:
        return set()
    hay_variants: list[float] = []
    for hay in haystacks:
        for hay_tok in _numeric_tokens(hay):
            hay_variants.extend(hay_tok["variants"])
    if not hay_variants:
        return set()
    return {idx for idx, tok in enumerate(tokens) if any(_values_close(variant, hay_variant) for variant in tok["variants"] for hay_variant in hay_variants)}


def _keyed_number_pairs(metric_family: set[str], assumptions=None, actuals=None, forecast=None) -> list[tuple[str, set[str], float, str]]:
    """(key_text, key_tokens, value, source) for numeric context entries related to the metric family.

    ``source`` is ``model`` for assumptions/forecast inputs and ``actual`` for actuals, which lets
    the validator verify a challenge premise against the value the active model actually uses.
    With an empty family every keyed number is collected (callers then filter by source/scale).
    """
    related = _related_metric_tokens(set(metric_family or set()))
    out: list[tuple[str, set[str], float, str]] = []

    def _collect(key_text: str, obj, source: str) -> None:
        nums: list[float] = []
        _flatten_numbers(obj, nums)
        for num in nums:
            if math.isfinite(num):
                out.append((key_text, _metric_family(key_text), float(num), source))

    def _walk(obj, source: str) -> None:
        if isinstance(obj, dict):
            metric_val = obj.get("metric")
            if isinstance(metric_val, str) and (not related or (_metric_family(metric_val) & related)):
                for key, val in obj.items():
                    if key != "metric":
                        _collect(metric_val, val, source)
                return
            for key, val in obj.items():
                key_text = str(key)
                if not related or (_metric_family(key_text) & related):
                    _collect(key_text, val, source)
                else:
                    _walk(val, source)
        elif isinstance(obj, (list, tuple)):
            for item in obj:
                _walk(item, source)

    _walk(assumptions, "model")
    _walk(actuals, "actual")
    _walk(forecast, "model")
    return out


def _token_matched_values(token: dict, numbers: list[float]) -> list[float]:
    return [number for number in numbers if any(_values_close(variant, number) for variant in token["variants"])]


def _token_amount(token: dict) -> float:
    """Canonical amount for a numeric token ($bn normalized to $m; other units at face value)."""
    value = float(token.get("value") or 0.0)
    if str(token.get("unit") or "").lower() in {"bn", "billion"}:
        return value * 1000.0
    return value


def _comparability_guard(
    *,
    tokens: list[dict],
    pairs: list[tuple[str, set[str], float, str]],
    challenge_text: str,
    combined: str,
    metric_family_set: set[str],
    evidence_text: str = "",
) -> str | None:
    """Detect reconciled/non-comparable comparisons that must not validate as material highs.

    Generic checks only: (a) sub-period parts summing to a full-period total in the active
    context, (b) segment/component parts summing to a group/consolidated total, (c) a total-balance
    ratio compared with an incremental-ratio assumption, and (d) a peer/channel median contradicted
    by the issuer's own historical anchor supporting the active assumption.
    """
    if not tokens or not pairs:
        return None
    money_pairs = [(key, ktoks, val, src) for key, ktoks, val, src in pairs if abs(val) >= 1.0]

    def _token_matches_value(value: float) -> bool:
        return any(any(_values_close(variant, value) for variant in tok["variants"]) for tok in tokens)

    def _sum_parts(parts: list[tuple[str, set[str], float, str]], totals: list[tuple[str, set[str], float, str]]) -> bool:
        for _total_key, _tt, total_val, _ts in totals:
            for i in range(len(parts)):
                for j in range(i + 1, len(parts)):
                    if parts[i][0] == parts[j][0]:
                        continue
                    if _values_close(parts[i][2] + parts[j][2], total_val) and (_token_matches_value(parts[i][2]) or _token_matches_value(parts[j][2])) and _token_matches_value(total_val):
                        return True
        return False

    _subperiod_re = re.compile(r"^(q[1-4]|quarter|quarterly|month|monthly|stub|h1|h2)$")

    def _has_subperiod(ktoks: set[str]) -> bool:
        return any(_subperiod_re.match(tok) for tok in ktoks)

    period_parts = [p for p in money_pairs if _has_subperiod(p[1])]
    period_totals = [p for p in money_pairs if not _has_subperiod(p[1])]
    if period_parts and _sum_parts(period_parts, period_totals):
        return "period_sum_reconciliation"

    _group_tokens = {"group", "consolidated", "total"}
    group_totals = [p for p in money_pairs if p[1] & _group_tokens]
    agg_parts = [p for p in money_pairs if not (p[1] & _group_tokens)]
    if group_totals and agg_parts and _sum_parts(agg_parts, group_totals):
        return "aggregation_sum_reconciliation"

    if "incremental" in (metric_family_set or set()):
        match = re.search(r"\d+(?:\.\d+)?\s*%\s+of\s+(sales|revenue)", challenge_text or "", re.IGNORECASE)
        if match and "incremental" not in (challenge_text[max(0, match.start() - 40) : match.start()] or "").lower():
            return "denominator_scope_mismatch"

    combined_lower = (combined or "").lower()
    # Definition-scope mismatch: the same label (e.g. share count) measured on different bases
    # (weighted-average vs period-end/point-in-time) presented as a contradiction.
    if (
        ("weighted-average" in combined_lower or "weighted average" in combined_lower)
        and ("period-end" in combined_lower or "point-in-time" in combined_lower or "point in time" in combined_lower)
        and re.search(r"\b(not interchangeable|different definitions?|not the same measure)\b", combined_lower)
    ):
        return "definition_scope_mismatch"
    if re.search(r"\b(peer|median|wholesaler|reseller|downstream|competitor\w*)\b", combined_lower):
        # An acknowledged comparability caveat (different business models/economics, not comparable)
        # in the challenge or cited evidence means the peer median does not contradict the issuer's
        # own margin assumption on a like-for-like basis.
        caveat_haystack = combined_lower + " " + (evidence_text or "").lower()
        if re.search(r"\b(different business model\w*|different models?|different business economics|not comparable|noncomparable|business-model caveat\w*)\b", caveat_haystack):
            return "peer_caveat_noncomparable"
        _peer_key_tokens = {"peer", "peers", "median", "wholesaler", "wholesalers", "reseller", "resellers", "downstream", "competitor", "competitors"}
        model_vals = [val for _k, _t, val, src in pairs if src == "model"]
        for _key, ktoks, val, src in pairs:
            if src != "actual" or (ktoks & _peer_key_tokens):
                continue
            for model_val in model_vals:
                if model_val and abs(val - model_val) / abs(model_val) <= 0.10 and _token_matches_value(model_val):
                    return "peer_anchor_supports_assumption"
    return None


def _period_bridge_resolution(
    tokens: list[dict],
    pairs: list[tuple[str, set[str], float, str]],
    metric_family_set: set[str],
) -> dict | None:
    """Resolve a baseline challenge when an evidenced period bridge feeds the active model.

    Requires a complete annual + current-YTD - prior-YTD = TTM quadruple in the context pairs
    (``bridge_*`` keys), both annual and TTM amounts present in the challenge, arithmetic that
    reconciles, and the TTM value present among model-side inputs (active assumptions or forecast
    rows) — i.e. proof the corrected/TTM basis actually feeds the active forecast.
    """
    if not tokens or not pairs:
        return None
    by_metric: dict[str, dict[str, float]] = {}
    for key_text, _ktoks, val, _src in pairs:
        low = str(key_text).lower()
        for prefix, kind in (
            ("bridge_annual_", "annual"),
            ("bridge_ytd_current_", "ytd_current"),
            ("bridge_ytd_prior_", "ytd_prior"),
            ("bridge_ttm_", "ttm"),
        ):
            if low.startswith(prefix):
                metric_key = low[len(prefix) :].removesuffix("_m")
                by_metric.setdefault(metric_key, {})[kind] = float(val)
                break
    if not by_metric:
        return None
    related = _related_metric_tokens(set(metric_family_set or set()))
    model_vals = [val for _k, _t, val, src in pairs if src == "model"]

    def _token_matches(value: float) -> bool:
        return any(any(_values_close(variant, value) for variant in tok["variants"]) for tok in tokens)

    for metric_key, vals in sorted(by_metric.items()):
        if set(vals) != {"annual", "ytd_current", "ytd_prior", "ttm"}:
            continue
        annual, ytd_current, ytd_prior, ttm = vals["annual"], vals["ytd_current"], vals["ytd_prior"], vals["ttm"]
        if abs((annual + ytd_current - ytd_prior) - ttm) > max(1.0, 0.001 * abs(ttm)):
            continue
        if _values_close(annual, ttm):
            continue
        metric_tokens = _metric_family(metric_key)
        if not (metric_tokens & related) and not (metric_tokens & _BASELINE_METRIC_ALIASES and related & _BASELINE_METRIC_ALIASES):
            continue
        if not (_token_matches(annual) and _token_matches(ttm)):
            continue
        if not any(_values_close(ttm, model_val) for model_val in model_vals):
            continue
        return {
            "metric": metric_key,
            "annual_value": annual,
            "ttm_value": ttm,
            "ytd_current_value": ytd_current,
            "ytd_prior_value": ytd_prior,
            "status": "reconciled",
            "basis": (f"period bridge reconciles {metric_key}: annual {annual:g} + current YTD {ytd_current:g} - prior YTD {ytd_prior:g} = TTM {ttm:g}, and the active model uses the TTM value"),
        }
    return None


def _material_active_conflict(
    tokens: list[dict],
    pairs: list[tuple[str, set[str], float, str]],
    evidence_backed: set[int],
    combined: str,
) -> bool:
    """True when evidence-backed quantified premise materially conflicts with the active model input.

    Compares challenge quantities against model-side assumptions (and actuals) in the supplied
    context: a conflicting quantity differing by at least 10% from the matched model quantity, an
    evidence-backed payable/amount with no corresponding model line (model zero/absent) material
    against the related base, or an assumption amount for an expired/withdrawn instrument.
    """
    if not tokens or not pairs:
        return False
    model_vals = [val for _k, _t, val, src in pairs if src == "model"]
    actual_vals = [val for _k, _t, val, src in pairs if src == "actual"]
    if not model_vals:
        model_vals = [val for _k, _t, val, _s in pairs]
    if not actual_vals:
        actual_vals = [val for _k, _t, val, _s in pairs]
    all_vals = model_vals + actual_vals

    def _closest_variant(token: dict, targets: list[float]) -> float | None:
        best = None
        for variant in token["variants"]:
            for target in targets:
                if _values_close(variant, target) and (best is None or abs(variant - target) < abs(best - target)):
                    best = variant
        return best

    # Direct conflict: a model-matched quantity vs an evidence/actual-backed differing quantity.
    for idx, tok in enumerate(tokens):
        matched_model = _token_matched_values(tok, model_vals)
        if not matched_model:
            continue
        for jdx, other in enumerate(tokens):
            if jdx == idx:
                continue
            other_actual_match = _token_matched_values(other, actual_vals)
            if jdx not in evidence_backed and not other_actual_match:
                continue
            other_model_match = _token_matched_values(other, model_vals)
            candidate = _closest_variant(other, other_actual_match) if other_actual_match else _token_amount(other)
            for model_val in matched_model:
                if model_val == 0 or candidate is None:
                    continue
                if any(_values_close(candidate, mv) for mv in other_model_match):
                    continue
                if abs(candidate - model_val) / abs(model_val) >= 0.10:
                    return True
    # Omission conflict: evidence-backed amount with no model-matched line, material vs related base.
    nonzero_bases = [abs(v) for v in all_vals if v != 0]
    base_max = max(nonzero_bases) if nonzero_bases else 0.0
    for idx in evidence_backed:
        tok = tokens[idx]
        if _token_matched_values(tok, model_vals):
            continue
        matched_actual = _token_matched_values(tok, actual_vals)
        amount = _closest_variant(tok, matched_actual) if matched_actual else _token_amount(tok)
        if amount is None or amount == 0 or base_max == 0:
            continue
        if abs(amount) / base_max >= 0.10:
            return True
    # Timing-shift conflict: a binding deferral/shift moves a model-scheduled amount across
    # periods; the amount matches the model line but not its forecast-period timing, and is
    # material against the related base.
    if re.search(r"\b(push\w*|defer\w*|shift\w*|delay\w*|moves?|carried over|carries over)\b", combined or "", re.IGNORECASE):
        for idx in evidence_backed:
            matched_model = [v for v in _token_matched_values(tokens[idx], model_vals) if v != 0]
            if matched_model and base_max and max(abs(v) for v in matched_model) / base_max >= 0.10:
                return True
    # Expired/terminated/withdrawn source still carried as a forecast amount: the active model
    # retains cash flows from a customer, contract, hedge or facility that evidence shows no
    # longer exists (or has terminated), at a material share of the related base.
    if re.search(
        r"\b(expired|terminated|termination|withdrawn|nonexistent|no replacement|no longer|all expired|exiting|exited|discontinued)\b",
        combined or "",
        re.IGNORECASE,
    ):
        for idx, tok in enumerate(tokens):
            matched_model = [v for v in _token_matched_values(tok, model_vals) if v != 0]
            if matched_model and (idx in evidence_backed or _token_matched_values(tok, actual_vals)) and base_max and max(abs(v) for v in matched_model) / base_max >= 0.10:
                return True
    return False


def _resolved_correction(
    challenge: dict,
    combined: str,
    corrections: list[dict],
    *,
    assumptions=None,
    actuals=None,
    forecast=None,
    context_numbers: list[float] | None = None,
) -> dict | None:
    """Match a challenge to a reconciled correction only with proof the active forecast uses the new value.

    A correction record merely existing never clears a challenge: the challenge premise must match
    the corrected old value, the reconciled new value must appear in the active assumptions/actuals
    (metric-related keyed numbers when available, else global active context), and the active
    metric-related inputs must not still carry the old value. Mentioning the new value in the
    challenge text alone is not proof that the forecast uses it.
    """
    if not corrections:
        return None
    metric = str(challenge.get("assumption_metric") or challenge.get("metric") or "")
    family = _metric_family(metric)
    tokens = _numeric_tokens(combined)
    active_numbers = list(context_numbers or [])
    if not active_numbers:
        active_numbers = _context_numbers(assumptions, actuals, forecast)
    for correction in corrections:
        if str(correction.get("status") or "").lower() != "reconciled":
            continue
        old_value, new_value = correction.get("old_value"), correction.get("new_value")
        if isinstance(old_value, bool) or isinstance(new_value, bool):
            continue
        if not isinstance(old_value, (int, float)) or not isinstance(new_value, (int, float)):
            continue
        old_value_f, new_value_f = float(old_value), float(new_value)
        old_in_text = any(any(_values_close(variant, old_value_f) for variant in tok["variants"]) for tok in tokens)
        if not old_in_text:
            continue
        correction_family = _metric_family(str(correction.get("metric") or ""))
        metric_overlap = bool(family & correction_family)
        baseline_related = bool(family & _BASELINE_METRIC_ALIASES) and bool(correction_family & _BASELINE_METRIC_ALIASES)
        # Numeric old/new match alone is not enough: require a metric-family or baseline-family link
        # to avoid resolving an unrelated challenge that merely mentions the same number.
        if not (metric_overlap or baseline_related):
            continue
        # Proof of application: the new value must be present among active metric-related inputs
        # (falling back to global active context numbers when no metric-keyed numbers exist), and
        # those active inputs must not still use the old value.
        related_family = correction_family or family
        specific_numbers = _keyed_numbers(related_family, assumptions, actuals, forecast)
        proof_numbers = specific_numbers or active_numbers
        new_in_active = _close_to_any(new_value_f, proof_numbers)
        old_in_active = _close_to_any(old_value_f, proof_numbers)
        if not new_in_active or old_in_active:
            continue
        return {
            "metric": correction.get("metric"),
            "old_value": old_value_f,
            "new_value": new_value_f,
            "status": "reconciled",
            "evidence_ids": list(correction.get("evidence_ids") or []),
            "basis": (f"challenge refers to corrected old value {old_value_f:g} for {correction.get('metric')}; reconciled new value {new_value_f:g} is used in the active assumptions/actuals"),
        }
    return None


def validate_adversarial_review(  # pylint: disable=too-many-branches,too-many-statements,too-many-locals
    adversarial,
    *,
    evidence_by_id=None,
    assumptions=None,
    actuals=None,
    revalidation=None,
    forecast=None,
) -> dict:
    """Deterministically validate AI adversarial challenges against supplied evidence/context.

    A raw ``high`` severity is never trusted on its own: a blocking high requires a concrete
    economically material basis (quantified mechanism/contradiction tied to a specific metric, or a
    specific evidence-linked critique with economic transmission). Generic scepticism and
    missing-evidence-only objections are downgraded and preserved as missing evidence; later
    near-duplicates of a retained challenge and challenges already resolved by a reconciled
    correction are non-blocking. No issuer/ticker keying is used.
    """
    adversarial = adversarial if isinstance(adversarial, dict) else {}
    raw_challenges = adversarial.get("material_challenges")
    raw_challenges = list(raw_challenges) if isinstance(raw_challenges, list) else []
    raw_verdict = adversarial.get("verdict")
    registry = _evidence_registry(evidence_by_id)
    context_numbers = _context_numbers(assumptions, actuals, forecast)
    corrections = _corrections_from(revalidation)
    unknown_from_forecast = _forecast_warning_unknown_ids(forecast)
    rows: list[dict] = []
    missing_evidence: list[str] = [str(item) for item in (adversarial.get("missing_evidence") or []) if str(item).strip()]
    if isinstance(forecast, dict) and isinstance(forecast.get("missing_evidence"), list):
        for item in forecast["missing_evidence"]:
            if str(item).strip() and str(item) not in missing_evidence:
                missing_evidence.append(str(item))
    warnings: list[str] = []

    for index, raw in enumerate(raw_challenges):
        challenge = raw if isinstance(raw, dict) else {"challenge": str(raw)}
        challenge_text, mechanism, suggested = _challenge_texts(challenge)
        combined = " ".join(part for part in (challenge_text, mechanism) if part.strip())
        core_text = combined
        metric = str(challenge.get("assumption_metric") or challenge.get("metric") or "").strip()
        metric_lower = metric.lower()
        raw_severity_raw = challenge.get("severity")
        raw_severity = str(raw_severity_raw).strip().lower() if raw_severity_raw is not None else None
        raw_severity_norm = None if raw_severity not in {"high", "medium", "low"} else raw_severity
        cited = [str(item) for item in (challenge.get("evidence_ids") or []) if str(item).strip()] if isinstance(challenge.get("evidence_ids"), list) else []
        if registry is None:
            valid_ids: list[str] = []
            invalid_ids: list[str] = []
            if cited:
                warnings.append(f"challenge_{index}:evidence_registry_unavailable")
        else:
            valid_ids = [item for item in cited if item in registry and item not in unknown_from_forecast]
            invalid_ids = [item for item in cited if item not in registry or item in unknown_from_forecast]
        extra_unknown = sorted(unknown_from_forecast & set(cited) - set(invalid_ids))
        invalid_ids = list(dict.fromkeys([*invalid_ids, *extra_unknown]))

        tokens = _numeric_tokens(core_text)
        n_numbers = len(tokens)
        context_matches = _token_context_matches(tokens, context_numbers)
        large_magnitude = any(tok["large"] for tok in tokens)
        conflict_lang = bool(_CONFLICT_RE.search(core_text))
        concrete_transmission = bool(_IMPACT_NOUN_RE.search(mechanism or core_text) and _CONSEQUENCE_RE.search(mechanism or core_text))
        impact_noun_count = len(set(_IMPACT_NOUN_RE.findall(core_text.lower())))
        self_undermining = bool(_SELF_UNDERMINE_RE.search(mechanism))
        structured_basis = str(challenge.get("basis_type") or "").strip().lower()
        quantified_impact_raw = challenge.get("quantified_impact")
        structured_quantified = bool(quantified_impact_raw) and (n_numbers > 0 or bool(_numeric_tokens(str(quantified_impact_raw))))
        if structured_quantified and n_numbers == 0:
            tokens = _numeric_tokens(str(quantified_impact_raw))
            n_numbers = len(tokens)
            context_matches = _token_context_matches(tokens, context_numbers)
            large_magnitude = any(tok["large"] for tok in tokens)

        generic_metric = not metric_lower or metric_lower.startswith(_GENERIC_METRIC_PREFIXES) or "scepticism" in metric_lower or "skepticism" in metric_lower or metric_lower in {"general", "generic"}
        editorial_metric = metric_lower in _EDITORIAL_METRICS
        editorial_text = bool(re.search(r"\b(readability|abbreviated labels|management commentary|tone differences|presentation completeness)\b", core_text, re.IGNORECASE))
        metric_family_set = _metric_family(metric_lower)
        informative_metric_tokens = {tok for tok in metric_family_set if tok not in _VAGUE_METRIC_TOKENS}
        metric_text_tokens = _token_set(combined)
        metric_text_overlap = bool(informative_metric_tokens & metric_text_tokens)
        # A metric is specific when it names a substantive forecast/economic concept (expanded
        # domain vocabulary, e.g. customer_concentration) or when the challenge text actually
        # discusses the named metric. Vague/generic/editorial metrics never qualify.
        specific_metric = bool(
            metric_lower
            and not generic_metric
            and not editorial_metric
            and (any(piece in metric_lower for piece in _SPECIFIC_METRIC_TOKENS) or metric_text_overlap or len(informative_metric_tokens) >= 2)
        )
        baseline_metric = any(piece in metric_lower for piece in ("baseline", "starting_base", "forecast_starting", "historical_anchor"))
        # A material omission is an absent/placeholder forecast input line (a zero-valued model
        # input in the supplied context), not merely missing corroborating evidence for an
        # assumption that is present — the latter is a sensitivity for manual review.
        omission_material = bool(
            specific_metric
            and not generic_metric
            and not self_undermining
            and len(valid_ids) >= 1
            and concrete_transmission
            and bool(_OMISSION_RE.search(core_text))
            and impact_noun_count >= 2
            and any(number == 0.0 for number in context_numbers)
        )
        missing_only_pattern = bool(
            (_MISSING_ONLY_RE.search(challenge_text) or structured_basis in {"missing_evidence", "evidence_gap"})
            and not omission_material
            and n_numbers == 0
            and not (specific_metric and concrete_transmission and not self_undermining)
        )

        # Substantive corroboration pillars (numeric tokens alone never suffice): numbers tied to
        # the challenged metric in the active context, numbers/keywords present in valid cited
        # evidence, explicit economic transmission, and large magnitude. A citation that is invalid
        # or points at unrelated evidence corroborates nothing.
        metric_ctx_numbers = _keyed_numbers(metric_family_set, assumptions, actuals, forecast)
        metric_context_matches = _token_context_matches(tokens, metric_ctx_numbers) if metric_ctx_numbers else context_matches
        context_corroborated = metric_context_matches >= 1
        evidence_num_overlap, evidence_metric_overlap, evidence_haystack_nonempty = _evidence_corroboration(valid_ids, registry, tokens, informative_metric_tokens)
        evidence_corroborated = bool(evidence_num_overlap or (evidence_metric_overlap and concrete_transmission))
        weak_valid_evidence = bool(valid_ids) and not evidence_haystack_nonempty
        invalid_only_citation = bool(cited) and registry is not None and not valid_ids
        quantified_contradiction = bool(n_numbers >= 2 and conflict_lang)
        sum(
            [
                bool(quantified_contradiction),
                bool(context_corroborated),
                bool(evidence_corroborated or weak_valid_evidence),
                bool(concrete_transmission),
                bool(large_magnitude),
            ]
        )
        # Core economic predicate: cited-evidence premise quantities materially conflicting with
        # the active model input (located via metric-related assumption/actual pairs), subject to
        # comparability reconciliations (period/aggregation sums, denominator scope, peer anchors).
        _pairs = _keyed_number_pairs(metric_family_set, assumptions, actuals, forecast)
        if not _pairs:
            _pairs = _keyed_number_pairs(set(), assumptions, actuals, forecast)
        _pair_sources = {pair[3] for pair in _pairs}
        if _pair_sources != {"model", "actual"}:
            # Supplement a missing source side (e.g. related actuals under differently-named keys)
            # from all keyed context numbers so omission conflicts can be assessed generically.
            _pairs = _pairs + [pair for pair in _keyed_number_pairs(set(), assumptions, actuals, forecast) if pair[3] not in _pair_sources]
        _evidence_backed_idx = _evidence_backed_token_indexes(tokens, valid_ids, registry)
        comparability_guard = _comparability_guard(
            tokens=tokens,
            pairs=_pairs,
            challenge_text=challenge_text,
            combined=combined,
            metric_family_set=metric_family_set,
            evidence_text=" ".join(_valid_evidence_haystacks(valid_ids, registry)),
        )
        material_conflict = bool(not comparability_guard and valid_ids and _evidence_backed_idx and _material_active_conflict(tokens, _pairs, _evidence_backed_idx, combined))
        # Matched-period bridge: an evidenced annual+YTD bridge whose TTM value feeds the active
        # model resolves a stale-baseline premise (only when bridge inputs are actually supplied).
        bridge_resolution = _period_bridge_resolution(tokens, _pairs, metric_family_set)
        # Sensitivity vs confirmed error: growth/margin/path objections whose stated basis is a
        # missing bridge/support (not a contradicted binding constraint) route to manual-review
        # sensitivity rather than blocking, even when their numbers match context.
        sensitivity_only = bool(
            re.search(
                r"\b(without|does not|did not|fails? to|missing)\b[^.]{0,80}\b(quantified|quantify|quantifying|bridge|establish|support|drivers?|evidence|plans?)\b"
                r"|\b(unquantified|not quantified|does not establish|may impair|may not capture|does not capture|asserted rather than|not demonstrated|are unavailable)\b",
                combined,
                re.IGNORECASE,
            )
            and not re.search(
                r"\b(binding|confirmed|executed|signed|formal|certified|blocked|mandatory|consent decree|take-or-pay|queue|expired|terminated|restatement|amended|guarantee|locked|final|tariff|payable|funded)\b",  # noqa: E501
                combined,
                re.IGNORECASE,
            )
        )

        reasons: list[str] = []
        if invalid_ids:
            reasons.append("unknown_or_invalid_evidence_ids:" + ",".join(invalid_ids))
        if registry is not None and not cited:
            reasons.append("no_evidence_ids_cited")
        if context_matches:
            reasons.append(f"context_corroborated_numeric_tokens:{context_matches}")
        if metric_ctx_numbers and metric_context_matches:
            reasons.append(f"metric_context_corroborated_numeric_tokens:{metric_context_matches}")
        if evidence_num_overlap:
            reasons.append("evidence_corroborated_numeric_overlap")
        elif evidence_corroborated:
            reasons.append("evidence_corroborated_metric_overlap")
        if material_conflict:
            reasons.append("material_active_model_conflict_corroborated")
        if comparability_guard:
            reasons.append(f"comparability_guard:{comparability_guard}")
        if bridge_resolution is not None:
            reasons.append("period_bridge_reconciliation_active_model_uses_ttm")
        if sensitivity_only:
            reasons.append("sensitivity_without_confirmed_constraint")

        resolved = _resolved_correction(challenge, combined, corrections, assumptions=assumptions, actuals=actuals, forecast=forecast, context_numbers=context_numbers)
        # A reconciled correction that is not proven applied to the active forecast must not clear
        # the challenge; record why so the retained challenge (blocking or manual-review) is auditable.
        if resolved is None and corrections:
            for _corr in corrections:
                if str(_corr.get("status") or "").lower() != "reconciled":
                    continue
                _old = _corr.get("old_value")
                if isinstance(_old, bool) or not isinstance(_old, (int, float)):
                    continue
                if any(any(_values_close(variant, float(_old)) for variant in tok["variants"]) for tok in tokens):
                    _corr_family = _metric_family(str(_corr.get("metric") or ""))
                    if (metric_family_set & _corr_family) or (metric_family_set & _BASELINE_METRIC_ALIASES and _corr_family & _BASELINE_METRIC_ALIASES):
                        reasons.append("correction_not_proven_applied_to_active_forecast")
                    break
        credible_unresolved = False
        if resolved is not None:
            status = "resolved"
            effective = "low"
            blocking = False
            basis_type = "resolved_baseline_correction"
            materiality_basis = resolved["basis"]
            resolved_basis = resolved
            reasons.append("resolved_by_reconciled_correction")
        elif bridge_resolution is not None:
            status = "resolved"
            effective = "low"
            blocking = False
            basis_type = "period_bridge_reconciliation"
            materiality_basis = bridge_resolution["basis"]
            resolved_basis = bridge_resolution
            reasons.append("resolved_by_period_bridge")
        elif editorial_metric or (editorial_text and raw_severity_norm in {"low", None} and not specific_metric):
            status = "validated_material" if raw_severity_norm in {"low", "medium"} or raw_severity_norm is None else "unsupported"
            effective = "low"
            blocking = False
            basis_type = "editorial_or_presentation"
            materiality_basis = "editorial/presentation or tone observation without a quantified forecast contradiction"
            resolved_basis = None
            reasons.append("editorial_or_tone_only")
        else:
            # Strong (blocking) high requires a substantiated like-for-like contradiction or
            # omission: an evidence-backed quantified premise materially conflicting with the
            # active model input (material_conflict), a specific omitted forecast component with
            # transmission (omission_material), or a large evidence-excerpt-backed magnitude with
            # explicit transmission. Historical-average comparisons, undated/ambiguous bases and
            # unsupported growth/margin sensitivities without such corroboration are credible
            # manual-review matters at most — numeric tokens or keyword contradictions alone never
            # block. Invalid/unrelated-only citations corroborate nothing.
            strong_high = bool(
                specific_metric
                and not self_undermining
                and not missing_only_pattern
                and not comparability_guard
                and not (sensitivity_only and not omission_material)
                and (
                    material_conflict
                    or omission_material
                    or (large_magnitude and n_numbers >= 1 and concrete_transmission and metric_text_overlap and evidence_num_overlap and not invalid_only_citation)
                )
            )
            supported = bool((specific_metric and (n_numbers >= 1 or concrete_transmission or omission_material)) or context_matches >= 1 or omission_material)
            # Credible-but-unproven raw highs: specific, metric-linked and backed by valid evidence,
            # metric-context numbers or evidence content, with a quantified/transmission mechanism,
            # yet lacking a strong pillar. These are never silently cleared: they stay validated
            # medium and route to manual review/sensitivity in eligibility.
            # Plausible-but-unproven downside language (may/might/could/observed/pending) without
            # binding/certain terms is a validated medium sensitivity, not a credible unresolved
            # challenge requiring manual-review routing.
            _hedged_language = bool(re.search(r"\b(may|might|could|possibly|observed|pending|unsettled)\b", combined, re.IGNORECASE))
            _binding_language = bool(re.search(r"\b(binding|confirmed|executed|signed|formal|requires|mandatory|blocked|expired|terminated|final|must)\b", combined, re.IGNORECASE))
            # Hedged language over a materially quantified path (large % path or money amount
            # material vs the related base) remains a credible manual-review sensitivity; only
            # small/bounded hedged items demote to plain validated medium.
            _pair_base_max = max((abs(val) for _k, _t, val, _s in _pairs if val != 0), default=0.0)
            _material_quantified_path = bool(
                any(str(tok.get("unit") or "").lower() in {"%", "percent"} and abs(float(tok.get("value") or 0.0)) >= 20.0 for tok in tokens)
                or (
                    _pair_base_max
                    and any(abs(_token_amount(tok)) >= 0.10 * _pair_base_max for tok in tokens if str(tok.get("unit") or "").lower() in {"m", "mm", "million", "millions", "bn", "billion"})
                )
            )
            credible_unresolved = bool(
                (raw_severity_norm == "high" or raw_severity_norm is None)
                and specific_metric
                and not self_undermining
                and not missing_only_pattern
                and not comparability_guard
                and not strong_high
                and not (_hedged_language and not _binding_language and not _material_quantified_path)
                and (
                    context_corroborated
                    or evidence_corroborated
                    or (valid_ids and metric_text_overlap and (concrete_transmission or n_numbers >= 1) and (weak_valid_evidence or evidence_corroborated))
                )
                and (n_numbers >= 1 or concrete_transmission or omission_material)
            )
            if raw_severity_norm == "high" or raw_severity_norm is None:
                if strong_high:
                    status, effective, blocking = "validated_material", "high", True
                    basis_type = (
                        "baseline_reconciliation_conflict"
                        if (baseline_metric or (conflict_lang and n_numbers >= 2 and re.search(r"\b(versus|vs\.?|conflict|divided by|does not equal)\b", core_text, re.IGNORECASE)))
                        else "quantified_material_contradiction"
                        if n_numbers >= 1
                        else "specific_omission_with_transmission"
                    )
                    materiality_basis = f"quantified: {n_numbers} numeric token(s), {context_matches} corroborated by supplied context; specific metric '{metric}' with concrete transmission"
                    if omission_material and n_numbers == 0:
                        basis_type = "specific_omission_with_transmission"
                        materiality_basis = "specific omitted/placeholder forecast component with evidence-linked economic transmission to cash conversion/returns"
                elif comparability_guard == "definition_scope_mismatch":
                    # Same label, different measurement definitions (e.g. weighted-average vs
                    # period-end counts): worth reconciling as a medium sensitivity, not a
                    # like-for-like contradiction and not a blocking high.
                    status, effective, blocking = "validated_material", "medium", False
                    basis_type = "definition_scope_sensitivity"
                    materiality_basis = "compared quantities use different measurement definitions; reconcile definitions before treating the difference as a contradiction"
                    reasons.append("definition_scope_mismatch_medium")
                elif comparability_guard:
                    # The compared quantities reconcile (period/aggregation sums), use a mismatched
                    # denominator/scope, or a peer anchor is contradicted by issuer history: the
                    # numbers do not actually contradict the active metric on a like-for-like basis.
                    status, effective, blocking = "unsupported", "low", False
                    basis_type = "noncomparable_or_reconciled_comparison"
                    materiality_basis = f"comparison reconciled or non-comparable on period/denominator/scope basis ({comparability_guard}); no like-for-like material contradiction"
                    reasons.append("unsupported_high_downgraded")
                elif missing_only_pattern or (generic_metric and not supported):
                    effective = "low"
                    blocking = False
                    if missing_only_pattern or structured_basis in {"missing_evidence", "evidence_gap"} or generic_metric:
                        status = "missing_evidence_only" if (missing_only_pattern or structured_basis in {"missing_evidence", "evidence_gap"}) else "unsupported"
                        basis_type = "missing_evidence_only" if status == "missing_evidence_only" else "generic_scepticism"
                    else:
                        status = "unsupported"
                        basis_type = "generic_scepticism"
                    materiality_basis = "no quantified contradiction or specific evidence-linked material mechanism tied to a model metric"
                    reasons.append("unsupported_high_downgraded")
                elif credible_unresolved:
                    # Credible and materially unresolved, but proof is insufficient for a blocking
                    # high: validated medium routed to manual review/sensitivity (never silently
                    # cleared or treated as harmless). Raw text/reasons are preserved on the row.
                    status, effective, blocking = "validated_material", "medium", False
                    basis_type = "credible_unresolved_requires_manual_review"
                    materiality_basis = f"specific metric '{metric}' with evidence/context-linked quantified mechanism, but insufficient corroboration for a blocking high; manual review required"
                    reasons.append("credible_unresolved_manual_review")
                    reasons.append("high_downgraded_to_medium_insufficient_material_basis")
                elif supported and (
                    context_corroborated
                    or evidence_corroborated
                    or weak_valid_evidence
                    or omission_material
                    or (quantified_contradiction and metric_text_overlap and not invalid_only_citation and (context_corroborated or evidence_corroborated))
                ):
                    status, effective, blocking = "validated_material", "medium", False
                    basis_type = "moderate_quantified_link"
                    materiality_basis = f"specific metric '{metric}' with a quantified/concrete link, but not a strong material contradiction"
                    reasons.append("high_downgraded_to_medium_insufficient_material_basis")
                elif supported:
                    # Numbers alone, with an invalid/unrelated-only citation and no metric-context
                    # or evidence corroboration, do not validate even at medium: the numbers do not
                    # demonstrably contradict the relevant metric/period/denominator.
                    status, effective, blocking = "unsupported", "low", False
                    basis_type = "generic_scepticism"
                    materiality_basis = "numeric tokens without corroboration tied to the challenged metric, period, basis or evidence"
                    reasons.append("unsupported_high_downgraded")
                else:
                    status, effective, blocking = "unsupported", "low", False
                    basis_type = "generic_scepticism"
                    materiality_basis = "generic objection without a specific quantified mechanism"
                    reasons.append("unsupported_high_downgraded")
                resolved_basis = None
            elif raw_severity_norm == "medium":
                _money_tokens = [tok for tok in tokens if tok.get("unit") in {"m", "mm", "million", "millions", "bn", "billion"}]
                _money_base = max((abs(n) for n in context_numbers if abs(n) >= 1.0), default=0.0)
                _small_money_only = bool(_money_tokens and _money_base and max(abs(_token_amount(tok)) for tok in _money_tokens) < 0.005 * _money_base)
                if _small_money_only and supported and not self_undermining:
                    # A quantified amount immaterial (<0.5%) against the related context base is a
                    # genuine low-materiality observation, not a medium material challenge.
                    status, effective, blocking = "validated_material", "low", False
                    basis_type = "low_materiality_link"
                    materiality_basis = f"specific metric '{metric}' with quantified amount immaterial (<0.5%) against related context base"
                    reasons.append("medium_downgraded_to_low_immaterial_amount")
                elif supported and not self_undermining:
                    status, effective, blocking = "validated_material", "medium", False
                    basis_type = "moderate_quantified_link"
                    materiality_basis = f"specific metric '{metric}' with quantified/concrete mechanism"
                elif missing_only_pattern:
                    status, effective, blocking = "missing_evidence_only", "low", False
                    basis_type = "missing_evidence_only"
                    materiality_basis = "missing-evidence-only objection without quantified contradiction"
                else:
                    status, effective, blocking = "unsupported", "low", False
                    basis_type = "generic_scepticism"
                    materiality_basis = "no specific quantified mechanism supporting medium severity"
                resolved_basis = None
            else:  # raw low
                if supported or editorial_text:
                    status, effective, blocking = "validated_material", "low", False
                    basis_type = "editorial_or_presentation" if editorial_text and not specific_metric else "low_materiality_link"
                    materiality_basis = "specific but low-materiality observation"
                else:
                    status, effective, blocking = "unsupported", "low", False
                    basis_type = "generic_scepticism"
                    materiality_basis = "no specific quantified mechanism"
                resolved_basis = None

        if status in {"missing_evidence_only", "unsupported"} and challenge_text.strip() and challenge_text.strip() not in missing_evidence:
            missing_evidence.append(challenge_text.strip())
        row = {
            "challenge_id": f"challenge_{index}",
            "challenge_index": index,
            "assumption_metric": metric or None,
            "raw_severity": raw_severity_norm or (str(raw_severity_raw).lower() if raw_severity_raw is not None else None),
            "effective_severity": effective,
            "status": status,
            "blocking": bool(blocking),
            "credible_unresolved": bool(credible_unresolved),
            "manual_review_required": bool(credible_unresolved or blocking),
            "basis_type": basis_type,
            "materiality_basis": materiality_basis,
            "economic_mechanism": mechanism,
            "evidence_ids_valid": valid_ids,
            "evidence_ids_invalid": invalid_ids,
            "reasons": reasons,
            "duplicate_of_index": None,
            "resolved_basis": resolved_basis,
            "suggested_review": suggested,
            "quantified_impact": quantified_impact_raw
            if quantified_impact_raw is not None
            else {"numeric_token_count": n_numbers, "context_corroborated_tokens": context_matches, "large_magnitude": large_magnitude},
            "confidence": challenge.get("confidence"),
            "raw": dict(challenge),
        }
        rows.append(row)

    # Duplicate pass: within a genuinely overlapping same-metric/concern cluster, retain the
    # strongest supported challenge regardless of order (a later stronger high is never suppressed
    # by an earlier weaker medium/low formulation); every weaker member is a non-blocking duplicate
    # linked to the retained strongest challenge. Ties retain the earliest formulation.
    def _challenge_tokens(row: dict) -> set[str]:
        return _token_set(" ".join([str((row["raw"] or {}).get("challenge") or ""), str(row["economic_mechanism"] or "")]))

    def _full_tokens(row: dict) -> set[str]:
        return _token_set(
            " ".join(
                [
                    str((row["raw"] or {}).get("challenge") or ""),
                    str(row["economic_mechanism"] or ""),
                    str((row["raw"] or {}).get("mechanism_flaw") or (row["raw"] or {}).get("economic_mechanism") or ""),
                ]
            )
        )

    def _is_duplicate_pair(left: dict, right: dict) -> bool:
        left_family = _metric_family(str(left["assumption_metric"] or ""))
        right_family = _metric_family(str(right["assumption_metric"] or ""))
        metric_related = bool(left_family & right_family) or left["assumption_metric"] == right["assumption_metric"]
        challenge_containment = containment(_challenge_tokens(left), _challenge_tokens(right))
        full_containment = containment(_full_tokens(left), _full_tokens(right))
        if metric_related and (challenge_containment >= 0.85 or full_containment >= 0.85 or (challenge_containment >= 0.75 and full_containment >= 0.75)):
            return True
        # Same economic concern under differently-named metrics (e.g. receivables collection vs
        # working-capital change, remediation payment vs other claims): require expanded-concern
        # overlap on a specific alias-group token (generic shared tokens like "revenue" do not
        # establish concern identity) plus a shared event signature — shared cited evidence, an
        # identical material money amount, or at least two shared rare subject tokens. Distinct
        # concerns on the same metric (different amounts/evidence/subjects) deliberately do not cluster.
        _alias_tokens = set().union(*_CONCERN_ALIAS_GROUPS) if _CONCERN_ALIAS_GROUPS else set()
        if not ((_expanded_concern_tokens(left_family) & _expanded_concern_tokens(right_family)) & _alias_tokens):
            return False
        left_evidence = {str(item) for item in ((left["raw"] or {}).get("evidence_ids") or []) if str(item).strip()}
        right_evidence = {str(item) for item in ((right["raw"] or {}).get("evidence_ids") or []) if str(item).strip()}
        if left_evidence & right_evidence:
            return True

        def _stem(token: str) -> str:
            return token[:-1] if len(token) > 3 and token.endswith("s") else token

        _subject_stop = {
            "the",
            "and",
            "of",
            "to",
            "in",
            "on",
            "for",
            "a",
            "an",
            "is",
            "are",
            "model",
            "forecast",
            "still",
            "expense",
            "cost",
            "amount",
            "year",
            "fiscal",
            "cash",
            "flow",
            # Outcome/result variables shared by distinct same-metric concerns are not event identity.
            "ebit",
            "margin",
            "revenue",
            "profit",
            "income",
            # Function/auxiliary words shared by unrelated formulations are not subject identity.
            "no",
            "not",
            "has",
            "have",
            "had",
            "will",
            "would",
            "could",
            "may",
            "might",
            "can",
            "at",
            "by",
            "with",
            "from",
            "into",
            "over",
            "before",
            "after",
            "while",
            "but",
            "if",
            "than",
            "then",
            "this",
            "that",
            "it",
            "its",
            "be",
            "been",
            "being",
            "as",
            "or",
        }

        def _subject_tokens(row: dict) -> set[str]:
            text = " ".join([str((row["raw"] or {}).get("challenge") or ""), str(row["economic_mechanism"] or "")]).lower()
            return {_stem(tok) for tok in _token_set(text) if tok not in _subject_stop and not re.fullmatch(r"(fy\d{2,4}|\d{4})", tok)}

        if len(_subject_tokens(left) & _subject_tokens(right)) >= 2:
            return True

        def _money_amounts(row: dict) -> set[float]:
            return {
                _token_amount(tok)
                for tok in _numeric_tokens(" ".join([str((row["raw"] or {}).get("challenge") or ""), str(row["economic_mechanism"] or "")]))
                if str(tok.get("unit") or "").lower() in {"m", "mm", "million", "millions", "bn", "billion"} and abs(_token_amount(tok)) >= 10.0
            }

        left_amounts = _money_amounts(left)
        right_amounts = _money_amounts(right)
        return any(_values_close(left_amt, right_amt) for left_amt in left_amounts for right_amt in right_amounts)

    _severity_rank = {"low": 0, "medium": 1, "high": 2}

    def _strength_key(idx: int) -> tuple:
        row = rows[idx]
        quantified = row.get("quantified_impact") if isinstance(row.get("quantified_impact"), dict) else {}
        return (
            1 if row.get("blocking") else 0,
            _severity_rank.get(str(row.get("effective_severity") or "low").lower(), 0),
            1 if row.get("credible_unresolved") else 0,
            len(row.get("evidence_ids_valid") or []),
            int(quantified.get("context_corroborated_tokens") or 0) if isinstance(quantified, dict) else 0,
            int(quantified.get("numeric_token_count") or 0) if isinstance(quantified, dict) else 0,
            -idx,
        )

    # Cluster pool includes validated rows plus weaker standalone-unsupported medium/low rows: a
    # weak formulation of the same concern as a validated challenge is a duplicate of it (retaining
    # its own calibrated severity), not an independent unsupported objection. Clusters are only
    # collapsed when they contain at least one validated member (see below).
    _validated_idx = [
        idx for idx, row in enumerate(rows) if row["status"] == "validated_material" or (row["status"] in {"unsupported", "missing_evidence_only"} and row.get("raw_severity") in {"medium", "low"})
    ]
    _parent = {idx: idx for idx in _validated_idx}

    def _find(idx: int) -> int:
        root = idx
        while _parent[root] != root:
            root = _parent[root]
        while _parent[idx] != root:
            _parent[idx], idx = root, _parent[idx]
        return root

    for _pos, _left_idx in enumerate(_validated_idx):
        for _right_idx in _validated_idx[_pos + 1 :]:
            if _is_duplicate_pair(rows[_left_idx], rows[_right_idx]):
                _root_left, _root_right = _find(_left_idx), _find(_right_idx)
                if _root_left != _root_right:
                    _parent[_root_right] = _root_left
    _clusters: dict[int, list[int]] = {}
    for idx in _validated_idx:
        _clusters.setdefault(_find(idx), []).append(idx)
    for _members in _clusters.values():
        if len(_members) < 2:
            continue
        if not any(rows[_member]["status"] == "validated_material" for _member in _members):
            continue
        _champion = max(_members, key=_strength_key)
        for _member in _members:
            if _member == _champion:
                continue
            _row = rows[_member]
            if _row["status"] in {"unsupported", "missing_evidence_only"} and _row.get("raw_severity") in {"medium", "low"}:
                _row["effective_severity"] = _row["raw_severity"]
            _row["status"] = "duplicate"
            _row["blocking"] = False
            _row["credible_unresolved"] = False
            _row["manual_review_required"] = False
            _row["duplicate_of_index"] = _champion
            _row["basis_type"] = "duplicate_of_validated_challenge"
            _row["reasons"] = [*_row["reasons"], f"duplicate_of_challenge_{_champion}"]

    validated_high = [row for row in rows if row["status"] == "validated_material" and row["effective_severity"] == "high"]
    blocking_high = [row for row in rows if row["blocking"]]
    credible_unresolved_rows = [row for row in rows if row.get("credible_unresolved")]
    validated_material_count = sum(1 for row in rows if row["status"] == "validated_material")
    if blocking_high:
        verdict = "challenged"
    elif not rows:
        verdict = raw_verdict if raw_verdict in {"mostly_supported", "insufficient_evidence"} else ("mostly_supported" if raw_verdict is None else raw_verdict)
    elif validated_material_count and raw_verdict == "challenged":
        verdict = "challenged"
    elif raw_verdict in {"mostly_supported", "insufficient_evidence"}:
        verdict = raw_verdict
    elif validated_material_count:
        verdict = "challenged"
    else:
        verdict = "mostly_supported"
    no_material_justified = bool(not rows and raw_verdict in {"mostly_supported", "insufficient_evidence"})
    for row in rows:
        if row["evidence_ids_invalid"]:
            warnings.append(f"challenge_{row['challenge_index']}:invalid_evidence_ids:{','.join(row['evidence_ids_invalid'])}")
        if row["status"] in {"unsupported", "missing_evidence_only"} and row["raw_severity"] == "high":
            warnings.append(f"challenge_{row['challenge_index']}:high_downgraded:{row['status']}")
        if row.get("credible_unresolved"):
            warnings.append(f"challenge_{row['challenge_index']}:credible_unresolved_manual_review")
    return {
        "schema": "adversarial_review_validation_v1",
        "raw_verdict": raw_verdict,
        "verdict": verdict,
        "raw_challenge_count": len(raw_challenges),
        "raw_high_count": sum(1 for row in rows if row["raw_severity"] == "high"),
        "validated_high_count": len(validated_high),
        "blocking_high_count": len(blocking_high),
        "credible_unresolved_count": len(credible_unresolved_rows),
        "manual_review_challenge_count": sum(1 for row in rows if row.get("manual_review_required")),
        "material_high_count": len(validated_high),
        "challenges": rows,
        "missing_evidence": missing_evidence,
        "warnings": warnings,
        "no_material_challenge_justified": no_material_justified,
        "evidence_validation_available": registry is not None,
    }


_ADVERSARIAL_CONTEXT_MAX_CHARS = 20000
_PROFILE_PROMPT_FIELDS = tuple(_ECONOMIC_VALIDATION_RULES["profile_prompt_fields"])


def _compact_prompt_scalar(value, max_len: int = 120):
    """Return a short scalar for prompt contexts, or None for blobs/complex values."""
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, (int, float)):
        return float(value) if isinstance(value, float) and not math.isfinite(value) else value
    if isinstance(value, str):
        text = value.strip()
        return text[:max_len] if text else None
    if isinstance(value, dict):
        for key in ("name", "archetype", "label", "classification", "sector", "industry", "ticker", "symbol"):
            inner = _compact_prompt_scalar(value.get(key), max_len)
            if inner is not None:
                return inner
    return None


def _shorten_prompt_strings(value, limit: int):
    if isinstance(value, str):
        return value[:limit] + ("…" if len(value) > limit else "")
    if isinstance(value, list):
        return [_shorten_prompt_strings(item, limit) for item in value]
    if isinstance(value, dict):
        return {key: _shorten_prompt_strings(item, limit) for key, item in value.items()}
    return value


def _bound_prompt_section(value, max_chars: int, *, preserve_list: bool = False):
    """Bound one prompt section by shortening string leaves (never by cutting serialized JSON).

    Dropping trailing list items is a last resort for non-critical sections; critical sections
    (assumptions) pass ``preserve_list=True`` so metric/value rows survive with shortened prose.
    """

    def _size(obj) -> int:
        return len(json.dumps(obj, ensure_ascii=False, default=str))

    if _size(value) <= max_chars:
        return value
    working = json.loads(json.dumps(value, ensure_ascii=False, default=str))
    for limit in (400, 200, 100, 50, 20, 0):
        working = _shorten_prompt_strings(working, limit)
        if _size(working) <= max_chars:
            return working
    if not preserve_list:
        while isinstance(working, list) and len(working) > 1 and _size(working) > max_chars:
            working.pop()
        if isinstance(working, list) and _size(working) <= max_chars:
            return working
        while isinstance(working, dict) and len(working) > 1 and _size(working) > max_chars:
            working.pop(next(reversed(working)))
    return working


def _compact_profile_for_prompt(profile: dict) -> dict:
    """Whitelist-compact the profile for the adversarial prompt.

    Only identity/classification-label scalars and an actuals summary are sent. Huge nested
    blobs (classification evidence, business-model documents, claims, history, evidence packs)
    are excluded by construction, so they can never crowd out assumptions/history/evidence.
    """
    profile = profile if isinstance(profile, dict) else {}
    compact: dict = {}
    for field in _PROFILE_PROMPT_FIELDS:
        if field in profile:
            scalar = _compact_prompt_scalar(profile[field])
            if scalar is not None:
                compact[field] = scalar
    identity = profile.get("identity")
    if isinstance(identity, dict):
        for field in ("name", "ticker", "symbol", "company_id", "exchange", "sector", "industry", "country"):
            if field not in compact and field in identity:
                scalar = _compact_prompt_scalar(identity[field])
                if scalar is not None:
                    compact[field] = scalar
    actuals = profile.get("actuals")
    if isinstance(actuals, dict):
        summary: dict = {}
        for key, val in actuals.items():
            if len(summary) >= 40:
                break
            scalar = _compact_prompt_scalar(val, max_len=80)
            if scalar is not None:
                summary[str(key)[:60]] = scalar
        if summary:
            compact["actuals_summary"] = summary
    return compact


def _build_adversarial_prompt_context(
    *,
    profile: dict,
    assumptions: list[dict],
    evidence: list[dict],
    economic_validation: dict,
    peers: dict,
    dependencies: dict,
    conditions: dict,
) -> dict:
    """Build the bounded adversarial-review prompt context (per-section budgets, complete JSON).

    Assumptions, history anchors, peer brief and evidence always occupy their own bounded
    sections, so a huge profile (or any other single section) can never truncate them out of
    the serialized prompt — the failure mode behind a live review reporting that no forecast
    assumptions had been supplied despite assumptions existing.
    """
    profile = profile if isinstance(profile, dict) else {}
    economic_validation = economic_validation if isinstance(economic_validation, dict) else {}
    peers = peers if isinstance(peers, dict) else {}
    dependencies = dependencies if isinstance(dependencies, dict) else {}
    conditions = conditions if isinstance(conditions, dict) else {}

    peer_brief = []
    for ticker, row in sorted((peers.get("peer_metrics") or {}).items()):
        if isinstance(row, dict) and row.get("included"):
            peer_brief.append(
                {
                    "ticker": ticker,
                    "period_end": _compact_prompt_scalar(row.get("period_end")),
                    "revenue_growth": _compact_prompt_scalar(row.get("revenue_cagr")),
                    "operating_margin": _compact_prompt_scalar(row.get("operating_margin")),
                    "capex_pct_revenue": _compact_prompt_scalar(row.get("capex_pct_revenue")),
                    "ev_ebitda": _compact_prompt_scalar(row.get("ev_ebitda")),
                    "accounting_standard": _compact_prompt_scalar(row.get("accounting_standard")),
                }
            )
    dep_rows = dependencies.get("dependencies") if isinstance(dependencies.get("dependencies"), list) else []
    dep_brief = {
        "edge_count": _compact_prompt_scalar((dependencies.get("coverage") or {}).get("accepted_edges")),
        "quantitative_edges": _compact_prompt_scalar((dependencies.get("coverage") or {}).get("quantitative_edges")),
        "dependencies": [
            {
                "edge_id": _compact_prompt_scalar(row.get("edge_id")),
                "mechanism": _compact_prompt_scalar(row.get("mechanism"), max_len=250),
                "estimation_method": _compact_prompt_scalar(row.get("estimation_method")),
                "financial_line": _compact_prompt_scalar(row.get("financial_line")),
                "quantified": _compact_prompt_scalar(row.get("quantified")),
                "evidence_ids": [str(item)[:80] for item in (row.get("evidence_ids") or [])][:8] if isinstance(row.get("evidence_ids"), list) else [],
            }
            for row in dep_rows[:8]
            if isinstance(row, dict)
        ],
        "stopping_reasons": [str(item)[:200] for item in ((dependencies.get("coverage") or {}).get("stopping_reasons") or [])][:8]
        if isinstance((dependencies.get("coverage") or {}).get("stopping_reasons"), list)
        else _compact_prompt_scalar((dependencies.get("coverage") or {}).get("stopping_reasons")),
    }

    def _scalar_mapping(mapping, max_items: int = 40) -> dict:
        out: dict = {}
        if isinstance(mapping, dict):
            for key, val in mapping.items():
                if len(out) >= max_items:
                    break
                scalar = _compact_prompt_scalar(val)
                if scalar is not None:
                    out[str(key)[:60]] = scalar
        return out

    def _compact_check_rows(rows, fields: tuple[str, ...], max_rows: int = 6) -> list[dict]:
        out_rows: list[dict] = []
        for row in (rows or [])[:max_rows] if isinstance(rows, list) else []:
            if isinstance(row, dict):
                out_rows.append({field: _compact_prompt_scalar(row.get(field), max_len=200) for field in fields})
            else:
                out_rows.append({"text": _compact_prompt_scalar(str(row), max_len=200)})
        return out_rows

    econ_summary = {
        "material_departures": [
            {"metric": _compact_prompt_scalar(row.get("metric")), "material_reasons": [str(r)[:120] for r in (row.get("material_reasons") or [])][:4]}
            for row in (economic_validation.get("material_departures") or [])[:5]
            if isinstance(row, dict)
        ],
        "revisions": _compact_check_rows(economic_validation.get("revisions"), ("metric", "action"), max_rows=5),
        "forecast_checks": _compact_check_rows(economic_validation.get("forecast_checks"), ("name", "status"), max_rows=6),
        "macro_sector_checks": _compact_check_rows(economic_validation.get("macro_sector_checks"), ("name", "metric"), max_rows=6),
        "warnings": [str(item)[:200] for item in (economic_validation.get("warnings") or [])][:8] if isinstance(economic_validation.get("warnings"), list) else [],
    }
    conditions_summary: dict = {}
    if "as_of" in conditions:
        conditions_summary["as_of"] = _compact_prompt_scalar(conditions.get("as_of"))
    for key in ("macro_conditions", "risk_panels"):
        val = conditions.get(key)
        if isinstance(val, dict):
            conditions_summary[key] = _scalar_mapping(val, max_items=20)
        elif val is not None:
            conditions_summary[key] = _compact_prompt_scalar(val)
    if "event_duration" in conditions:
        duration = conditions.get("event_duration")
        conditions_summary["event_duration"] = _scalar_mapping(duration) if isinstance(duration, dict) else _compact_prompt_scalar(duration)

    assumptions_brief = []
    for row in assumptions or []:
        if not isinstance(row, dict) or row.get("metric") not in OPERATING_FORECAST_METRICS:
            continue
        values = row.get("values") if isinstance(row.get("values"), list) else []
        assumptions_brief.append(
            {
                "metric": row.get("metric"),
                "values": [_compact_prompt_scalar(v) for v in values[:12]],
                "provenance": _compact_prompt_scalar(row.get("provenance"), max_len=80),
                "rationale": _compact_prompt_scalar(row.get("rationale"), max_len=300),
                "mechanism": _compact_prompt_scalar(row.get("mechanism"), max_len=300),
                "uncertainty": _compact_prompt_scalar(row.get("uncertainty"), max_len=200),
                "evidence_ids": [str(item)[:80] for item in (row.get("evidence_ids") or [])][:12] if isinstance(row.get("evidence_ids"), list) else [],
            }
        )
    evidence_brief = []
    for record in (evidence or [])[-22:]:
        if not isinstance(record, dict) or not record.get("evidence_id"):
            continue
        evidence_brief.append(
            {
                "evidence_id": str(record["evidence_id"])[:120],
                "company_id": _compact_prompt_scalar(record.get("company_id")),
                "kind": _compact_prompt_scalar(record.get("kind")),
                "title": _compact_prompt_scalar(record.get("title"), max_len=200),
                "text": str(record.get("text") or record.get("excerpt") or "")[:500],
            }
        )

    constraints = [
        "Do not use current share prices, market capitalization, or analyst targets to justify or adjust assumptions.",
        "Challenge the economic mechanism, not merely numbers.",
        "Zero challenges are permitted and expected when the forecast and evidence are coherent: return verdict mostly_supported with an empty material_challenges list and state no material challenge is justified. Do not force objections.",  # noqa: E501
        "Each high-severity challenge must state a concrete economically material mechanism, a materiality basis tied to a specific metric/value, and cited evidence_ids where the objection is evidence-based.",  # noqa: E501
        "Do not repeat the same metric/mechanism concern in multiple challenges; keep only the strongest formulation per assumption/metric.",
        "Missing evidence alone is not a high-severity challenge: record it under missing_evidence unless it is tied to a quantified contradiction.",
        "If disagreement remains plausible and evidence cannot resolve it, require wider uncertainty/confidence downgrade rather than forcing convergence.",
        "Do not average or merge incompatible investment theses.",
    ]
    # History anchors are numeric by construction; whitelist them so stray string blobs in the
    # economic-validation payload can never leak into (or crowd out) the prompt context.
    _anchor_keys = (
        "revenue_cagr",
        "operating_margin_avg",
        "operating_margin_latest",
        "capex_pct_revenue_median",
        "da_pct_revenue_median",
        "nwc_pct_incremental_revenue_median",
        "nwc_pooled_incremental",
        "nwc_incremental_pair_count",
        "current_roic",
        "roic_median",
        "history_years",
    )
    _anchors_raw = economic_validation.get("history_anchors") if isinstance(economic_validation.get("history_anchors"), dict) else {}
    history_anchors = {key: _anchors_raw[key] for key in _anchor_keys if isinstance(_anchors_raw.get(key), (int, float)) and not isinstance(_anchors_raw.get(key), bool)}
    context = {
        "profile_excluding_market_valuation": _bound_prompt_section(_compact_profile_for_prompt(profile), 1200),
        "assumptions": _bound_prompt_section(assumptions_brief, 5000, preserve_list=True),
        "history_anchors": _bound_prompt_section(history_anchors, 800),
        "peer_brief": _bound_prompt_section(peer_brief[:8], 1200),
        "economic_validation": _bound_prompt_section(econ_summary, 2000),
        "dependency_brief": _bound_prompt_section(dep_brief, 1200),
        "shared_conditions_summary": _bound_prompt_section(conditions_summary, 600),
        "evidence": _bound_prompt_section(evidence_brief, 4000),
        "constraints": constraints,
    }
    # Final guarantee: the complete serialized context fits the budget without ever slicing
    # the JSON string. Per-section budgets already sum below the cap; shrink evidence first
    # (preserving at least one item) if pathological inputs still exceed it.
    for _ in range(5):
        if len(json.dumps(context, ensure_ascii=False, default=str)) <= _ADVERSARIAL_CONTEXT_MAX_CHARS:
            break
        current_evidence = context.get("evidence") if isinstance(context.get("evidence"), list) else []
        context["evidence"] = _bound_prompt_section(current_evidence, max(500, len(json.dumps(current_evidence, ensure_ascii=False, default=str)) // 2))
    return context


def run_adversarial_review(
    *,
    ai_client: OpenAIClient | None,
    profile: dict,
    assumptions: list[dict],
    evidence: list[dict],
    economic_validation: dict,
    peers: dict,
    dependencies: dict,
    conditions: dict,
    max_output_tokens: int = 3000,
) -> dict:
    """Independent adversarial AI pass challenging the forecast before acceptance; never uses price/targets."""
    base = {
        "role": "adversarial_reviewer",
        "ok": False,
        "mode": "not_run",
        "verdict": "not_run",
        "strongest_counter_thesis": "",
        "material_challenges": [],
        "invalidation_conditions": [],
        "uncertainty_adjustments": [],
        "missing_evidence": [],
        "evidence_ids": [],
        "validation": None,
        "call": {},
    }
    if ai_client is None:
        return base
    # Bounded per-section context: profile is whitelist-compacted and every section is
    # individually truncated/summarized, so assumptions/history/evidence always survive
    # serialization complete (never a mid-structure JSON slice).
    context = _build_adversarial_prompt_context(
        profile=profile,
        assumptions=assumptions,
        evidence=evidence,
        economic_validation=economic_validation,
        peers=peers,
        dependencies=dependencies,
        conditions=conditions,
    )
    schema = {
        "verdict": "challenged|mostly_supported|insufficient_evidence",
        "strongest_counter_thesis": "concise strongest bear/counter argument",
        "material_challenges": [
            {
                "assumption_metric": "revenue_growth|ebit_margin|...",
                "challenge": "...",
                "severity": "high|medium|low",
                "evidence_ids": ["ID"],
                "mechanism_flaw": "...",
                "economic_mechanism": "...",
                "basis_type": "quantified_contradiction|baseline_reconciliation|specific_omission|missing_evidence|other",
                "materiality_basis": "concrete materiality basis tied to a specific metric/value",
                "quantified_impact": "numeric magnitude/percentage/currency effect if quantified, else null",
                "confidence": "high|medium|low",
                "suggested_review": "...",
            }
        ],
        "invalidation_conditions": ["condition that would invalidate base thesis"],
        "uncertainty_adjustments": [{"metric": "...", "recommendation": "widen range / lower confidence / obtain evidence", "rationale": "..."}],
        "missing_evidence": ["..."],
        "evidence_ids": ["ID"],
    }
    user = (
        f"Adversarially review the forecast for {profile.get('name') or profile.get('company_id')}. "
        f"Return JSON matching schema: {json.dumps(schema)}. Be concise (at most 5 challenges; zero challenges with verdict mostly_supported "
        f"are correct when no material challenge is justified — do not invent objections). Context:\n{json.dumps(context, ensure_ascii=False, default=str)}"
    )
    before = ai_client.usage_summary()
    try:
        payload = ai_client.chat_json("adversarial_reviewer", ADVERSARIAL_SYSTEM_PROMPT, user, max_output_tokens=max_output_tokens)
        after = ai_client.usage_summary()
        call = {
            "role": "adversarial_reviewer",
            "ok": True,
            "input_tokens": int(after.get("input_tokens", 0)) - int(before.get("input_tokens", 0)),
            "output_tokens": int(after.get("output_tokens", 0)) - int(before.get("output_tokens", 0)),
            "estimated_cost_usd": float(after.get("estimated_cost_usd", 0.0)) - float(before.get("estimated_cost_usd", 0.0)),
            "estimated_cost_eur": float(after.get("estimated_cost_eur", 0.0)) - float(before.get("estimated_cost_eur", 0.0)),
        }
        raw_challenges = payload.get("material_challenges", []) if isinstance(payload.get("material_challenges"), list) else []
        validation = validate_adversarial_review(
            {
                "verdict": payload.get("verdict"),
                "material_challenges": raw_challenges,
                "missing_evidence": payload.get("missing_evidence") if isinstance(payload.get("missing_evidence"), list) else [],
            },
            evidence_by_id={record["evidence_id"]: record for record in evidence if isinstance(record, dict) and record.get("evidence_id")},
            assumptions=assumptions,
            actuals=profile.get("actuals") if isinstance(profile, dict) else None,
            forecast={"warnings": list(economic_validation.get("warnings") or []) if isinstance(economic_validation, dict) else []},
        )
        validated_challenges = [dict(row.get("raw") or {}) for row in validation["challenges"] if row.get("status") == "validated_material"]
        return {
            "role": "adversarial_reviewer",
            "ok": True,
            "mode": "live",
            "verdict": payload.get("verdict", "challenged"),
            "strongest_counter_thesis": payload.get("strongest_counter_thesis", ""),
            "material_challenges": raw_challenges,
            "raw_material_challenges": raw_challenges,
            "validated_material_challenges": validated_challenges,
            "validation": validation,
            "invalidation_conditions": payload.get("invalidation_conditions", []) if isinstance(payload.get("invalidation_conditions"), list) else [],
            "uncertainty_adjustments": payload.get("uncertainty_adjustments", []) if isinstance(payload.get("uncertainty_adjustments"), list) else [],
            "missing_evidence": payload.get("missing_evidence", []) if isinstance(payload.get("missing_evidence"), list) else [],
            "evidence_ids": payload.get("evidence_ids", []) if isinstance(payload.get("evidence_ids"), list) else [],
            "raw_payload": payload,
            "call": call,
        }
    except (ProviderError, ValidationError, ValueError, KeyError, OSError) as exc:
        after = ai_client.usage_summary()
        return {
            **base,
            "mode": "live_error",
            "error": f"{type(exc).__name__}: {exc}",
            "call": {
                "role": "adversarial_reviewer",
                "ok": False,
                "error": f"{type(exc).__name__}: {exc}",
                "estimated_cost_eur": float(after.get("estimated_cost_eur", 0.0)) - float(before.get("estimated_cost_eur", 0.0)),
            },
        }
