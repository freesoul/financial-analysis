"""Attribute XOM valuation differences to beta/WACC, terminal assumptions and residual forecast/method effects."""

from __future__ import annotations

import copy
import json
from pathlib import Path

from invest.valuation.engine import value_company

ROOT = Path(__file__).resolve().parents[2]
PRE_REPAIR = ROOT / "docs/audit/wp_a_dependency_results_v2_pre_repair.json"
REPAIRED = ROOT / "docs/audit/wp_a_dependency_results_v2.json"
CONSOLIDATED = ROOT / "docs/audit/consolidated_valuation_table.json"
OUTPUT = ROOT / "docs/audit/xom_cost_of_capital_attribution.json"


def _xom(path: Path) -> dict:
    payload = json.loads(path.read_text(encoding="utf-8"))
    results = payload["results"] if isinstance(payload, dict) else payload
    return next(row for row in results if row["ticker"].upper() == "XOM")


def _value(result: dict, cost_cap: dict, fixture: dict | None = None) -> float:
    evidence = {row["evidence_id"]: row for row in result.get("evidence", [])}
    valuation = value_company(
        result["valuation"]["profile"],
        cost_cap,
        base_assumptions=result["forecast"]["assumptions"],
        assumptions_fixture=fixture or result["forecast"]["assumptions_fixture"],
        valuation_assumptions_all={"scenarios": {"base": {"description": "Base", "generic_overlay": {}}}},
        evidence_by_id=evidence,
        peer_metrics=result.get("peer_metrics_for_engine") or {},
        ai_validation=result["forecast"]["ai_validation"],
        horizon=result["horizon_years"],
    )
    return float(valuation["base_value_per_share"])


def _audited_cost_cap(cost_cap: dict, audited: dict) -> dict:
    clone = copy.deepcopy(cost_cap)
    clone["wacc"] = float(audited["wacc"]) / 100.0
    clone["cost_of_equity"] = float(audited["coe"]) / 100.0
    clone["selected_beta"] = float(audited["beta"])
    clone["company_beta"] = float(audited["beta"])
    clone["company_beta_detail"] = {
        **(clone.get("company_beta_detail") or {}),
        "beta": float(audited["beta"]),
        "source": "previous audited bottom-up peer beta",
        "selection_basis": audited.get("beta_basis"),
    }
    return clone


def _audited_terminal_fixture(fixture: dict, audited: dict) -> dict:
    clone = copy.deepcopy(fixture)
    clone["terminal_growth"] = float(audited["terminal_growth"])
    clone["terminal_roi"] = float(audited["terminal_roi"])
    clone["terminal_margin"] = float(audited["terminal_margin"])
    return clone


def main() -> None:
    old = _xom(PRE_REPAIR)
    new = _xom(REPAIRED)
    audited = json.loads(CONSOLIDATED.read_text(encoding="utf-8"))["xom"]
    audited_value = float(audited["methods"][0][2])
    audited_cost = _audited_cost_cap(old["cost_of_capital"], audited)
    audited_terminal_old = _audited_terminal_fixture(old["forecast"]["assumptions_fixture"], audited)

    old_repro = _value(old, old["cost_of_capital"])
    old_at_audited_cost = _value(old, audited_cost)
    old_at_audited_cost_and_terminal = _value(old, audited_cost, audited_terminal_old)

    new_cc = new["cost_of_capital"]
    new_repro = _value(new, new_cc)
    new_at_audited_cost = _value(new, audited_cost)
    new_at_audited_cost_and_terminal = _value(new, audited_cost, _audited_terminal_fixture(new["forecast"]["assumptions_fixture"], audited))

    old_to_new = old_repro - audited_value
    old_cost_effect = old_repro - old_at_audited_cost
    old_terminal_effect = old_at_audited_cost - old_at_audited_cost_and_terminal
    old_residual_effect = old_at_audited_cost_and_terminal - audited_value

    repaired_vs_audited = new_repro - audited_value
    repaired_cost_effect = new_repro - new_at_audited_cost
    repaired_terminal_effect = new_at_audited_cost - new_at_audited_cost_and_terminal
    repaired_residual_effect = new_at_audited_cost_and_terminal - audited_value

    payload = {
        "method": "Sequential valuation-engine swaps holding other inputs constant; consolidated audited inputs are the base case.",
        "audited_reference": {
            "value_per_share": audited_value,
            "beta": audited["beta"],
            "beta_basis": audited["beta_basis"],
            "wacc": audited["wacc"],
            "coe": audited["coe"],
            "terminal_growth": audited["terminal_growth"],
            "terminal_roi": audited["terminal_roi"],
            "terminal_margin": audited["terminal_margin"],
            "terminal_value_share": audited["tv_share"],
        },
        "pre_repair_generic": {
            "value_per_share": old_repro,
            "beta_selected": old["cost_of_capital"].get("selected_beta"),
            "beta_raw": (old["cost_of_capital"].get("company_beta_detail") or {}).get("raw_beta"),
            "beta_source": (old["cost_of_capital"].get("company_beta_detail") or {}).get("source"),
            "wacc": old["cost_of_capital"].get("wacc"),
            "terminal_value_share": (old["valuation"].get("terminal_value_dependence") or {}).get("terminal_value_share"),
        },
        "pre_repair_vs_audited_bridge": {
            "total_difference": old_to_new,
            "cost_of_capital_beta_wacc_effect": old_cost_effect,
            "terminal_assumption_effect": old_terminal_effect,
            "forecast_method_residual": old_residual_effect,
            "components_sum_check": old_cost_effect + old_terminal_effect + old_residual_effect,
            "stages": {
                "pre_repair_generic_value": old_repro,
                "old_forecast_at_audited_cost_of_capital": old_at_audited_cost,
                "old_forecast_at_audited_cost_and_terminal": old_at_audited_cost_and_terminal,
                "audited_value": audited_value,
            },
            "interpretation": (
                "Nearly all of the pre-repair generic overvaluation versus the previous audited value came from the negative/unreliable selected company beta and collapsed WACC/terminal spread; "
                "terminal fixture differences and forecast/method residual were small."
            ),
        },
        "repaired_generic": {
            "value_per_share": new_repro,
            "beta_selected": new_cc.get("selected_beta"),
            "beta_raw": (new_cc.get("company_beta_detail") or {}).get("raw_beta"),
            "beta_reliability": (new_cc.get("company_beta_detail") or {}).get("reliability"),
            "beta_selection_basis": (new_cc.get("company_beta_detail") or {}).get("selection_basis"),
            "beta_uncertainty_range": new_cc.get("beta_uncertainty_range"),
            "wacc": new_cc.get("wacc"),
            "terminal_value_share": (new["valuation"].get("terminal_value_dependence") or {}).get("terminal_value_share"),
            "valuation_reliability": new.get("valuation_reliability"),
        },
        "repaired_vs_audited_bridge": {
            "total_difference": repaired_vs_audited,
            "cost_of_capital_beta_wacc_effect": repaired_cost_effect,
            "terminal_assumption_effect": repaired_terminal_effect,
            "forecast_method_residual": repaired_residual_effect,
            "components_sum_check": repaired_cost_effect + repaired_terminal_effect + repaired_residual_effect,
            "stages": {
                "repaired_generic_value": new_repro,
                "repaired_forecast_at_audited_cost_of_capital": new_at_audited_cost,
                "repaired_forecast_at_audited_cost_and_terminal": new_at_audited_cost_and_terminal,
                "audited_value": audited_value,
            },
            "interpretation": (
                "After robust beta estimation the repaired value is close to the previous audited value; the remaining difference is explained by the modestly higher repaired WACC, "
                "terminal assumptions and lower generic forecast/method residual."
            ),
        },
    }
    OUTPUT.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: payload[k] for k in ("pre_repair_vs_audited_bridge", "repaired_vs_audited_bridge")}, indent=2))


if __name__ == "__main__":
    main()
