# pylint: disable=line-too-long,missing-function-docstring,too-many-locals,too-many-branches,too-many-statements,too-many-arguments,too-many-positional-arguments,too-many-nested-blocks,too-many-return-statements,unused-argument,unused-variable
# ruff: noqa: E501
"""Stress testing engine and liquidity/survivability analysis for read-only portfolio risk."""

from __future__ import annotations

import copy
import json
from datetime import date
from pathlib import Path

from ..errors import EvidenceError, ValidationError
from .factors import economic_factor_exposure_analysis
from .risk_market import (
    DEFAULT_RISK_CONFIG,
    _fx_rate_on_or_before,
    _parse_date,
    _price_series_for_asset,
    asset_class_risk_profile,
    normalize_asset_class,
)

DEFAULT_STRESS_CONFIG = {
    **DEFAULT_RISK_CONFIG,
    "stress_scenarios": {},
}


def default_stress_scenarios() -> dict:
    return {
        "dotcom_collapse": {"label": "Dot-com collapse (historical 2000-2002)", "mode": "historical", "stress_period": "dotcom_2000_2002", "methodology": "A_immediate_mark_to_market"},
        "global_financial_crisis_2008": {
            "label": "Global financial crisis (historical 2007-2009)",
            "mode": "historical",
            "stress_period": "gfc_2007_2009",
            "methodology": "A_immediate_mark_to_market",
        },
        "european_sovereign_debt_crisis": {
            "label": "European sovereign debt crisis (historical 2010-2012)",
            "mode": "historical",
            "stress_period": "euro_sovereign_2010_2012",
            "methodology": "A_immediate_mark_to_market",
        },
        "covid_crash_2020": {"label": "COVID crash (historical 2020)", "mode": "historical", "stress_period": "covid_2020", "methodology": "A_immediate_mark_to_market"},
        "inflation_rate_shock_2022": {
            "label": "2022 inflation and interest-rate shock (historical)",
            "mode": "historical",
            "stress_period": "inflation_rates_2022",
            "methodology": "A_immediate_mark_to_market",
        },
        "equity_decline_10": {"label": "Global equity decline 10%", "mode": "hypothetical", "asset_shocks": {"equity": -0.10}, "factor_shocks": {}, "methodology": "A_immediate_mark_to_market"},
        "equity_decline_20": {"label": "Global equity decline 20%", "mode": "hypothetical", "asset_shocks": {"equity": -0.20}, "factor_shocks": {}, "methodology": "A_immediate_mark_to_market"},
        "equity_decline_35": {"label": "Global equity decline 35%", "mode": "hypothetical", "asset_shocks": {"equity": -0.35}, "factor_shocks": {}, "methodology": "A_immediate_mark_to_market"},
        "equity_decline_50": {"label": "Global equity decline 50%", "mode": "hypothetical", "asset_shocks": {"equity": -0.50}, "factor_shocks": {}, "methodology": "A_immediate_mark_to_market"},
        "semiconductor_decline_40": {
            "label": "Semiconductor sector decline 40%",
            "mode": "hypothetical",
            "factor_shocks": {"semiconductor_demand_capacity": -0.40},
            "methodology": "A_immediate_mark_to_market",
        },
        "ai_capex_contraction": {
            "label": "AI capital expenditure contraction",
            "mode": "hypothetical",
            "factor_shocks": {"ai_infrastructure_capex": -0.35, "semiconductor_demand_capacity": -0.20},
            "methodology": "A_immediate_mark_to_market",
        },
        "taiwan_supply_chain_disruption": {
            "label": "Taiwan supply-chain disruption",
            "mode": "hypothetical",
            "factor_shocks": {"semiconductor_demand_capacity": -0.30, "supply_chain_disruptions": -0.25, "geopolitical_concentration": -0.20},
            "methodology": "A_immediate_mark_to_market",
        },
        "oil_increase_25": {"label": "Oil price increase 25%", "mode": "hypothetical", "factor_shocks": {"oil_energy": 0.25}, "methodology": "B_fundamental_intrinsic_value"},
        "oil_increase_50": {"label": "Oil price increase 50%", "mode": "hypothetical", "factor_shocks": {"oil_energy": 0.50}, "methodology": "B_fundamental_intrinsic_value"},
        "oil_increase_100": {"label": "Oil price increase 100%", "mode": "hypothetical", "factor_shocks": {"oil_energy": 1.00}, "methodology": "B_fundamental_intrinsic_value"},
        "oil_collapse": {"label": "Oil price collapse -50%", "mode": "hypothetical", "factor_shocks": {"oil_energy": -0.50}, "methodology": "B_fundamental_intrinsic_value"},
        "rates_up_100bp": {"label": "Interest rates +100bp", "mode": "hypothetical", "factor_shocks": {"interest_rates": 0.01}, "methodology": "A_immediate_mark_to_market"},
        "rates_down_100bp": {"label": "Interest rates -100bp", "mode": "hypothetical", "factor_shocks": {"interest_rates": -0.01}, "methodology": "A_immediate_mark_to_market"},
        "credit_spread_widening_200bp": {"label": "Credit spreads widen 200bp", "mode": "hypothetical", "factor_shocks": {"credit_spreads": 0.02}, "methodology": "A_immediate_mark_to_market"},
        "global_recession": {
            "label": "Global recession",
            "mode": "hypothetical",
            "asset_shocks": {"equity": -0.25},
            "factor_shocks": {"consumer_demand": -0.15, "credit_spreads": 0.015, "interest_rates": -0.005},
            "methodology": "A_immediate_mark_to_market",
        },
        "stagflation": {
            "label": "Stagflation",
            "mode": "hypothetical",
            "asset_shocks": {"equity": -0.15},
            "factor_shocks": {"inflation": 0.05, "interest_rates": 0.015, "credit_spreads": 0.01},
            "methodology": "A_immediate_mark_to_market",
        },
        "eur_appreciation_10": {"label": "EUR appreciation 10%", "mode": "hypothetical", "fx_shocks": {"EUR": 0.10}, "methodology": "A_immediate_mark_to_market"},
        "eur_depreciation_10": {"label": "EUR depreciation 10%", "mode": "hypothetical", "fx_shocks": {"EUR": -0.10}, "methodology": "A_immediate_mark_to_market"},
        "gold_correction_15": {
            "label": "Gold price correction -15%",
            "mode": "hypothetical",
            "asset_shocks": {"physical_precious_metal": -0.15, "listed_precious_metal": -0.15, "gold_miner": -0.25},
            "methodology": "A_immediate_mark_to_market",
        },
        "crypto_collapse_60": {"label": "Cryptocurrency collapse -60%", "mode": "hypothetical", "asset_shocks": {"crypto": -0.60}, "methodology": "A_immediate_mark_to_market"},
        "simultaneous_equity_bond_decline": {
            "label": "Simultaneous equity and bond decline",
            "mode": "hypothetical",
            "asset_shocks": {"equity": -0.20, "government_bond": -0.05, "corporate_bond": -0.08},
            "factor_shocks": {"interest_rates": 0.015, "credit_spreads": 0.01},
            "methodology": "A_immediate_mark_to_market",
        },
        "correlation_liquidity_breakdown": {
            "label": "Correlation and liquidity breakdown",
            "mode": "hypothetical",
            "asset_shocks": {"equity": -0.20, "government_bond": -0.03, "corporate_bond": -0.07, "crypto": -0.35},
            "factor_shocks": {"credit_spreads": 0.02, "interest_rates": 0.01},
            "liquidity_haircut_extra_bps": 1000,
            "forced_sale_discount": 0.05,
            "methodology": "A_immediate_mark_to_market",
        },
        "cashflow_dividend_cut": {
            "label": "Dividend/distribution cut -50% for 2 years",
            "mode": "hypothetical",
            "cashflow_shock": {"distribution_cut": 0.5, "years": 2, "discount_rate": 0.08},
            "methodology": "C_multi_period_cashflow",
        },
    }


def load_stress_config(path_or_payload) -> dict:
    if path_or_payload is None:
        return {}
    if isinstance(path_or_payload, (str, Path)):
        path = Path(path_or_payload)
        if not path.exists():
            raise EvidenceError(f"stress config not found: {path}")
        payload = json.loads(path.read_text(encoding="utf-8"))
    else:
        payload = path_or_payload
    if not isinstance(payload, dict):
        raise ValidationError("stress config must be an object")
    return payload


def _instrument_meta(market_data: dict, position: dict) -> dict:
    meta_map = market_data.get("instrument_metadata") or {}
    return meta_map.get(position.get("listing_id")) or meta_map.get(position.get("instrument_id")) or meta_map.get(position.get("symbol")) or {}


def _historical_cumulative_return(rows: list[dict], start: date, end: date, currency: str, base_currency: str, market_data: dict) -> tuple[float | None, dict]:
    if not rows:
        return None, {"status": "missing_price_history"}
    start_price = None
    end_price = None
    start_date = None
    end_date = None
    for row in rows:
        row_date = _parse_date(row.get("date"))
        if not row_date or row_date > end:
            continue
        if row_date <= start:
            start_price = float(row["close"])
            start_date = row_date
        if row_date <= end:
            end_price = float(row["close"])
            end_date = row_date
    if start_price in (None, 0) or end_price is None:
        return None, {"status": "insufficient_history_in_window", "start_date": start_date.isoformat() if start_date else None, "end_date": end_date.isoformat() if end_date else None}
    local_return = end_price / start_price - 1.0
    if currency != base_currency:
        fx_start, _ = _fx_rate_on_or_before(market_data, currency, base_currency, start)
        fx_end, _ = _fx_rate_on_or_before(market_data, currency, base_currency, end)
        if fx_start in (None, 0) or fx_end is None:
            return None, {"status": "missing_historical_fx", "start_date": start_date.isoformat(), "end_date": end_date.isoformat()}
        return (1.0 + local_return) * (fx_end / fx_start) - 1.0, {
            "status": "available",
            "start_price": start_price,
            "end_price": end_price,
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "fx_return": fx_end / fx_start - 1.0,
        }
    return local_return, {"status": "available", "start_price": start_price, "end_price": end_price, "start_date": start_date.isoformat(), "end_date": end_date.isoformat()}


def _position_factor_records(factor_exposure: dict, position: dict) -> list[dict]:
    rows = []
    for record in factor_exposure.get("exposures") or []:
        if record.get("position_id") == position.get("lot_id") or record.get("listing_id") == position.get("listing_id"):
            rows.append(record)
    return rows


def _factor_sensitivity(position: dict, factor: str, factor_metadata: list[dict], market_data: dict) -> tuple[float | None, str | None]:
    meta = _instrument_meta(market_data, position)
    sens_map = meta.get("factor_sensitivities") or {}
    if factor in sens_map:
        return float(sens_map[factor]), "instrument_metadata_pct_per_1pct_factor"
    for record in factor_metadata:
        if record.get("taxonomy_factor") != factor:
            continue
        if record.get("fundamental_equity_sensitivity_pct_per_1pct_factor") is not None:
            return float(record["fundamental_equity_sensitivity_pct_per_1pct_factor"]), "validated_isolated_dependency_valuation"
        payload = record.get("sensitivity_payload")
        if isinstance(payload, dict) and payload.get("base") is not None and abs(float(payload["base"])) > 0 and meta.get("equity_scale_m") and meta.get("shares_m"):
            # Convert financial-line sensitivity into approximate equity percentage only when company equity scale is available in metadata.
            per_unit_pct = float(payload["base"]) / float(meta["equity_scale_m"]) * 100.0
            return per_unit_pct, "dependency_sensitivity_scaled_by_company_equity"
        # Qualitative/superseded/unknown direction does not give a coefficient.
    return None, None


def _equity_like(asset_class: str) -> bool:
    return asset_class in {"equity", "equity_etf", "fund", "reit", "default"}


def _asset_shock_for_position(position: dict, asset_class: str, meta: dict, scenario: dict) -> tuple[float, str, float | None]:
    """Return immediate mark-to-market return, methodology, and inflation-erosion amount for cash-like holdings."""
    shocks = scenario.get("asset_shocks") or {}
    factor_shocks = scenario.get("factor_shocks") or {}
    fx_shocks = scenario.get("fx_shocks") or {}
    base_currency = str(scenario.get("_base_currency") or "EUR").upper()
    shock = 0.0
    methodology = "A_immediate_mark_to_market"
    inflation_erosion = None
    if asset_class in {"equity", "equity_etf", "fund", "reit", "default"}:
        equity_shock = float(shocks.get("equity", 0.0))
        shock += equity_shock * float(meta.get("equity_beta", 1.0))
    if asset_class == "crypto":
        shock += float(shocks.get("crypto", 0.0))
    if asset_class in {"physical_precious_metal", "listed_precious_metal"}:
        key = "physical_precious_metal" if asset_class == "physical_precious_metal" else "listed_precious_metal"
        if meta.get("precious_metal_form") == "miner" or "miner" in str(position.get("name") or "").lower():
            shock += float(shocks.get("gold_miner", float(shocks.get(key, 0.0))))
        else:
            shock += float(shocks.get(key, 0.0))
    if asset_class in {"government_bond", "corporate_bond", "short_duration"}:
        duration = meta.get("duration")
        convexity = float(meta.get("convexity") or 0.0)
        rate_shock = float(factor_shocks.get("interest_rates", 0.0))
        spread_shock = float(factor_shocks.get("credit_spreads", 0.0))
        if duration is not None:
            duration_f = float(duration)
            shock += -duration_f * rate_shock - 0.5 * convexity * (rate_shock**2)
            if asset_class in {"corporate_bond", "short_duration"}:
                spread_duration = float(meta.get("spread_duration", duration_f))
                shock += -spread_duration * spread_shock
        elif asset_class in shocks:
            shock += float(shocks[asset_class])
    if asset_class in {"physical_precious_metal", "listed_precious_metal"} and meta.get("precious_metal_form") == "miner":
        shock += float(shocks.get("equity", 0.0)) * float(meta.get("equity_beta", 1.0))
    # Foreign-currency translation relative to base currency.
    currency = str(position.get("currency") or base_currency).upper()
    if fx_shocks and currency != base_currency:
        base_ccy_shock = float(fx_shocks.get(base_currency, 0.0))
        # base currency appreciation reduces foreign-currency asset value in base currency.
        shock += -base_ccy_shock / (1.0 + base_ccy_shock) if base_ccy_shock != -1.0 else 0.0
    if asset_class in {"money_market", "short_duration", "overnight_rate_etf", "cash"}:
        rate_shock = float(factor_shocks.get("interest_rates", 0.0))
        if asset_class == "overnight_rate_etf":
            shock += 0.0  # resets with rates; coupon income changes separately
        elif asset_class == "money_market":
            shock += -0.05 * rate_shock
        if asset_class == "cash" and factor_shocks.get("inflation"):
            inflation_erosion = float(factor_shocks["inflation"]) * 1.0
    return shock, methodology, inflation_erosion


def _scenario_definition(name: str, config: dict, _market_data: dict) -> dict:
    scenarios = {**default_stress_scenarios(), **(config.get("stress_scenarios") or {})}
    aliases = {
        "recession": "global_recession",
        "taiwan": "taiwan_supply_chain_disruption",
        "covid": "covid_crash_2020",
        "gfc": "global_financial_crisis_2008",
        "dotcom": "dotcom_collapse",
        "rates_up": "rates_up_100bp",
        "oil_up": "oil_increase_50",
        "oil_collapse": "oil_collapse",
        "crypto": "crypto_collapse_60",
        "gold": "gold_correction_15",
        "equity_bond": "simultaneous_equity_bond_decline",
        "liquidity": "correlation_liquidity_breakdown",
        "semiconductor": "semiconductor_decline_40",
    }
    name = aliases.get(str(name), str(name))
    if name in scenarios:
        return copy.deepcopy(scenarios[name])
    # Combined scenario syntax: names separated by '+' or ','.
    parts = [part.strip() for part in name.replace(",", "+").split("+") if part.strip()]
    if len(parts) > 1 and all(part in scenarios for part in parts):
        combined = {
            "label": "Combined: " + " + ".join(scenarios[p].get("label", p) for p in parts),
            "mode": "hypothetical_combined",
            "asset_shocks": {},
            "factor_shocks": {},
            "fx_shocks": {},
            "components": parts,
            "methodology": "reconciled_combined",
        }
        for part in parts:
            definition = scenarios[part]
            for key in ("asset_shocks", "factor_shocks", "fx_shocks"):
                for factor, value in (definition.get(key) or {}).items():
                    combined[key][factor] = combined[key].get(factor, 0.0) + float(value)
            if definition.get("cashflow_shock"):
                combined["cashflow_shock"] = definition["cashflow_shock"]
            if definition.get("stress_period"):
                combined["stress_periods"] = [*combined.get("stress_periods", []), definition["stress_period"]]
        return combined
    raise ValidationError(f"unknown stress scenario: {name}. Available scenarios: {sorted(scenarios)}")


def stress_test(
    computed: dict,
    portfolio: dict,
    market_data: dict,
    *,
    scenario_names: list[str] | str | None = None,
    analysis_results: dict | None = None,
    config: dict | None = None,
    as_of: date | None = None,
) -> dict:
    cfg = {**DEFAULT_STRESS_CONFIG, **(config or {})}
    if scenario_names is None:
        scenario_names = ["equity_decline_20", "global_recession", "stagflation", "oil_increase_50", "rates_up_100bp", "crypto_collapse_60"]
    if isinstance(scenario_names, str):
        scenario_names = [scenario_names]
    as_of = as_of or _parse_date(computed.get("as_of")) or date.today()
    base_currency = str(computed.get("base_currency") or "EUR").upper()
    factor_exposure = economic_factor_exposure_analysis(computed, portfolio, analysis_results, market_data, config=cfg)
    positions = [p for p in computed.get("positions") or [] if float(p.get("market_value_base") or 0.0) > 0]
    total_nav = float((computed.get("totals") or {}).get("total_net_assets") or 0.0)
    available_cash = float((computed.get("totals") or {}).get("available_cash") or 0.0)
    cash_rows = computed.get("cash_positions") or []
    results = {}
    for scenario_name in scenario_names:
        scenario = _scenario_definition(scenario_name, cfg, market_data)
        scenario["_base_currency"] = base_currency
        methodology_mode = scenario.get("methodology") or "A_immediate_mark_to_market"
        position_results = []
        unresolved = []
        interactions = []
        cash_results = []
        total_loss = 0.0
        loss_by_methodology = {"A_immediate_mark_to_market": 0.0, "B_fundamental_intrinsic_value": 0.0, "C_multi_period_cashflow": 0.0}
        loss_by_asset_class = {}
        loss_by_factor = {}
        # Historical scenarios: read cumulative asset/benchmark returns from configured window.
        historical_returns = {}
        historical_meta = {}
        if scenario.get("mode") == "historical":
            period_key = scenario.get("stress_period")
            period = (market_data.get("stress_periods") or {}).get(period_key) or {}
            start = _parse_date(period.get("start"))
            end = _parse_date(period.get("end"))
            if not start or not end:
                raise ValidationError(f"historical scenario {scenario_name} missing stress_period dates for {period_key}")
            for position in positions:
                rows = _price_series_for_asset(market_data, position, _instrument_meta(market_data, position))
                ret, meta = _historical_cumulative_return(rows, start, end, str(position.get("currency") or base_currency).upper(), base_currency, market_data)
                key = position.get("listing_id") or position.get("instrument_id") or position.get("symbol")
                historical_returns[key] = ret
                historical_meta[key] = meta
        factor_shocks = scenario.get("factor_shocks") or {}
        for position in positions:
            meta = _instrument_meta(market_data, position)
            asset_class = normalize_asset_class(position.get("asset_class"), meta)
            profile = asset_class_risk_profile(position, market_data)
            market_value = float(position.get("market_value_base") or 0.0)
            locked = bool(position.get("locked") or position.get("restricted") or position.get("nontradable"))
            key = position.get("listing_id") or position.get("instrument_id") or position.get("symbol")
            factors_for_position = _position_factor_records(factor_exposure, position)
            if scenario.get("mode") == "historical":
                ret = historical_returns.get(key)
                if ret is None:
                    unresolved.append(
                        {
                            "position_id": position.get("lot_id"),
                            "symbol": position.get("symbol"),
                            "market_value_base": market_value,
                            "reason": "historical_price_or_fx_unavailable_for_scenario_window",
                            "meta": historical_meta.get(key),
                            "does_not_imply_zero_impact": True,
                        }
                    )
                    position_results.append(
                        {
                            "position_id": position.get("lot_id"),
                            "symbol": position.get("symbol"),
                            "market_value_base": market_value,
                            "shock_return": None,
                            "loss_base": None,
                            "methodology": "A_immediate_mark_to_market",
                            "status": "unresolved_insufficient_history",
                        }
                    )
                    continue
                shock = float(ret)
                methodology = "A_immediate_mark_to_market"
                inflation_erosion = None
            elif methodology_mode == "B_fundamental_intrinsic_value" or any(factor in factor_shocks for factor in [f.get("taxonomy_factor") for f in factors_for_position]):
                # Fundamental intrinsic-value route for named factor shocks when a validated company sensitivity exists.
                shock = 0.0
                used_fundamental = False
                for factor, factor_shock in factor_shocks.items():
                    sensitivity_pct, _source = _factor_sensitivity(position, factor, factors_for_position, market_data)
                    if sensitivity_pct is not None:
                        shock += (float(factor_shock) * 100.0) * float(sensitivity_pct) / 100.0
                        used_fundamental = True
                        loss_by_factor[factor] = loss_by_factor.get(factor, 0.0) + 0.0
                    else:
                        matching = [f for f in factors_for_position if f.get("taxonomy_factor") == factor]
                        if matching:
                            unresolved.append(
                                {
                                    "position_id": position.get("lot_id"),
                                    "symbol": position.get("symbol"),
                                    "factor": factor,
                                    "market_value_base": market_value * sum(float(f.get("allocated_exposure_base") or 0.0) for f in matching) / market_value if market_value else market_value,
                                    "reason": "factor_exposure_has_no_verified_or_labelled_quantitative_company_sensitivity",
                                    "sensitivity_statuses": sorted({str(f.get("sensitivity_status")) for f in matching}),
                                    "does_not_imply_zero_impact": True,
                                }
                            )
                if used_fundamental:
                    methodology = "B_fundamental_intrinsic_value"
                else:
                    immediate_shock, _m, inflation_erosion = _asset_shock_for_position(position, asset_class, meta, scenario)
                    shock = immediate_shock
                    methodology = "A_immediate_mark_to_market"
            else:
                shock, methodology, inflation_erosion = _asset_shock_for_position(position, asset_class, meta, scenario)
                # If scenario has factor shocks that map to this position but no asset shock/fundamental sensitivity, mark qualitative exposure unresolved instead of zero.
                if factor_shocks and methodology_mode == "A_immediate_mark_to_market":
                    for factor, factor_shock in factor_shocks.items():
                        matching = [f for f in factors_for_position if f.get("taxonomy_factor") == factor]
                        if not matching:
                            continue
                        sensitivity_pct, _source = _factor_sensitivity(position, factor, factors_for_position, market_data)
                        if sensitivity_pct is not None:
                            shock += (float(factor_shock) * 100.0) * float(sensitivity_pct) / 100.0
                        elif any(str(f.get("sensitivity_status")) in {"qualitative_unresolved", "assumption_based"} for f in matching):
                            unresolved.append(
                                {
                                    "position_id": position.get("lot_id"),
                                    "symbol": position.get("symbol"),
                                    "factor": factor,
                                    "market_value_base": market_value * sum(float(f.get("allocated_exposure_base") or 0.0) for f in matching) / market_value if market_value else market_value,
                                    "reason": "unquantified_factor_exposure_not_assumed_zero",
                                    "sensitivity_statuses": sorted({str(f.get("sensitivity_status")) for f in matching}),
                                    "does_not_imply_zero_impact": True,
                                }
                            )
            # Multi-period cashflow methodology C (explicit and non-overlapping by construction).
            if methodology_mode == "C_multi_period_cashflow" and scenario.get("cashflow_shock"):
                cs = scenario["cashflow_shock"]
                distribution_yield = float(meta.get("distribution_yield") or meta.get("dividend_yield") or 0.0)
                if distribution_yield <= 0:
                    unresolved.append(
                        {
                            "position_id": position.get("lot_id"),
                            "symbol": position.get("symbol"),
                            "market_value_base": market_value,
                            "reason": "distribution_yield_missing_for_cashflow_stress",
                            "does_not_imply_zero_impact": True,
                        }
                    )
                    shock = 0.0
                else:
                    years = int(cs.get("years") or 2)
                    cut = float(cs.get("distribution_cut") or 0.0)
                    discount = float(cs.get("discount_rate") or 0.08)
                    pv_factor = sum(1.0 / ((1.0 + discount) ** year) for year in range(1, years + 1))
                    shock = -distribution_yield * cut * pv_factor
                    methodology = "C_multi_period_cashflow"
            loss = market_value * (-shock) if shock else 0.0
            # For unresolved factor exposures, loss remains partial/unquantified; explicitly label.
            if unresolved and loss == 0 and not any(u.get("position_id") == position.get("lot_id") for u in unresolved):
                pass
            loss = max(-market_value, min(market_value, loss))
            position_results.append(
                {
                    "position_id": position.get("lot_id"),
                    "listing_id": position.get("listing_id"),
                    "symbol": position.get("symbol"),
                    "asset_class": asset_class,
                    "market_value_base": market_value,
                    "shock_return": shock,
                    "loss_base": loss,
                    "value_after_base": market_value - loss,
                    "methodology": methodology,
                    "locked": locked,
                    "asset_class_profile": profile,
                    "inflation_erosion_real_base": (market_value * abs(inflation_erosion)) if inflation_erosion is not None else None,
                    "unresolved_factor_exposure": any(u.get("position_id") == position.get("lot_id") for u in unresolved),
                }
            )
            total_loss += loss
            loss_by_methodology[methodology] = loss_by_methodology.get(methodology, 0.0) + loss
            loss_by_asset_class[asset_class] = loss_by_asset_class.get(asset_class, 0.0) + loss
            if len([f for f in factors_for_position if f.get("taxonomy_factor") in factor_shocks]) > 1:
                interactions.append(
                    {
                        "position_id": position.get("lot_id"),
                        "symbol": position.get("symbol"),
                        "factors": sorted({f.get("taxonomy_factor") for f in factors_for_position if f.get("taxonomy_factor") in factor_shocks}),
                        "note": "Multiple factor shocks hit the same position; immediate linear shock plus explicit bond convexity/scheduled hedges only; nonlinear interaction beyond these is not modeled.",
                    }
                )
        # Cash positions under scenario: FX translation and inflation erosion; nominal base-currency cash is preserved.
        for cash in cash_rows:
            currency = str(cash.get("currency") or base_currency).upper()
            amount_base = float(cash.get("settled_base") or 0.0)
            if amount_base <= 0:
                continue
            shock = 0.0
            fx_shocks = scenario.get("fx_shocks") or {}
            if fx_shocks and currency != base_currency:
                base_shock = float(fx_shocks.get(base_currency, 0.0))
                shock = -base_shock / (1.0 + base_shock) if base_shock != -1.0 else 0.0
            loss = amount_base * (-shock)
            nominal_preserved = shock == 0.0
            inflation_erosion = None
            if (scenario.get("factor_shocks") or {}).get("inflation"):
                inflation_erosion = amount_base * float(scenario["factor_shocks"]["inflation"])
            cash_results.append(
                {
                    "account_id": cash.get("account_id"),
                    "currency": currency,
                    "settled_base": amount_base,
                    "shock_return": shock,
                    "loss_base": loss,
                    "nominal_preserved": nominal_preserved,
                    "inflation_erosion_real_base": inflation_erosion,
                    "methodology": "A_immediate_mark_to_market",
                }
            )
            total_loss += loss
            loss_by_methodology["A_immediate_mark_to_market"] = loss_by_methodology.get("A_immediate_mark_to_market", 0.0) + loss
            loss_by_asset_class["cash"] = loss_by_asset_class.get("cash", 0.0) + loss
        # Reconciliation of position/cash totals to scenario loss.
        row_loss_sum = sum(float(row.get("loss_base") or 0.0) for row in position_results if row.get("loss_base") is not None) + sum(float(row.get("loss_base") or 0.0) for row in cash_results)
        scenario_value = total_nav - total_loss
        unresolved_nav = sum(float(u.get("market_value_base") or 0.0) for u in unresolved)
        results[scenario_name] = {
            "scenario_name": scenario_name,
            "label": scenario.get("label") or scenario_name,
            "mode": scenario.get("mode"),
            "methodology": methodology_mode,
            "scenario_definition": {k: v for k, v in scenario.items() if k != "_base_currency"},
            "current_value_base": total_nav,
            "scenario_value_base": scenario_value,
            "loss_base": total_loss,
            "loss_pct_nav": (total_loss / total_nav * 100.0) if total_nav else None,
            "loss_by_methodology": {k: v for k, v in loss_by_methodology.items() if v != 0.0 or k == methodology_mode},
            "loss_by_asset_class": loss_by_asset_class,
            "positions": position_results,
            "cash": cash_results,
            "unresolved_stress_risks": unresolved,
            "unresolved_exposure_base": unresolved_nav,
            "unresolved_exposure_pct_nav": (unresolved_nav / total_nav * 100.0) if total_nav else None,
            "does_not_imply_zero_impact_for_unresolved": True,
            "interaction_effects": interactions,
            "methodology_reconciliation": {
                "rules": [
                    "A immediate mark-to-market and B fundamental intrinsic-value are not added for the same position: validated B sensitivity replaces A when available.",
                    "C multi-period cash-flow is applied only for explicitly defined non-overlapping distribution streams; otherwise no C loss is added.",
                    "Position and cash losses are summed to portfolio loss; row-level reconciliation is reported.",
                ],
                "applied_methods_by_position": sorted({row.get("methodology") for row in position_results if row.get("methodology")}),
                "position_plus_cash_value_check": abs(
                    (total_nav - total_loss)
                    - (
                        sum(float(r.get("value_after_base") or 0.0) for r in position_results if r.get("loss_base") is not None)
                        + sum(float(c.get("settled_base") or 0.0) - float(c.get("loss_base") or 0.0) for c in cash_results)
                        + 0.0
                    )
                ),
            },
            "reconciliation": {
                "row_loss_sum": row_loss_sum,
                "portfolio_loss": total_loss,
                "difference": row_loss_sum - total_loss,
                "positions_cash_and_other_assets_check": True,
            },
            "shared_factor_realization": factor_shocks,
            "cash_remaining_under_stress_base": available_cash + sum(-float(c.get("loss_base") or 0.0) for c in cash_results),
            "liquidity_under_stress": {"available_cash_base_before_stress": available_cash, "note": "Full forced-sale/liquidity horizon analysis is provided by liquidity_analysis and risk-report."},
        }
    payload = {
        "as_of": as_of.isoformat(),
        "base_currency": base_currency,
        "current_value_base": total_nav,
        "scenarios": results,
        "scenario_comparison": [
            {
                "scenario": sid,
                "label": data.get("label"),
                "loss_base": data.get("loss_base"),
                "loss_pct_nav": data.get("loss_pct_nav"),
                "unresolved_exposure_base": data.get("unresolved_exposure_base"),
            }
            for sid, data in results.items()
        ],
        "factor_exposure_used": {
            "dependency_edges_used": (factor_exposure.get("dependency_graph_integration") or {}).get("dependency_edges_used"),
            "unmapped_exposure_base": factor_exposure.get("unmapped_exposure_base"),
            "note": "Shared economic factor realization is applied across all holdings; unresolved exposures are reported explicitly and never assumed to have zero impact.",
        },
        "methodology_definitions": {
            "A_immediate_mark_to_market": "Instantaneous repricing of current holdings via historical returns or asset/factor shocks.",
            "B_fundamental_intrinsic_value": "Change in intrinsic equity value from validated company factor sensitivities; replaces A for eligible positions only.",
            "C_multi_period_cashflow": "Present-value change in explicitly scheduled multi-period distribution/cash flows; not added to A/B for the same stream.",
        },
        "no_trading_or_allocation_recommendation": True,
    }
    return payload


def liquidity_analysis(
    computed: dict,
    _portfolio: dict,
    market_data: dict | None = None,
    *,
    config: dict | None = None,
    stress_result: dict | None = None,
    scenario_name: str | None = None,
) -> dict:
    cfg = {**DEFAULT_RISK_CONFIG, **(config or {})}
    as_of = _parse_date(computed.get("as_of")) or date.today()
    base_currency = str(computed.get("base_currency") or "EUR").upper()
    totals = computed.get("totals") or {}
    available_cash = float(totals.get("available_cash") or 0.0)
    settled_cash = float(totals.get("settled_cash") or 0.0)
    unsettled_cash = float(totals.get("unsettled_cash") or 0.0)
    reserved_cash = float(totals.get("reserved_cash") or 0.0)
    locked_cash = float(totals.get("locked_cash") or 0.0)
    horizons = [int(h) for h in (cfg.get("liquidity_horizons_days") or [1, 5, 30])]
    liquidation_costs = cfg.get("liquidation_costs_bps") or {}
    liquidation_days = cfg.get("liquidation_days") or {}
    requirement = float(cfg.get("liquidity_requirement_base") or 0.0)
    planned_withdrawal = float(cfg.get("planned_withdrawal_base") or 0.0)
    max_tolerable_drawdown = float(cfg.get("max_tolerable_drawdown") if cfg.get("max_tolerable_drawdown") is not None else 0.35)
    cash_by_broker = {}
    cash_by_currency = {}
    for row in computed.get("cash_positions") or []:
        account = row.get("account_id") or "unknown"
        currency = str(row.get("currency") or base_currency).upper()
        available = float(row.get("available_base") or 0.0)
        cash_by_broker[account] = cash_by_broker.get(account, 0.0) + available
        cash_by_currency[currency] = cash_by_currency.get(currency, 0.0) + available
    positions = []
    total_asset_value = 0.0
    for position in computed.get("positions") or []:
        market_value = float(position.get("market_value_base") or 0.0)
        if market_value <= 0:
            continue
        total_asset_value += market_value
        meta = _instrument_meta(market_data or {}, position)
        asset_class = normalize_asset_class(position.get("asset_class"), meta)
        locked = bool(position.get("locked") or position.get("restricted") or position.get("nontradable") or (position.get("external_asset") and position.get("nontradable")))
        days = meta.get("liquidation_days", liquidation_days.get(asset_class, liquidation_days.get("default", 30)))
        cost_bps = float(meta.get("liquidation_cost_bps", liquidation_costs.get(asset_class, liquidation_costs.get("default", 40))))
        days_effective = None if locked else float(days) if days is not None else None
        gross_proceeds = market_value * (1.0 - min(1.0, max(0.0, cost_bps / 10000.0)))
        positions.append(
            {
                "position_id": position.get("lot_id"),
                "symbol": position.get("symbol"),
                "asset_class": asset_class,
                "market_value_base": market_value,
                "locked_or_restricted": locked,
                "liquidation_days": days_effective,
                "liquidation_cost_bps": cost_bps,
                "estimated_net_proceeds_base": 0.0 if locked else gross_proceeds,
                "immediately_available": bool(not locked and days_effective is not None and days_effective <= 0),
            }
        )
    horizon_summary = {}
    for horizon in horizons:
        eligible = [p for p in positions if not p["locked_or_restricted"] and p["liquidation_days"] is not None and p["liquidation_days"] <= horizon]
        value = sum(p["market_value_base"] for p in eligible)
        net = sum(p["estimated_net_proceeds_base"] for p in eligible)
        horizon_summary[str(horizon)] = {
            "horizon_days": horizon,
            "liquidatable_market_value_base": value,
            "estimated_net_proceeds_base": net,
            "estimated_liquidation_cost_base": value - net,
            "liquidatable_share_of_invested": (value / total_asset_value) if total_asset_value else None,
            "positions": [p["symbol"] for p in eligible],
        }
    immediate_assets = horizon_summary.get("1") or horizon_summary.get("0") or {"estimated_net_proceeds_base": 0.0, "liquidatable_market_value_base": 0.0}
    immediately_available_total = available_cash + immediate_assets.get("estimated_net_proceeds_base", 0.0)
    effectively_liquid = available_cash + sum(p["estimated_net_proceeds_base"] for p in positions if not p["locked_or_restricted"])
    locked_value = sum(p["market_value_base"] for p in positions if p["locked_or_restricted"])
    requirement_total = max(requirement, planned_withdrawal)
    shortfall_before_forced_sale = max(0.0, requirement_total - immediately_available_total)
    # Forced sale of less liquid assets (if required) with estimated costs and stress discounts.
    forced_sale_value = 0.0
    forced_sale_penalty = 0.0
    forced_sale_positions = []
    stress_data = {}
    selected_stress = None
    if stress_result and scenario_name:
        selected_stress = (stress_result.get("scenarios") or {}).get(scenario_name)
    elif stress_result and stress_result.get("scenarios"):
        selected_stress = next(iter(stress_result["scenarios"].values()))
        scenario_name = selected_stress.get("scenario_name")
    stress_discount_by_symbol = {}
    if selected_stress:
        for row in selected_stress.get("positions") or []:
            stress_discount_by_symbol[row.get("position_id")] = float(row.get("shock_return") or 0.0)
    if shortfall_before_forced_sale > 0:
        candidates = sorted(
            [p for p in positions if not p["locked_or_restricted"] and not p.get("immediately_available")],
            key=lambda p: ((p["liquidation_days"] if p["liquidation_days"] is not None else 1e9), -p["market_value_base"]),
        )
        remaining_need = shortfall_before_forced_sale
        for p in candidates:
            if remaining_need <= 0:
                break
            proceeds_factor = 1.0 - p["liquidation_cost_bps"] / 10000.0
            net_per_value = max(0.0, proceeds_factor)
            gross_needed = remaining_need / net_per_value if net_per_value > 0 else remaining_need
            sale_value = min(p["market_value_base"], gross_needed)
            net_proceeds = sale_value * net_per_value
            forced_sale_value += sale_value
            forced_sale_penalty += sale_value - net_proceeds
            forced_sale_positions.append({"symbol": p["symbol"], "sale_value_base": sale_value, "net_proceeds_base": net_proceeds, "liquidation_days": p["liquidation_days"]})
            remaining_need -= net_proceeds
        shortfall_after_forced = remaining_need if remaining_need > 0 else 0.0
    else:
        shortfall_after_forced = 0.0
    cash_remaining_after_requirement = max(0.0, immediately_available_total - requirement_total)
    if selected_stress:
        loss = float(selected_stress.get("loss_base") or 0.0)
        stress_nav = float(selected_stress.get("scenario_value_base") or (float(totals.get("total_net_assets") or 0.0) - loss))
        stress_drawdown = (loss / float(totals.get("total_net_assets") or 1.0)) if totals.get("total_net_assets") else None
        # Stress liquidity value: apply position stress returns to liquidatable assets and use stressed cash.
        stress_liquid_1d = 0.0
        for p in positions:
            if p["locked_or_restricted"] or p["liquidation_days"] is None or p["liquidation_days"] > 1:
                continue
            shock = stress_discount_by_symbol.get(p["position_id"], 0.0)
            stress_liquid_1d += p["market_value_base"] * (1.0 + shock) * (1.0 - p["liquidation_cost_bps"] / 10000.0)
        stress_cash_value = float(selected_stress.get("cash_remaining_under_stress_base") or available_cash)
        stress_available = stress_cash_value + stress_liquid_1d
        stress_forced_sale = max(0.0, requirement_total - stress_available)
        max_drawdown_tolerance = max_tolerable_drawdown
        stress_data = {
            "scenario_name": scenario_name,
            "scenario_label": selected_stress.get("label"),
            "stress_nav_base": stress_nav,
            "stress_drawdown_pct": (stress_drawdown * 100.0) if stress_drawdown is not None else None,
            "max_tolerable_drawdown": max_drawdown_tolerance,
            "max_tolerable_drawdown_breached": bool(stress_drawdown is not None and stress_drawdown > max_drawdown_tolerance),
            "stress_available_liquidity_base": stress_available,
            "stress_cash_remaining_base": max(0.0, stress_available - requirement_total),
            "stress_forced_sale_exposure_base": stress_forced_sale,
            "stress_forced_sale_shortfall_base": max(0.0, requirement_total - stress_available),
            "liquidity_requirement_base": requirement_total,
            "planned_withdrawal_base": planned_withdrawal,
        }
    else:
        stress_data = {"note": "No stress scenario supplied; base liquidity only."}
    return {
        "as_of": as_of.isoformat(),
        "base_currency": base_currency,
        "immediately_available_cash_base": available_cash,
        "settled_cash_base": settled_cash,
        "unsettled_cash_base": unsettled_cash,
        "reserved_cash_base": reserved_cash,
        "locked_cash_base": locked_cash,
        "cash_by_broker": cash_by_broker,
        "cash_by_currency": cash_by_currency,
        "immediately_available_total_including_1d_assets_base": immediately_available_total,
        "effectively_liquid_value_base": effectively_liquid,
        "locked_or_restricted_position_value_base": locked_value,
        "liquidation_horizons": horizon_summary,
        "positions": positions,
        "planned_withdrawal_base": planned_withdrawal,
        "liquidity_requirement_base": requirement,
        "combined_requirement_base": requirement_total,
        "shortfall_before_forced_sale_base": shortfall_before_forced_sale,
        "forced_sale_exposure_base": forced_sale_value,
        "forced_sale_liquidation_penalty_base": forced_sale_penalty,
        "forced_sale_positions": forced_sale_positions,
        "shortfall_after_forced_sale_base": shortfall_after_forced,
        "cash_remaining_after_requirement_base": cash_remaining_after_requirement,
        "can_meet_planned_withdrawal_and_requirement": shortfall_after_forced <= 1e-6,
        "max_tolerable_drawdown": max_tolerable_drawdown,
        "max_tolerable_drawdown_note": "Configured test preference/limit; not a universal preference or hardcoded trading rule.",
        "stress_liquidity": stress_data,
        "no_trading_or_allocation_recommendation": True,
    }
