"""Milestone 6 independent valuation report builder: real cases, methods, scenarios, freeze and cross-checks."""

from __future__ import annotations

import functools
import json
from datetime import UTC, datetime
from pathlib import Path

from ..artifacts import sha256_file
from ..errors import EvidenceError
from ..valuation.decision import (
    freeze_valuation,
)
from ..valuation.engine import value_company
from ..valuation.forecast_ai import build_valuation_evidence
from ..valuation.forecasting import dependency_adjustment_schedule
from ..valuation.inputs import build_cost_of_capital, build_profile
from ..valuation.methods import build_base_assumptions, build_frozen_valuation_payload, select_adjustment_lines

DEFAULT_VALUATION_AS_OF = datetime(2026, 12, 22, 15, 0, 0, tzinfo=UTC)
FORMULAS = {
    "FCFF": "FCFF = EBIT*(1-cash_tax_rate) + D&A - Capex - ΔNWC + SBC_addback(if dilution modeled) + after_tax_dependency_adjustment(no second tax)",
    "DCF": "EV = sum PV(FCFF_t) + PV(terminal_value); equity = EV + excess cash + non-operating assets - debt - leases - minorities - other claims; per share = equity / diluted shares",
    "residual_income": "RI_t=(ROE_t-COE)*BV_{t-1}; equity=BV0+PV(RI)+PV(terminal RI); justified P/B=(ROE-g)/(COE-g)",
    "reit": "NAV=sum(NOI/cap_rate)+cash+other assets-debt-leases-minorities; FFO=NI+D&A-gains; AFFO=FFO-recurring capex+adjustments",
    "WACC": "WACC=E/(D+E)*COE + D/(D+E)*Kd*(1-t); COE=rf + beta*ERP + country CRP(exposure-weighted)+premiums",
    "scenario": "M5.1 quarterly dependency deltas annualized over four quarters, then explicit duration/fade schedule; after-tax earnings never taxed again; alternative routes not double counted",
}
MODEL_IDENTIFIERS = {
    "valuation_engine": "m6-independent-valuation-v1",
    "template_library": "valuation-templates-v1",
    "forecast_engine": "deterministic-forecast-v1",
    "cost_of_capital": "transparent-wacc-v1",
    "external_check": "frozen-before-external-v1",
    "workbook": "minimal-xlsx-v1",
}


def _load_json(path: Path) -> dict:
    if not path.exists():
        raise EvidenceError(f"missing valuation fixture: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def _fixture_digests(fixtures: Path) -> dict:
    base = fixtures.parent / "real" / "valuation" if not (fixtures / "valuation").exists() else fixtures / "valuation"
    files = [
        base / "company_inputs.json",
        base / "valuation_assumptions.json",
        base / "cost_of_capital_data.json",
        base / "forecast_ai_snapshot.json",
        base / "evidence_extracts.json",
        base / "peer_metrics.json",
        base / "external_crosschecks.json",
        fixtures / "dependencies" / "research_evidence.json",
        fixtures / "dependencies" / "research_report.json",
        fixtures / "msft_10k_fy2026_excerpt.htm",
    ]
    return {str(path.relative_to(fixtures.parent)): sha256_file(path) for path in files if path.exists()}


def _valuation_dir(fixtures: Path) -> Path:
    return fixtures.parent / "real" / "valuation"


def _load_valuation_inputs(fixtures: Path) -> dict:
    base = _valuation_dir(fixtures)
    return {
        "company_inputs": _load_json(base / "company_inputs.json"),
        "assumptions": _load_json(base / "valuation_assumptions.json"),
        "cost_of_capital_data": _load_json(base / "cost_of_capital_data.json"),
        "forecast_snapshot": _load_json(base / "forecast_ai_snapshot.json"),
        "evidence_extracts": _load_json(base / "evidence_extracts.json"),
        "peer_metrics": _load_json(base / "peer_metrics.json"),
        "research_evidence": _load_json(fixtures / "dependencies" / "research_evidence.json"),
        "research_report": _load_json(fixtures / "dependencies" / "research_report.json"),
    }


def _dependency_provider(
    _company_id: str,
    scenario_name: str,
    horizon: int,
    *,
    research_report: dict,
    valuation_assumptions: dict,
    profile: dict,
    research_company_id: str,
) -> tuple[dict | None, dict]:
    """Translate M5.1 shared-scenario outputs into an explicit valuation schedule.

    This is fixture/dependency-graph integration, not generic valuation model routing: the provider
    uses explicit company metadata and profile currency translation only.
    """
    shared_map = {"bear": "GLOBAL_CONTRACTION", "bull": "GLOBAL_STRONGER_GROWTH"}
    shared = shared_map.get(scenario_name, scenario_name)
    supported = {
        "GLOBAL_CONTRACTION",
        "GLOBAL_STRONGER_GROWTH",
        "GLOBAL_INFLATION_SHOCK",
        "SUPPLY_DISRUPTION",
        "TARIFF_ESCALATION_PARTIAL_YEAR",
        "CHIP_CYCLE_DOWN",
    }
    if shared not in supported:
        return None, {"source": "no_shared_dependency_mapping"}
    company_view = research_report.get("companies", {}).get(research_company_id, {})
    impact = (company_view.get("scenario_impacts") or {}).get(shared)
    if not impact:
        return None, {"source": "scenario_not_in_m51_report", "shared_scenario": shared}
    lines = impact.get("financial_estimates") or {}
    chosen = select_adjustment_lines(lines)
    if not chosen:
        return None, {"source": "no_quantitative_dependency_adjustment", "shared_scenario": shared, "qualitative_count": len(impact.get("qualitative_impacts", []))}
    if all(abs(sum(float(row.get("delta", 0.0)) for row in data.get("periods", []))) <= 1e-12 for data in chosen.values()):
        return None, {"source": "zero_quantitative_dependency_adjustment", "shared_scenario": shared, "qualitative_count": len(impact.get("qualitative_impacts", []))}
    scenario_report = (research_report.get("scenarios") or {}).get(shared, {})
    sim = {
        "company_impacts": {
            research_company_id: {
                "financial_estimate_changes": {line: {"periods": data.get("periods", [])} for line, data in chosen.items()},
                "qualitative_dependencies": impact.get("qualitative_impacts", []),
            }
        },
        "break_even": impact.get("break_even", []),
        "extrapolation_events": scenario_report.get("extrapolation_events", []),
        "empirical_model_usage": scenario_report.get("empirical_model_usage", []),
    }
    schedule_duration = valuation_assumptions["dependency_scenario_schedule"][shared]
    schedule = dependency_adjustment_schedule(
        sim,
        research_company_id,
        horizon=horizon,
        duration_years=int(schedule_duration["duration_years"]),
        fade_years=int(schedule_duration["fade_years"]),
    )
    fx_rate = float(profile.get("reporting_to_valuation_rate") or 1.0)
    if abs(fx_rate - 1.0) > 1e-9:
        for line_data in schedule["lines"].values():
            for key in ("values", "low_values", "high_values"):
                line_data[key] = [value / fx_rate for value in line_data.get(key, [])]
            line_data["currency_conversion"] = f"{profile['reporting_currency']}_m / {fx_rate} = {profile['valuation_currency']}_m"
    schedule["source"] = "Milestone 5.1 shared scenario dependency report"
    schedule["shared_scenario"] = shared
    schedule["applied_lines"] = sorted(chosen)
    schedule["dropped_overlapping_lines"] = sorted(set(lines) - set(chosen))
    schedule["duration_years"] = int(schedule_duration["duration_years"])
    schedule["fade_years"] = int(schedule_duration["fade_years"])
    return schedule, {"source": "m51_dependency_schedule", "shared_scenario": shared, "applied_lines": sorted(chosen), "dropped_overlapping_lines": sorted(set(lines) - set(chosen))}


def _m51_view_for(cid: str, data: dict, company: dict) -> dict:
    research_cid = company.get("research_company_id") or cid
    return (data["research_report"].get("companies") or {}).get(research_cid, {})


def _compute_internal_valuations(
    fixtures: Path,
    as_of: datetime,
) -> dict:
    data = _load_valuation_inputs(fixtures)
    inputs = data["company_inputs"]
    assumptions_all = data["assumptions"]
    cap_data = data["cost_of_capital_data"]
    forecast_snapshot = data["forecast_snapshot"]
    evidence = build_valuation_evidence(
        inputs,
        research_evidence=data["research_evidence"].get("evidence", []),
        valuation_evidence=data["evidence_extracts"].get("evidence", []),
    )
    evidence_by_id = {record["evidence_id"]: record for record in evidence}
    horizon = int(assumptions_all.get("horizon_years", 5))
    order = list(inputs.get("company_order") or inputs["companies"].keys())
    results = {}
    for cid in order:
        company = inputs["companies"][cid]
        fallback = assumptions_all["companies"][cid]
        profile = build_profile(company, fallback, cap_data, company_id=cid)
        cost_cap = build_cost_of_capital(
            profile,
            cap_data,
            company_id=cid,
            exposures=assumptions_all["country_exposures"][cid],
            exposure_basis=assumptions_all["country_exposure_basis"],
            beta_data=cap_data["market_betas"]["companies"][cid],
        )
        snapshot_resp = (forecast_snapshot.get("responses") or {}).get(cid)
        base_assumptions, ai_validation = build_base_assumptions(fallback, snapshot_resp, horizon=horizon, evidence_by_id=evidence_by_id, profile=profile)
        research_cid = company.get("research_company_id") or cid

        provider = functools.partial(
            _dependency_provider,
            research_report=data["research_report"],
            valuation_assumptions=assumptions_all,
            profile=profile,
            research_company_id=research_cid,
        )

        valuation = value_company(
            profile,
            cost_cap,
            base_assumptions=base_assumptions,
            assumptions_fixture=fallback,
            valuation_assumptions_all=assumptions_all,
            evidence_by_id=evidence_by_id,
            peer_metrics=data["peer_metrics"],
            ai_validation=ai_validation,
            horizon=horizon,
            dependency_schedule_provider=provider,
        )
        # Attach 5.1 inherited exposures/empirical metadata for audit.
        m51_view = _m51_view_for(cid, data, company)
        valuation["milestone_5_1_integration"] = {
            "company_has_quantitative_dependencies": any((audit or {}).get("schedule") for audit in (valuation.get("scenario_audit") or {}).values()),
            "strongest_exposures": [
                {
                    "edge_id": e.get("edge_id"),
                    "factor_id": e.get("cause_id"),
                    "effect_node": e.get("effect_id"),
                    "method": e.get("estimation_method"),
                    "evidence_class": e.get("evidence_class"),
                    "sensitivity": e.get("sensitivity"),
                    "causal_status": e.get("causal_status"),
                    "evidence_ids": e.get("supporting_evidence_ids"),
                }
                for e in (m51_view.get("strongest_exposures") or [])[:8]
            ],
            "empirical_models": m51_view.get("empirical_models", []),
            "shared_upstream_relationships": [
                {"edge_id": e.get("edge_id"), "factor": e.get("cause_id"), "effect": e.get("effect_id"), "method": e.get("estimation_method"), "causal_status": e.get("causal_status")}
                for e in (m51_view.get("shared_upstream_relationships") or [])
            ],
            "scenario_audit": valuation.get("scenario_audit", {}),
        }
        valuation["cost_of_capital"] = cost_cap
        valuation["profile"] = profile
        valuation["inherited_evidence_ids"] = sorted({eid for edge in m51_view.get("strongest_exposures", []) for eid in edge.get("supporting_evidence_ids", [])})
        frozen_payload = build_frozen_valuation_payload(profile, valuation, as_of, include_refused_methods=True)
        valuation["frozen_valuation"] = freeze_valuation(frozen_payload, as_of=as_of)
        results[cid] = valuation
    return {
        "results": results,
        "evidence": evidence,
        "evidence_by_id": evidence_by_id,
        "inputs": inputs,
        "assumptions": assumptions_all,
        "cost_of_capital_data": cap_data,
        "forecast_snapshot": forecast_snapshot,
        "evidence_extracts": data["evidence_extracts"],
        "peer_metrics": data["peer_metrics"],
        "research_report": data["research_report"],
        "order": order,
    }


def _template_selection_for_company(registry, result: dict) -> dict:
    """Select templates from the result's economic archetype and verified available inputs."""
    archetype = str(result.get("archetype", "operating company"))
    normalized = archetype.lower()
    if "bank" in normalized:
        selection_archetype = "bank"
        available = ["book_value_common_equity", "shares", "cost_of_equity", "roe_path", "terminal_roe", "terminal_growth"]
    elif "reit" in normalized:
        selection_archetype = "equity REIT"
        available = ["property_segments", "cash", "other_assets", "total_debt", "leases", "minority_interest", "shares", "net_income", "depreciation_amortization"]
    elif "commodity" in normalized:
        selection_archetype = "commodity producer"
        available = ["forecast", "wacc", "terminal_growth", "claims", "shares_or_units"]
    elif "high-growth" in normalized or "high growth" in normalized:
        selection_archetype = "high-growth company"
        available = ["forecast", "wacc", "terminal_growth", "claims", "shares_or_units"]
    else:
        selection_archetype = "operating company"
        available = ["forecast", "wacc", "terminal_growth", "claims", "shares_or_units"]
    selection = registry.select({"archetype": selection_archetype, "available_inputs": available})
    used = sorted({method["template_id"] for method in result.get("methods", []) if method.get("applicable", True)})
    return {**selection, "templates_used": used, "explicit_rejection_notes": [{"template_id": item["template_id"], "reasons": item["reasons"]} for item in selection["rejected"]]}
