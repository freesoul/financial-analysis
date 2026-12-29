"""Deterministic forecast construction, provenance validation and dependency-safe scenario integration."""

# pylint: disable=line-too-long,duplicate-code

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from itertools import pairwise

from ..coercion import median, strict_float
from ..company.ai import evidence_supports_claim, evidence_supports_numbers
from ..errors import ModelValidationError, ValidationError
from .common import expand_path
from .consistency import check_cash_taxes
from .metrics import classify_metric, tax_basis

PROVENANCE_CLASSES = {
    "historical_observation",
    "management_guidance",
    "independent_forecast",
    "empirical_estimate",
    "scenario_assumption",
    "derived_calculation",
}
REJECTED_PROVENANCE = {"unsupported_hypothesis", "estimate_without_basis"}
SUPPORTED_ASSUMPTION_METRICS = {
    "revenue_growth",
    "ebit_margin",
    "gross_margin",
    "operating_expense_growth",
    "cash_tax_rate",
    "dep_amort_pct_revenue",
    "capex_pct_revenue",
    "nwc_pct_incremental_revenue",
    "sbc_pct_revenue",
    "share_dilution_pct",
    "dividend_payout_ratio",
    "interest_expense_pct_debt",
    "revenue_level",
    "ebit_level",
    "terminal_growth",
    "terminal_roi",
    "terminal_margin",
}
OPERATING_FORECAST_METRICS = (
    "revenue_growth",
    "ebit_margin",
    "cash_tax_rate",
    "dep_amort_pct_revenue",
    "capex_pct_revenue",
    "nwc_pct_incremental_revenue",
    "sbc_pct_revenue",
    "share_dilution_pct",
)
RATE_LIKE_METRICS = {
    "revenue_growth",
    "ebit_margin",
    "gross_margin",
    "operating_expense_growth",
    "cash_tax_rate",
    "dep_amort_pct_revenue",
    "capex_pct_revenue",
    "nwc_pct_incremental_revenue",
    "sbc_pct_revenue",
    "share_dilution_pct",
    "dividend_payout_ratio",
    "terminal_growth",
    "terminal_roi",
    "terminal_margin",
}


def _history_metric_number(value) -> float | None:
    """Numeric metric from a history row (plain float or ``{"value": ...}`` record)."""
    if isinstance(value, dict):
        return strict_float(value.get("value"))
    return strict_float(value)


def _nwc_period_components(metrics: dict) -> dict | None:
    """Matched operating-NWC components for one period, or None when core components are undisclosed.

    Operating components only: receivables and inventory (assets) less payables and contract
    liabilities (deferred revenue). Cash, debt, leases and other current assets/liabilities are
    non-operating for this purpose and are never swept in via a working-capital total. Absent
    optional components are reported as undisclosed, never as zero or not-applicable.
    """
    receivables = _history_metric_number(metrics.get("receivables"))
    payables = _history_metric_number(metrics.get("payables"))
    if receivables is None or payables is None:
        return None
    components = {"receivables": receivables, "payables": payables}
    inventory = _history_metric_number(metrics.get("inventory"))
    if inventory is not None:
        components["inventory"] = inventory
    contract = None
    contract_scope = None
    deferred_total = _history_metric_number(metrics.get("deferred_revenue"))
    if deferred_total is None:
        deferred_total = _history_metric_number(metrics.get("contract_liabilities"))
    deferred_current = _history_metric_number(metrics.get("deferred_revenue_current"))
    deferred_noncurrent = _history_metric_number(metrics.get("deferred_revenue_noncurrent"))
    if deferred_total is not None:
        contract, contract_scope = deferred_total, "total"
    elif deferred_current is not None and deferred_noncurrent is not None:
        contract, contract_scope = deferred_current + deferred_noncurrent, "current_plus_noncurrent"
    elif deferred_current is not None:
        contract, contract_scope = deferred_current, "current_only"
    if contract is not None:
        components["contract_liabilities"] = contract
    nwc = components["receivables"] + components.get("inventory", 0.0) - components["payables"] - components.get("contract_liabilities", 0.0)
    return {
        "components": components,
        "nwc": nwc,
        "optional_present": sorted(set(components) & {"inventory", "contract_liabilities"}),
        "contract_scope": contract_scope,
        "observed_zero_components": sorted(key for key, val in components.items() if val == 0.0),
    }


def historical_incremental_nwc(history: list[dict]) -> dict:
    """Comparable incremental NWC estimate: median Δoperating-NWC / Δrevenue over matched periods.

    ``nwc_pct_incremental_revenue`` in the forecast is a change/change ratio, so its historical
    comparator must be the same change/change quantity — not a balance/revenue level ratio. A pair
    is eligible only when both periods share the same operating component scope (same optional
    components present and same contract-liability scope) and revenue moved materially. Pairs that
    fail this are recorded as excluded with reasons; missing components are undisclosed, not zero.
    Instability (range/sign mix across pair ratios) is reported for sensitivity, never used to pick
    a passing ratio.
    """
    rows = []
    for row in history or []:
        if not isinstance(row, dict):
            continue
        rows.append((str(row.get("period_end") or ""), row.get("metrics") if isinstance(row.get("metrics"), dict) else {}))
    rows.sort(key=lambda item: item[0])
    periods = []
    undisclosed: set[str] = set()
    for period_end, metrics in rows:
        revenue = _history_metric_number(metrics.get("revenue"))
        comps = _nwc_period_components(metrics)
        present = set(comps["components"]) if comps else set()
        for key in ("receivables", "inventory", "payables", "contract_liabilities"):
            if key not in present:
                undisclosed.add(key)
        periods.append({"period_end": period_end, "revenue": revenue, "components": comps, "metrics": metrics})
    pairs: list[dict] = []
    excluded: list[dict] = []
    for prev, curr in pairwise(periods):
        label = {"period_from": prev["period_end"], "period_to": curr["period_end"]}
        if prev["components"] is None or curr["components"] is None:
            present_keys = set((prev["components"] or {}).get("components", {})) | set((curr["components"] or {}).get("components", {}))
            missing = [key for key in ("receivables", "inventory", "payables", "contract_liabilities") if key not in present_keys]
            excluded.append({**label, "reason": "core_component_undisclosed", "missing_components": missing or sorted(undisclosed)})
            continue
        if prev["components"]["optional_present"] != curr["components"]["optional_present"] or prev["components"]["contract_scope"] != curr["components"]["contract_scope"]:
            excluded.append(
                {
                    **label,
                    "reason": "component_scope_mismatch",
                    "missing_components": sorted(set(prev["components"]["components"]) ^ set(curr["components"]["components"])),
                }
            )
            continue
        if prev["revenue"] is None or curr["revenue"] is None:
            excluded.append({**label, "reason": "revenue_undisclosed"})
            continue
        delta_revenue = float(curr["revenue"]) - float(prev["revenue"])
        if abs(delta_revenue) <= 0.01 * max(abs(float(curr["revenue"])), abs(float(prev["revenue"]))):
            excluded.append({**label, "reason": "immaterial_revenue_change_denominator", "delta_revenue": delta_revenue})
            continue
        delta_nwc = float(curr["components"]["nwc"]) - float(prev["components"]["nwc"])
        delta_by_component = {
            key: float(curr["components"]["components"].get(key, 0.0)) - float(prev["components"]["components"].get(key, 0.0))
            for key in sorted(set(prev["components"]["components"]) | set(curr["components"]["components"]))
        }
        pairs.append(
            {
                **label,
                "delta_revenue": delta_revenue,
                "delta_nwc": delta_nwc,
                "delta_by_component": delta_by_component,
                "components": sorted(curr["components"]["components"]),
                "contract_scope": curr["components"]["contract_scope"],
                "ratio": delta_nwc / delta_revenue,
            }
        )
    ratios = [float(pair["ratio"]) for pair in pairs]
    pooled = (sum(float(pair["delta_nwc"]) for pair in pairs) / sum(float(pair["delta_revenue"]) for pair in pairs)) if pairs and sum(float(pair["delta_revenue"]) for pair in pairs) != 0 else None
    span = (max(ratios) - min(ratios)) if len(ratios) >= 2 else 0.0
    instability = {
        "pair_ratio_range": span if ratios else None,
        "sign_mixed": bool(any(ratio > 0 for ratio in ratios) and any(ratio < 0 for ratio in ratios)),
        "unstable": bool(len(ratios) >= 2 and span > 0.20),
        "note": "pair ratios span more than 20pp" if len(ratios) >= 2 and span > 0.20 else "pair ratios span within 20pp" if ratios else "no eligible pairs",
    }
    included = sorted({key for pair in pairs for key in pair["components"]})
    return {
        "basis": (
            "matched incremental delta operating NWC / delta revenue over comparable annual periods; "
            "operating components only (receivables, inventory, payables, contract liabilities); "
            "undisclosed components are neither zero nor not-applicable"
        ),
        "estimate": median(ratios),
        "median_incremental": median(ratios),
        "pooled_estimate": pooled,
        "pair_count": len(pairs),
        "pairs": pairs,
        "excluded_pairs": excluded,
        "components_included": included,
        "component_status": "matched" if pairs else "insufficient_matched_pairs",
        "undisclosed_components": sorted(undisclosed - set(included)) if pairs else sorted(undisclosed),
        "instability": instability,
    }


@dataclass
class ForecastAssumption:
    """One named forecast assumption path with explicit provenance and uncertainty."""

    assumption_id: str
    metric: str
    values: tuple[float, ...]
    unit: str = "fraction"
    provenance: str = "independent_forecast"
    evidence_ids: list[str] = field(default_factory=list)
    rationale: str = ""
    confidence: str = "medium"
    uncertainty: dict = field(default_factory=dict)
    valid_range: tuple[float, float] | None = None
    source_note: str = ""
    mechanism: str = ""

    def to_dict(self) -> dict:
        """Return a serializable assumption."""
        return {
            "assumption_id": self.assumption_id,
            "metric": self.metric,
            "values": list(self.values),
            "unit": self.unit,
            "provenance": self.provenance,
            "evidence_ids": list(self.evidence_ids),
            "rationale": self.rationale,
            "confidence": self.confidence,
            "uncertainty": dict(self.uncertainty),
            "valid_range": list(self.valid_range) if self.valid_range else None,
            "source_note": self.source_note,
            "mechanism": self.mechanism,
        }


def validate_assumption_bundle(  # pylint: disable=too-many-branches,too-many-statements
    assumptions: list[dict],
    *,
    horizon: int,
    evidence_by_id: dict[str, dict] | None = None,
    allow_unsupported: bool = False,
) -> dict:
    """Validate assumption provenance, evidence grounding, ranges and path shapes."""
    accepted: list[dict] = []
    rejected: list[dict] = []
    warnings: list[str] = []
    seen = set()
    evidence_by_id = evidence_by_id or {}
    for index, raw in enumerate(assumptions or []):
        if not isinstance(raw, dict):
            rejected.append({"index": index, "reason": "assumption_not_object"})
            continue
        metric = str(raw.get("metric") or "").strip()
        assumption_id = str(raw.get("assumption_id") or raw.get("id") or f"{metric}_{index}")
        provenance = str(raw.get("provenance") or raw.get("category") or "").strip()
        if metric not in SUPPORTED_ASSUMPTION_METRICS:
            rejected.append({"assumption_id": assumption_id, "metric": metric, "reason": "unsupported_assumption_metric"})
            continue
        if assumption_id in seen:
            rejected.append({"assumption_id": assumption_id, "reason": "duplicate_assumption_id"})
            continue
        seen.add(assumption_id)
        if (provenance in REJECTED_PROVENANCE or provenance not in PROVENANCE_CLASSES) and (provenance == "unsupported_hypothesis" or not allow_unsupported):
            rejected.append({"assumption_id": assumption_id, "reason": f"invalid_or_unsupported_provenance:{provenance}"})
            continue
        try:
            values = expand_path(raw.get("values", raw.get("value", raw.get("path"))), horizon, assumption_id, error_type=ValidationError, check_finite=True)
        except (ValidationError, TypeError, ValueError) as exc:
            rejected.append({"assumption_id": assumption_id, "reason": str(exc)})
            continue
        unit = str(raw.get("unit") or ("fraction" if metric in RATE_LIKE_METRICS else "company_currency_m"))
        valid_range = raw.get("valid_range")
        if valid_range is not None:
            if not isinstance(valid_range, (list, tuple)) or len(valid_range) != 2:
                rejected.append({"assumption_id": assumption_id, "reason": "valid_range_must_be_pair"})
                continue
            valid_range = (float(valid_range[0]), float(valid_range[1]))
            if any(not valid_range[0] <= value <= valid_range[1] for value in values):
                rejected.append({"assumption_id": assumption_id, "reason": f"value_outside_explicit_valid_range:{valid_range}"})
                continue
        if metric in RATE_LIKE_METRICS:
            from .forecast_context import validate_forecast

            invalid_bounds = False
            if metric in {"revenue_growth", "ebit_margin", "gross_margin", "terminal_margin", "terminal_growth"}:
                try:
                    result = validate_forecast({metric: {**raw, "values": values}}, context=raw.get("context") or {})
                    if result["rejected"]:
                        reason = result["rejected"][0]["reason"]
                        if reason == "departure_from_legacy":
                            reason = {
                                "revenue_growth": "revenue_growth_above_100pct_implausible",
                                "ebit_margin": "ebit_margin_outside_-300pct_to_100pct",
                                "gross_margin": "gross_margin_must_be_between_0_and_1",
                                "terminal_margin": "terminal_margin_must_be_between_0_and_1",
                                "terminal_growth": "terminal_growth_outside_-5pct_to_8pct",
                            }[metric]
                        rejected.append({"assumption_id": assumption_id, "reason": reason})
                        invalid_bounds = True
                except ValueError as exc:
                    reason = "revenue_growth_must_exceed_-100pct" if metric == "revenue_growth" and any(value <= -1 for value in values) else str(exc)
                    rejected.append({"assumption_id": assumption_id, "reason": reason})
                    invalid_bounds = True
            for value in values:
                if metric in {"revenue_growth", "ebit_margin", "gross_margin", "terminal_margin", "terminal_growth"}:
                    continue
                if metric in {"cash_tax_rate", "terminal_roi"}:
                    if not 0 <= value <= 1:
                        rejected.append({"assumption_id": assumption_id, "reason": f"{metric}_must_be_between_0_and_1"})
                        invalid_bounds = True
                        break
                elif value < -1 or value > 2:
                    rejected.append({"assumption_id": assumption_id, "reason": f"{metric}_outside_plausible_bounds"})
                    invalid_bounds = True
                    break
            if invalid_bounds:
                continue
        evidence_ids = [str(eid) for eid in (raw.get("evidence_ids") or []) if str(eid)]
        invalid_ids = [eid for eid in evidence_ids if eid not in evidence_by_id]
        if invalid_ids:
            rejected.append({"assumption_id": assumption_id, "reason": f"unknown_evidence_ids:{invalid_ids}"})
            continue
        rationale = str(raw.get("rationale") or raw.get("basis") or "").strip()
        if provenance in {"historical_observation", "management_guidance", "empirical_estimate"} and not evidence_ids:
            rejected.append({"assumption_id": assumption_id, "reason": f"{provenance}_requires_evidence_ids"})
            continue
        if provenance == "management_guidance":
            texts = [evidence_by_id[eid]["text"] for eid in evidence_ids]
            if metric in RATE_LIKE_METRICS:
                ok, _missing, reason = evidence_supports_numbers([(value, "percent" if abs(value) <= 1.5 else "number") for value in values], texts)
                if not ok and not raw.get("allow_guidance_conversion"):
                    rejected.append({"assumption_id": assumption_id, "reason": f"management_guidance_numbers_not_grounded:{reason}"})
                    continue
        if provenance in {"independent_forecast", "scenario_assumption", "derived_calculation"} and not rationale:
            rejected.append({"assumption_id": assumption_id, "reason": f"{provenance}_requires_rationale"})
            continue
        if provenance == "scenario_assumption" and not (raw.get("scenario") or raw.get("scenario_assumptions")):
            warnings.append(f"{assumption_id}:scenario_assumption_missing_scenario_label")
        accepted.append(
            ForecastAssumption(
                assumption_id=assumption_id,
                metric=metric,
                values=values,
                unit=unit,
                provenance=provenance,
                evidence_ids=evidence_ids,
                rationale=rationale,
                confidence=str(raw.get("confidence") or "medium"),
                uncertainty=(raw.get("uncertainty") if isinstance(raw.get("uncertainty"), dict) else ({"basis": str(raw.get("uncertainty"))} if raw.get("uncertainty") else {})),
                valid_range=valid_range,
                source_note=str(raw.get("source_note") or ""),
                mechanism=str(raw.get("mechanism") or raw.get("economic_mechanism") or ""),
            ).to_dict()
        )
    return {"accepted": accepted, "rejected": rejected, "warnings": warnings, "horizon": horizon}


def _identity_propagation_exclusions(simulation: dict, company_id: str) -> dict[str, dict]:
    """Identify derived identity-propagation contributions that would double count.

    An edge is derived when its cause node is itself the effect of an upstream
    edge (e.g. revenue -> operating_profit downstream of factor -> revenue).
    When the upstream node's financial line is already present in this
    simulation's statement changes, the forecast will carry that originating
    shock into EBIT itself (revenue margin effect / expense reversal), so the
    derived contribution must be excluded from the FCFF schedule.  When no
    upstream statement line is present (e.g. factor -> fuel_cost driver ->
    operating_profit), the derived edge is the only carrier and is kept.
    """
    impact = (simulation.get("company_impacts") or {}).get(company_id, {})
    financial_changes = impact.get("financial_estimate_changes") or {}
    if not financial_changes:
        return {}
    contributions = simulation.get("edge_contributions") or []
    edge_info: dict[str, dict] = {}
    periods_by_edge: dict[str, dict[int, dict]] = {}
    for contribution in contributions:
        edge_id = contribution.get("edge_id")
        if not edge_id:
            continue
        for period_row in contribution.get("periods") or []:
            edge_info.setdefault(edge_id, period_row)
            periods_by_edge.setdefault(edge_id, {})[int(period_row.get("period", 0))] = period_row
    if not edge_info:
        return {}
    edges_by_effect: dict[str, list[dict]] = {}
    edge_ids_by_effect: dict[str, list[str]] = {}
    for edge_id, info in edge_info.items():
        if info.get("effect_id"):
            edges_by_effect.setdefault(str(info["effect_id"]), []).append(info)
            edge_ids_by_effect.setdefault(str(info["effect_id"]), []).append(edge_id)

    def originating_cause(info: dict) -> str:
        seen: set[str] = set()
        current = str(info.get("cause_id") or "")
        while current and current not in seen:
            seen.add(current)
            upstream = edges_by_effect.get(current) or []
            if not upstream:
                return current
            current = str(min(upstream, key=lambda row: str(row.get("edge_id"))).get("cause_id") or "")
        return current

    driver_line_by_node: dict[str, str | None] = {}
    for driver in impact.get("operating_driver_changes") or []:
        for change in driver.get("changes") or []:
            driver_line_by_node[str(driver.get("node_id"))] = change.get("financial_line") or driver_line_by_node.get(str(driver.get("node_id")))

    exclusions: dict[str, dict] = {}
    for edge_id in sorted(edge_info):
        info = edge_info[edge_id]
        cause_id = str(info.get("cause_id") or "")
        upstream_edges = edges_by_effect.get(cause_id) or []
        if not upstream_edges:
            continue  # originating edge: carries its own shock, never excluded here
        upstream_line = driver_line_by_node.get(cause_id)
        if not upstream_line:
            upstream_line = min(upstream_edges, key=lambda row: str(row.get("edge_id"))).get("financial_line")
        if not upstream_line or upstream_line == info.get("financial_line"):
            continue
        if upstream_line not in financial_changes:
            continue  # derived edge is the sole carrier to statements; keep it
        upstream_periods = (financial_changes.get(upstream_line) or {}).get("periods") or []
        if not any(abs(float(row.get("delta", 0.0))) > 1e-12 for row in upstream_periods):
            continue
        upstream_edge_ids = edge_ids_by_effect.get(cause_id) or []
        if upstream_edge_ids:
            upstream_edge_nonzero = False
            for upstream_edge_id in upstream_edge_ids:
                for upstream_row in (periods_by_edge.get(upstream_edge_id) or {}).values():
                    if any(
                        abs(float(upstream_row.get(key, 0.0) or 0.0)) > 1e-12
                        for key in ("delta_base", "delta_low", "delta_high", "delta")
                    ):
                        upstream_edge_nonzero = True
                        break
                if upstream_edge_nonzero:
                    break
            if not upstream_edge_nonzero:
                continue  # another shock moved the upstream line; this edge did not contribute
        periods = periods_by_edge.get(edge_id, {})
        exclusions[edge_id] = {
            "edge_id": edge_id,
            "cause_id": cause_id,
            "effect_id": info.get("effect_id"),
            "financial_line": info.get("financial_line"),
            "upstream_financial_line": upstream_line,
            "originating_cause_id": originating_cause(info),
            "reason": "identity_propagation_double_count_excluded",
            "blocked_reason": "identity_propagation_double_count_excluded",
            "amount_excluded_year1_base": sum(float(row.get("delta_base", 0.0)) for row in periods.values()),
            "amount_excluded_year1_low": sum(float(row.get("delta_low", row.get("delta_base", 0.0))) for row in periods.values()),
            "amount_excluded_year1_high": sum(float(row.get("delta_high", row.get("delta_base", 0.0))) for row in periods.values()),
            "periods_excluded": sorted(periods),
        }
    return exclusions


def dependency_adjustment_schedule(
    simulation: dict,
    company_id: str,
    *,
    horizon: int,
    duration_years: int = 1,
    fade_years: int = 0,
    evidence_ids_by_line: dict[str, list[str]] | None = None,
) -> dict:
    """Convert quarterly M5.1 scenario simulation impacts into an annual, metric-labelled adjustment schedule.

    Identity/derived propagation contributions (e.g. revenue -> operating_profit
    downstream of an upstream revenue edge whose line is already in the
    schedule) are excluded per originating cause to prevent double counting in
    FCFF; see ``_identity_propagation_exclusions``.  Direct contributions to
    the same line are retained as the residual.
    """
    impact = (simulation.get("company_impacts") or {}).get(company_id, {})
    exclusions_by_edge = _identity_propagation_exclusions(simulation, company_id)
    contributions_by_edge: dict[str, dict[int, dict]] = {}
    for contribution in simulation.get("edge_contributions") or []:
        edge_id = contribution.get("edge_id")
        if edge_id in exclusions_by_edge:
            contributions_by_edge[edge_id] = {int(row.get("period", 0)): row for row in contribution.get("periods") or []}
    exclusions_by_line: dict[str, list[dict]] = {}
    for exclusion in exclusions_by_edge.values():
        exclusions_by_line.setdefault(str(exclusion.get("financial_line")), []).append(exclusion)
    lines = {}
    dropped_identity_lines: list[str] = []
    for line, payload in (impact.get("financial_estimate_changes") or {}).items():
        raw_periods = payload.get("periods", [])
        periods = [dict(row) for row in raw_periods]
        line_exclusions = exclusions_by_line.get(line) or []
        if line_exclusions:
            by_period = {int(row.get("period", 0)): row for row in periods}
            for exclusion in line_exclusions:
                for period, contribution_row in contributions_by_edge.get(str(exclusion["edge_id"]), {}).items():
                    target = by_period.get(period)
                    if target is None:
                        continue
                    original_delta = float(target.get("delta", 0.0))
                    target["delta"] = original_delta - float(contribution_row.get("delta_base", 0.0))
                    target["low"] = float(target.get("low", original_delta)) - float(
                        contribution_row.get("delta_low", contribution_row.get("delta_base", 0.0))
                    )
                    target["high"] = float(target.get("high", original_delta)) - float(
                        contribution_row.get("delta_high", contribution_row.get("delta_base", 0.0))
                    )
                    if target.get("baseline") is not None:
                        target["baseline_after"] = float(target["baseline"]) + float(target["delta"])
        annual_year1 = sum(float(row.get("delta", 0.0)) for row in periods)
        low_year1 = sum(float(row.get("low", row.get("delta", 0.0))) for row in periods)
        high_year1 = sum(float(row.get("high", row.get("delta", 0.0))) for row in periods)
        values = []
        low_values = []
        high_values = []
        for year in range(horizon):
            if duration_years >= horizon or year < max(0, duration_years):
                factor = 1.0
            elif fade_years > 0 and year < max(0, duration_years) + fade_years:
                factor = 1.0 - (year - max(0, duration_years) + 1) / (fade_years + 1.0)
            else:
                factor = 0.0
            values.append(annual_year1 * factor)
            low_values.append(low_year1 * factor)
            high_values.append(high_year1 * factor)
        if line_exclusions and abs(annual_year1) <= 1e-12 and abs(low_year1) <= 1e-12 and abs(high_year1) <= 1e-12:
            # Line consisted solely of identity-propagation contributions whose
            # originating shock is already carried by the upstream line.
            dropped_identity_lines.append(line)
            continue
        metric = classify_metric(line)
        basis = tax_basis(line)
        line_record = {
            "financial_line": line,
            "metric_class": metric,
            "tax_basis": basis,
            "values": values,
            "low_values": low_values,
            "high_values": high_values,
            "year1_annual_delta": annual_year1,
            "source_periods": periods,
            "evidence_ids": (evidence_ids_by_line or {}).get(line, []),
            "duration_years": duration_years,
            "fade_years": fade_years,
            "schedule_basis": "explicit scenario persistence/fade assumption applied to four-quarter simulated annual delta",
        }
        if line_exclusions:
            line_record["identity_propagation_excluded_edge_ids"] = sorted(str(item["edge_id"]) for item in line_exclusions)
            line_record["identity_propagation_excluded_amount_year1"] = sum(
                abs(float(item.get("amount_excluded_year1_base") or 0.0)) for item in line_exclusions
            )
        lines[line] = line_record
    qualitative = []
    for item in impact.get("qualitative_dependencies", []):
        qualitative.append(
            {
                "edge_id": item.get("edge_id"),
                "cause_id": item.get("cause_id"),
                "effect_id": item.get("effect_id"),
                "financial_line": item.get("financial_line"),
                "mechanism": item.get("mechanism"),
                "evidence_ids": item.get("supporting_evidence_ids", []),
                "note": "Qualitative dependency carried as a valuation warning/risk; no numeric coefficient applied.",
            }
        )
    schedule = {
        "company_id": company_id,
        "lines": lines,
        "qualitative": qualitative,
        "break_even": [row for row in simulation.get("break_even", []) if row.get("company_id") == company_id],
        "extrapolation_events": simulation.get("extrapolation_events", []),
        "empirical_model_usage": simulation.get("empirical_model_usage", []),
    }
    if exclusions_by_edge:
        schedule["identity_propagation_exclusions"] = [
            {**exclusions_by_edge[edge_id], "line_dropped": exclusions_by_edge[edge_id].get("financial_line") in dropped_identity_lines}
            for edge_id in sorted(exclusions_by_edge)
        ]
        schedule["dropped_identity_propagation_lines"] = sorted(dropped_identity_lines)
    return schedule


def build_fcff_forecast(  # pylint: disable=too-many-locals,too-many-statements
    actuals: dict,
    assumptions: list[dict],
    *,
    horizon: int,
    scenario: str = "base",
    dependency_schedule: dict | None = None,
    recognize_loss_tax_benefit: bool = False,
    sbc_addback: bool | None = None,
    share_dilution_path: list[float] | None = None,
    evidence_by_id: dict[str, dict] | None = None,
) -> dict:
    """Build a deterministic FCFF forecast with dependency adjustments and accounting guards."""
    required_actuals = ["revenue", "operating_income", "cash_tax_rate"]
    missing = [name for name in required_actuals if actuals.get(name) is None]
    if missing:
        raise ModelValidationError("missing actual forecast anchors: " + ", ".join(missing))
    evaluated = validate_assumption_bundle(assumptions, horizon=horizon, evidence_by_id=evidence_by_id)
    if evaluated["rejected"]:
        raise ModelValidationError("invalid forecast assumptions: " + "; ".join(item.get("reason", "") for item in evaluated["rejected"]))
    assumption_map = {item["metric"]: item for item in evaluated["accepted"]}
    base_revenue = float(actuals["revenue"])
    base_ebit = float(actuals["operating_income"])
    historical_margin = base_ebit / base_revenue if base_revenue else 0.0
    cash_tax_rate = assumption_map["cash_tax_rate"]["values"] if "cash_tax_rate" in assumption_map else tuple([float(actuals["cash_tax_rate"])] * horizon)
    revenue_growth = assumption_map["revenue_growth"]["values"] if "revenue_growth" in assumption_map else tuple([0.0] * horizon)
    ebit_margin = assumption_map["ebit_margin"]["values"] if "ebit_margin" in assumption_map else tuple([historical_margin] * horizon)
    da_pct = assumption_map["dep_amort_pct_revenue"]["values"] if "dep_amort_pct_revenue" in assumption_map else tuple([float(actuals.get("depreciation_amortization", 0.0)) / base_revenue] * horizon)
    capex_pct = assumption_map["capex_pct_revenue"]["values"] if "capex_pct_revenue" in assumption_map else tuple([float(actuals.get("capex", 0.0)) / base_revenue] * horizon)
    # The explicit assumption is the unbridged capex basis. The marker is already
    # included in actual capex, so add it only when that assumption overrides actuals.
    if "capex_pct_revenue" in assumption_map and actuals.get("content_investment_in_capex") is not None:
        if base_revenue <= 0:
            raise ModelValidationError("content investment requires positive base revenue")
        increment = float(actuals["content_investment_in_capex"]) / base_revenue
        capex_pct = tuple(value + increment for value in capex_pct)
    nwc_pct = assumption_map["nwc_pct_incremental_revenue"]["values"] if "nwc_pct_incremental_revenue" in assumption_map else tuple([0.0] * horizon)
    sbc_pct = assumption_map["sbc_pct_revenue"]["values"] if "sbc_pct_revenue" in assumption_map else tuple([float(actuals.get("sbc", 0.0)) / base_revenue] * horizon)
    dilution = assumption_map["share_dilution_pct"]["values"] if "share_dilution_pct" in assumption_map else tuple([0.0] * horizon)
    schedule_lines = (dependency_schedule or {}).get("lines", {})
    if sbc_addback is None:
        # Consistent production policy: treat stock-based compensation as a cash-equivalent
        # operating expense (no FCFF addback) and do not also apply a separate share-issuance
        # denominator roll-forward. Explicit callers may still opt into addback when they model
        # dated issuance/repurchase financing separately.
        sbc_addback = False
    if share_dilution_path is not None:
        dilution = tuple(share_dilution_path[:horizon] if len(share_dilution_path) >= horizon else list(share_dilution_path) + [share_dilution_path[-1]] * (horizon - len(share_dilution_path)))
    base_revenue_state = base_revenue
    previous_adjusted_revenue = base_revenue
    rows = []
    adjustments_audit = []
    for year_index in range(horizon):
        year = year_index + 1
        previous_base_revenue = base_revenue_state
        base_revenue_year = previous_base_revenue * (1.0 + revenue_growth[year_index])
        base_ebit_year = base_revenue_year * ebit_margin[year_index]
        adjustment_values = {name: float(values["values"][year_index]) for name, values in schedule_lines.items()}
        revenue_adjustment = 0.0
        ebit_adjustment = 0.0
        after_tax_adjustment = 0.0
        capex_adjustment = 0.0
        nwc_adjustment = 0.0
        da_adjustment = 0.0
        pre_tax_taxable_adjustment = 0.0
        for line, value in adjustment_values.items():
            metric = classify_metric(line)
            basis = tax_basis(line)
            if metric == "revenue":
                revenue_adjustment += value
            elif metric == "operating_expense":
                ebit_adjustment -= value
                pre_tax_taxable_adjustment += value * -1.0
            elif metric == "ebit":
                ebit_adjustment += value
                pre_tax_taxable_adjustment += value
            elif metric == "after_tax_income":
                # After-tax earnings sensitivities never enter pre-tax EBIT and are never taxed a second time.
                after_tax_adjustment += value
            elif metric == "capex":
                capex_adjustment += value
            elif metric == "working_capital_change":
                nwc_adjustment += value
            elif metric == "d_and_a":
                da_adjustment += value
            elif metric == "operating_margin":
                # Margin adjustment is in percentage points/fraction; convert via revenue.
                ebit_adjustment += base_revenue_year * value
                pre_tax_taxable_adjustment += base_revenue_year * value
            elif metric == "uncategorized":
                raise ModelValidationError(f"dependency adjustment uses uncategorized financial line: {line}")
            else:
                raise ModelValidationError(f"dependency adjustment cannot map metric class {metric} for line {line}")
            adjustments_audit.append(
                {
                    "year": year,
                    "financial_line": line,
                    "metric_class": metric,
                    "tax_basis": basis,
                    "value": value,
                    "treatment": "after_tax_no_second_tax" if basis == "after_tax" else "pre_tax_flow",
                }
            )
        # Flow revenue dependency adjustments do not permanently reset the base revenue level.
        # They affect EBIT at the forecast operating margin in their year and reverse as scheduled.
        revenue_margin_effect = revenue_adjustment * ebit_margin[year_index]
        ebit_adjustment += revenue_margin_effect
        pre_tax_taxable_adjustment += revenue_margin_effect
        adjusted_revenue = base_revenue_year + revenue_adjustment
        ebit = base_ebit_year + ebit_adjustment
        tax_rate = float(cash_tax_rate[year_index])
        cash_taxes = 0.0 if ebit < 0 and not recognize_loss_tax_benefit else ebit * tax_rate
        nopat = ebit - cash_taxes
        da = adjusted_revenue * float(da_pct[year_index]) + da_adjustment
        capex = adjusted_revenue * float(capex_pct[year_index]) + capex_adjustment
        nwc_change = (adjusted_revenue - previous_adjusted_revenue) * float(nwc_pct[year_index]) + nwc_adjustment
        sbc = adjusted_revenue * float(sbc_pct[year_index])
        sbc_addback_value = sbc if sbc_addback else 0.0
        fcff = nopat + da - capex - nwc_change + sbc_addback_value + after_tax_adjustment
        double_tax_violation = (
            1 if any(abs(value) > 1e-12 and classify_metric(name) == "after_tax_income" and txb == "pre_tax" for name, value in adjustment_values.items() for txb in [tax_basis(name)]) else 0
        )
        # The after-tax adjustment is separate from EBIT; verify it was never included in pre-tax taxable adjustment.
        if abs(pre_tax_taxable_adjustment - (ebit_adjustment)) > 1e-6 and after_tax_adjustment:
            double_tax_violation = 1
        rows.append(
            {
                "year": year,
                "revenue_growth": revenue_growth[year_index],
                "ebit_margin": ebit_margin[year_index],
                "previous_revenue": previous_base_revenue,
                "revenue": base_revenue_year,
                "revenue_adjustment": revenue_adjustment,
                "adjusted_revenue": adjusted_revenue,
                "base_ebit": base_ebit_year,
                "ebit_adjustment": ebit_adjustment,
                "ebit": ebit,
                "cash_tax_rate": tax_rate,
                "cash_taxes": cash_taxes,
                "nopat": nopat,
                "depreciation_amortization": da,
                "capex": capex,
                "nwc_change": nwc_change,
                "sbc": sbc,
                "sbc_addback": sbc_addback_value,
                "after_tax_earnings_adjustment": after_tax_adjustment,
                "fcff": fcff,
                "share_dilution_pct": dilution[year_index],
                "double_tax_guard_violation": double_tax_violation,
                "qualitative_dependency_count": len((dependency_schedule or {}).get("qualitative", [])),
            }
        )
        base_revenue_state = base_revenue_year
        previous_adjusted_revenue = adjusted_revenue
    checks = check_cash_taxes(rows)
    provenance_counts: dict[str, int] = {}
    for item in evaluated["accepted"]:
        provenance_counts[item["provenance"]] = provenance_counts.get(item["provenance"], 0) + 1
    return {
        "scenario": scenario,
        "horizon": horizon,
        "rows": rows,
        "assumptions": evaluated["accepted"],
        "assumption_rejections": evaluated["rejected"],
        "provenance_counts": provenance_counts,
        "dependency_adjustments": adjustments_audit,
        "qualitative_dependencies": (dependency_schedule or {}).get("qualitative", []),
        "break_even": (dependency_schedule or {}).get("break_even", []),
        "extrapolation_events": (dependency_schedule or {}).get("extrapolation_events", []),
        "empirical_model_usage": (dependency_schedule or {}).get("empirical_model_usage", []),
        "checks": checks,
        "sbc_treatment": {
            "policy": "sbc_as_expense_no_addback" if not sbc_addback else "explicit_sbc_addback_with_share_rollforward_required",
            "sbc_added_back_to_fcff": bool(sbc_addback),
            "share_dilution_input_present": any(value > 1e-6 for value in dilution),
            "share_dilution_applied_to_denominator": bool(sbc_addback),
            "share_dilution_path": list(dilution[:horizon]),
            "note": "SBC is treated as a cash-equivalent compensation expense unless caller explicitly models share issuance/repurchase timing and financing.",
        },
        "metric_safeguards": {
            "after_tax_adjustments_excluded_from_ebit": True,
            "pre_tax_dependency_adjustments_taxed_once": True,
            "double_tax_guard_violations": sum(row["double_tax_guard_violation"] for row in rows),
        },
    }


def validate_ai_forecast_proposal(
    proposal: dict,
    *,
    horizon: int,
    evidence_by_id: dict[str, dict],
) -> dict:
    """Validate AI-proposed forecast requirements and assumptions deterministically and label provenance."""
    if not isinstance(proposal, dict):
        return {"accepted": [], "rejected": [{"reason": "proposal_not_object"}], "warnings": [], "requirements": [], "missing_information": []}
    requirements = proposal.get("forecasting_requirements") if isinstance(proposal.get("forecasting_requirements"), list) else []
    missing_information = proposal.get("missing_information") if isinstance(proposal.get("missing_information"), list) else []
    scenario_differences = proposal.get("scenario_differences") if isinstance(proposal.get("scenario_differences"), dict) else {}
    evaluated = validate_assumption_bundle(proposal.get("assumptions", []), horizon=horizon, evidence_by_id=evidence_by_id)
    evidence_errors = []
    for assumption in evaluated["accepted"]:
        if assumption["provenance"] == "management_guidance":
            texts = [evidence_by_id[eid]["text"] for eid in assumption["evidence_ids"]]
            supported, reason = evidence_supports_claim(assumption["rationale"] or "management guidance claim", texts)
            if not supported:
                evaluated["warnings"].append(f"{assumption['assumption_id']}:management_guidance_rationale_weak_grounding:{reason}")
    return {
        "accepted": evaluated["accepted"],
        "rejected": evaluated["rejected"],
        "warnings": evaluated["warnings"] + evidence_errors,
        "requirements": [item for item in requirements if isinstance(item, dict)],
        "missing_information": [str(item) for item in missing_information if item],
        "scenario_differences": copy.deepcopy(scenario_differences),
        "provenance_counts": {
            provenance: sum(1 for item in evaluated["accepted"] if item["provenance"] == provenance) for provenance in sorted({item["provenance"] for item in evaluated["accepted"]})
        },
    }
