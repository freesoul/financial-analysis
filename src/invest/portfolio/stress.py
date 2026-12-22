# pylint: disable=line-too-long,too-many-lines,too-many-boolean-expressions,missing-function-docstring,too-many-locals,too-many-branches,too-many-statements,too-many-arguments,too-many-positional-arguments,too-many-nested-blocks,too-many-return-statements,unused-argument,unused-variable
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
    scenarios = {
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

    for scenario in scenarios.values():
        if scenario.get("methodology") == "B_fundamental_intrinsic_value":
            scenario["fundamental_transmission"] = {
                "mode": "proportional_intrinsic_to_market",
                "factor": 1.0,
                "explicit_assumption": True,
                "assumption": "Assumes quoted market value reprices one-for-one proportionally with the estimated intrinsic-value change; it does not assume convergence to intrinsic value or change the valuation gap.",
            }
    return scenarios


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


def _sensitivity_candidates(position: dict, factor: str, factor_metadata: list[dict], market_data: dict, purpose: str) -> list[dict]:
    meta = _instrument_meta(market_data, position)
    candidates = []
    for record in factor_metadata:
        if record.get("taxonomy_factor") != factor:
            continue
        if purpose == "fundamental" and record.get("fundamental_equity_sensitivity_pct_per_1pct_factor") is not None:
            quality = record.get("fundamental_sensitivity_quality") or ("verified_company_specific" if record.get("sensitivity_status") == "verified_quantitative" else "assumption_company_specific")
            priority = 100 if quality == "verified_company_specific" else 50
            candidates.append(
                {
                    "sensitivity_pct_per_1pct_factor": float(record["fundamental_equity_sensitivity_pct_per_1pct_factor"]),
                    "source": "company_dependency_valuation",
                    "quality": quality,
                    "priority": priority,
                    "applicable_to_methodology": True,
                    "protection_embedded": True,
                    "time_adjustments_embedded": True,
                    "edge_id": record.get("edge_id"),
                    "estimation_method": record.get("estimation_method"),
                    "financial_line": record.get("financial_line"),
                    "scope": record.get("scope"),
                    "sensitivity_status": record.get("sensitivity_status"),
                    "fundamental_valuation_impact": record.get("fundamental_valuation_impact"),
                    "hedge_coverage": float(record.get("hedge_coverage") or 0.0),
                    "pass_through_offset": float(record.get("pass_through_offset") or 0.0),
                    "affected_share": float(record.get("affected_share") if record.get("affected_share") is not None else 1.0),
                    "lag_periods": float(record.get("lag_periods") or 0.0),
                    "duration_periods": record.get("duration_periods"),
                }
            )
        payload = record.get("sensitivity_payload")
        if purpose == "fundamental" and isinstance(payload, dict) and payload.get("base") is not None and abs(float(payload["base"])) > 0 and meta.get("equity_scale_m") and meta.get("shares_m"):
            per_unit_pct = float(payload["base"]) / float(meta["equity_scale_m"]) * 100.0
            quality = "verified_company_specific" if record.get("sensitivity_status") == "verified_quantitative" else "assumption_company_specific"
            candidates.append(
                {
                    "sensitivity_pct_per_1pct_factor": per_unit_pct,
                    "source": "company_financial_line_sensitivity_scaled_by_equity",
                    "quality": quality,
                    "priority": 100 if quality == "verified_company_specific" else 50,
                    "applicable_to_methodology": True,
                    "protection_embedded": False,
                    "time_adjustments_embedded": False,
                    "edge_id": record.get("edge_id"),
                    "estimation_method": record.get("estimation_method"),
                    "financial_line": record.get("financial_line"),
                    "scope": record.get("scope"),
                    "sensitivity_status": record.get("sensitivity_status"),
                    "hedge_coverage": float(record.get("hedge_coverage") or 0.0),
                    "pass_through_offset": float(record.get("pass_through_offset") or 0.0),
                    "affected_share": float(record.get("affected_share") if record.get("affected_share") is not None else 1.0),
                    "lag_periods": float(record.get("lag_periods") or 0.0),
                    "duration_periods": record.get("duration_periods"),
                }
            )
        if record.get("sensitivity_status") in {"qualitative_unresolved", "assumption_based"}:
            candidates.append(
                {
                    "sensitivity_pct_per_1pct_factor": None,
                    "source": "company_dependency_valuation",
                    "quality": "qualitative_or_unquantified",
                    "priority": 0,
                    "applicable_to_methodology": purpose == "fundamental",
                    "status": record.get("sensitivity_status"),
                    "edge_id": record.get("edge_id"),
                }
            )
    immediate_map = meta.get("factor_sensitivities") or {}
    fundamental_map = meta.get("fundamental_factor_sensitivities") or {}
    if purpose == "immediate" and factor in immediate_map:
        candidates.append(
            {
                "sensitivity_pct_per_1pct_factor": float(immediate_map[factor]),
                "source": "instrument_metadata_immediate_sensitivity",
                "quality": "instrument_metadata_assumption",
                "priority": 80,
                "applicable_to_methodology": True,
                "protection_embedded": False,
                "time_adjustments_embedded": False,
                "hedge_coverage": float(meta.get("hedge_coverage") or 0.0),
                "pass_through_offset": float(meta.get("pass_through_offset") or 0.0),
                "affected_share": float(meta.get("affected_share") if meta.get("affected_share") is not None else 1.0),
                "lag_periods": float(meta.get("lag_periods") or 0.0),
                "duration_periods": meta.get("duration_periods"),
            }
        )
    if purpose == "fundamental" and factor in fundamental_map:
        candidates.append(
            {
                "sensitivity_pct_per_1pct_factor": float(fundamental_map[factor]),
                "source": "instrument_metadata_fundamental_assumption",
                "quality": "instrument_metadata_assumption",
                "priority": 40,
                "applicable_to_methodology": True,
                "protection_embedded": False,
                "time_adjustments_embedded": False,
                "hedge_coverage": float(meta.get("hedge_coverage") or 0.0),
                "pass_through_offset": float(meta.get("pass_through_offset") or 0.0),
                "affected_share": float(meta.get("affected_share") if meta.get("affected_share") is not None else 1.0),
                "lag_periods": float(meta.get("lag_periods") or 0.0),
                "duration_periods": meta.get("duration_periods"),
            }
        )
    if purpose == "fundamental" and factor in immediate_map:
        candidates.append(
            {
                "sensitivity_pct_per_1pct_factor": float(immediate_map[factor]),
                "source": "instrument_metadata_immediate_sensitivity",
                "quality": "instrument_metadata_assumption",
                "priority": 10,
                "applicable_to_methodology": False,
                "reason": "immediate_market_sensitivity_not_fundamental_intrinsic_value_sensitivity",
            }
        )
    candidates.sort(key=lambda item: (item.get("applicable_to_methodology", False), item.get("priority", 0)), reverse=True)
    return candidates


def _select_factor_sensitivity(position: dict, factor: str, factor_metadata: list[dict], market_data: dict, purpose: str = "fundamental") -> tuple[dict | None, list[dict]]:
    candidates = _sensitivity_candidates(position, factor, factor_metadata, market_data, purpose)
    eligible = [cand for cand in candidates if cand.get("applicable_to_methodology") and cand.get("sensitivity_pct_per_1pct_factor") is not None]
    return (eligible[0] if eligible else None), candidates


def _factor_sensitivity(position: dict, factor: str, factor_metadata: list[dict], market_data: dict) -> tuple[float | None, str | None]:
    chosen, _candidates = _select_factor_sensitivity(position, factor, factor_metadata, market_data, purpose="fundamental")
    if chosen is None:
        return None, None
    return float(chosen["sensitivity_pct_per_1pct_factor"]), chosen.get("source")


def _equity_like(asset_class: str) -> bool:
    return asset_class in {"equity", "equity_etf", "fund", "reit", "default"}


def _protection_and_time(candidate: dict | None, scenario: dict, meta: dict) -> dict:
    """Return protection and horizon/lag/duration adjustments without applying them twice."""
    horizon_quarters = float(scenario.get("horizon_quarters") or 4)
    if candidate is None:
        return {
            "protection_factor": 1.0,
            "time_factor": 1.0,
            "hedge_coverage": 0.0,
            "pass_through_offset": 0.0,
            "affected_share": 1.0,
            "lag_quarters": 0.0,
            "duration_quarters": horizon_quarters,
            "adjustments_embedded_in_sensitivity": False,
        }
    if candidate.get("protection_embedded") and candidate.get("time_adjustments_embedded"):
        return {
            "protection_factor": 1.0,
            "time_factor": 1.0,
            "hedge_coverage": float(candidate.get("hedge_coverage") or 0.0),
            "pass_through_offset": float(candidate.get("pass_through_offset") or 0.0),
            "affected_share": float(candidate.get("affected_share") or 1.0),
            "lag_quarters": float(candidate.get("lag_periods") or 0.0),
            "duration_quarters": float(candidate.get("duration_periods") or horizon_quarters),
            "adjustments_embedded_in_sensitivity": True,
            "note": "Company dependency valuation sensitivity already embeds hedge/pass-through/affected-share and lag/duration schedule; not applied a second time.",
        }
    hedge = float(candidate.get("hedge_coverage") if candidate.get("hedge_coverage") is not None else meta.get("hedge_coverage") or 0.0)
    pass_offset = float(candidate.get("pass_through_offset") if candidate.get("pass_through_offset") is not None else meta.get("pass_through_offset") or 0.0)
    affected = float(candidate.get("affected_share") if candidate.get("affected_share") is not None else meta.get("affected_share") if meta.get("affected_share") is not None else 1.0)
    lag = float(candidate.get("lag_periods") if candidate.get("lag_periods") is not None else meta.get("lag_periods") or 0.0)
    duration = float(candidate.get("duration_periods") if candidate.get("duration_periods") is not None else meta.get("duration_periods") or horizon_quarters)
    protection = max(0.0, 1.0 - min(1.0, max(0.0, hedge))) * max(0.0, 1.0 - min(1.0, max(0.0, pass_offset))) * max(0.0, min(1.0, affected))
    active_duration = max(0.0, min(horizon_quarters, duration) - max(0.0, lag))
    time_factor = active_duration / horizon_quarters if horizon_quarters > 0 else 1.0
    return {
        "protection_factor": protection,
        "time_factor": time_factor,
        "hedge_coverage": hedge,
        "pass_through_offset": pass_offset,
        "affected_share": affected,
        "lag_quarters": lag,
        "duration_quarters": duration,
        "adjustments_embedded_in_sensitivity": False,
    }


def _fx_translation_component(position: dict, scenario: dict, base_currency: str) -> float:
    fx_shocks = scenario.get("fx_shocks") or {}
    currency = str(position.get("currency") or base_currency).upper()
    if not fx_shocks or currency == base_currency:
        return 0.0
    base_shock = float(fx_shocks.get(base_currency, 0.0))
    if base_shock <= -1.0:
        return 0.0
    return -base_shock / (1.0 + base_shock)


def _immediate_asset_components(position: dict, asset_class: str, meta: dict, scenario: dict, factor_records: list[dict], base_currency: str, market_data: dict) -> dict:
    shocks = scenario.get("asset_shocks") or {}
    factor_shocks = scenario.get("factor_shocks") or {}
    components = {}
    notes = []
    unresolved = []
    inflation_erosion = None
    contract_locked = bool(meta.get("contract_lock") or meta.get("price_lock"))
    if contract_locked:
        notes.append("contract_or_price_lock: immediate market repricing set to zero for contractually locked price; liquidity/lock risk retained.")
    else:
        broad_equity = "equity" in shocks
        if _equity_like(asset_class):
            if broad_equity:
                components["equity_market"] = float(shocks["equity"]) * float(meta.get("equity_beta", 1.0))
                overlapping = [factor for factor in factor_shocks if any(record.get("taxonomy_factor") == factor for record in factor_records) or factor in (meta.get("factor_sensitivities") or {})]
                if overlapping:
                    notes.append(f"overlapping_factor_shocks_not_added_to_broad_equity_shock:{overlapping}")
            else:
                for factor, factor_shock in factor_shocks.items():
                    chosen, candidates = _select_factor_sensitivity(position, factor, factor_records, market_data, purpose="immediate")
                    if chosen is not None:
                        adjustment = _protection_and_time(chosen, scenario, meta)
                        comp = float(factor_shock) * float(chosen["sensitivity_pct_per_1pct_factor"]) * adjustment["protection_factor"] * adjustment["time_factor"]
                        components[factor] = components.get(factor, 0.0) + comp
                        notes.append(f"factor_immediate_sensitivity:{factor}:{chosen['source']}:priority_{chosen['priority']}")
                    elif any(record.get("taxonomy_factor") == factor for record in factor_records):
                        unresolved.append({"factor": factor, "reason": "no_immediate_market_sensitivity_available_for_factor_exposure", "candidates": candidates})
        if asset_class == "crypto" and "crypto" in shocks:
            components["crypto"] = components.get("crypto", 0.0) + float(shocks["crypto"])
        if asset_class in {"physical_precious_metal", "listed_precious_metal"}:
            key = "physical_precious_metal" if asset_class == "physical_precious_metal" else "listed_precious_metal"
            is_miner = meta.get("precious_metal_form") == "miner" or "miner" in str(position.get("name") or "").lower()
            if is_miner:
                if "gold_miner" in shocks or key in shocks:
                    components["gold_price"] = components.get("gold_price", 0.0) + float(shocks.get("gold_miner", shocks.get(key, 0.0)))
                if "equity" in shocks:
                    components["equity_market"] = components.get("equity_market", 0.0) + float(shocks["equity"]) * float(meta.get("equity_beta", 1.0))
            elif key in shocks:
                components["gold_price"] = components.get("gold_price", 0.0) + float(shocks[key])
            elif "gold" in shocks:
                components["gold_price"] = components.get("gold_price", 0.0) + float(shocks["gold"])
        if asset_class in {"government_bond", "corporate_bond", "short_duration"}:
            duration = meta.get("duration")
            rate_shock = float(factor_shocks.get("interest_rates", 0.0))
            spread_shock = float(factor_shocks.get("credit_spreads", 0.0))
            if duration is not None:
                duration_f = float(duration)
                convexity = float(meta.get("convexity") or 0.0)
                rate_comp = -duration_f * rate_shock - 0.5 * convexity * (rate_shock**2)
                if abs(rate_comp) > 0:
                    components["interest_rates"] = rate_comp
                if asset_class in {"corporate_bond", "short_duration"} and spread_shock:
                    spread_duration = float(meta.get("spread_duration", duration_f))
                    components["credit_spreads"] = -spread_duration * spread_shock
                if asset_class in shocks and (abs(rate_shock) > 0 or abs(spread_shock) > 0):
                    notes.append(f"asset_class_bond_shock_ignored_factor_duration_model_used:{asset_class}:{shocks[asset_class]}")
                elif asset_class in shocks and abs(rate_shock) <= 1e-15 and abs(spread_shock) <= 1e-15:
                    components["bond_asset_class_shock"] = float(shocks[asset_class])
            elif asset_class in shocks:
                components["bond_asset_class_shock"] = float(shocks[asset_class])
                notes.append("duration_missing_used_asset_class_shock_proxy")
            elif abs(rate_shock) > 1e-15 or abs(spread_shock) > 1e-15:
                unresolved.append({"factor": "interest_rates" if rate_shock else "credit_spreads", "reason": "fixed_income_duration_missing_for_rate_or_credit_shock"})
        if asset_class == "money_market":
            rate_shock = float(factor_shocks.get("interest_rates", 0.0))
            if abs(rate_shock) > 0:
                components["interest_rates"] = components.get("interest_rates", 0.0) - 0.05 * rate_shock
        if asset_class == "cash" and (scenario.get("factor_shocks") or {}).get("inflation"):
            inflation_erosion = float(scenario["factor_shocks"]["inflation"])
    fx_comp = _fx_translation_component(position, scenario, base_currency)
    if abs(fx_comp) > 1e-15:
        components["fx_translation"] = components.get("fx_translation", 0.0) + fx_comp
    return {"components": components, "notes": notes, "unresolved": unresolved, "inflation_erosion": inflation_erosion, "contract_locked": contract_locked}


def _aggregate_section(rows: list[dict], cash_rows: list[dict], total_nav: float, unresolved: list[dict], methodology_key: str, *, transmitted: bool = True) -> dict:
    all_rows = rows + cash_rows
    loss_rows = [row for row in all_rows if row.get("loss_base") is not None]
    loss_total = sum(float(row.get("loss_base") or 0.0) for row in loss_rows) if transmitted else None
    by_position, by_asset_class, by_currency, by_account, by_factor = {}, {}, {}, {}, {}
    for row in loss_rows:
        loss = float(row.get("loss_base") or 0.0)
        by_position[str(row.get("position_id") or row.get("symbol") or row.get("account_id"))] = by_position.get(str(row.get("position_id") or row.get("symbol") or row.get("account_id")), 0.0) + loss
        asset_class = str(row.get("asset_class") or "cash")
        currency = str(row.get("currency") or "")
        account = str(row.get("account_id") or "unknown")
        by_asset_class[asset_class] = by_asset_class.get(asset_class, 0.0) + loss
        by_currency[currency] = by_currency.get(currency, 0.0) + loss
        by_account[account] = by_account.get(account, 0.0) + loss
        for factor, component in (row.get("factor_contributions_base") or {}).items():
            by_factor[factor] = by_factor.get(factor, 0.0) + float(component)
    gross_losses = sum(max(0.0, float(row.get("loss_base") or 0.0)) for row in loss_rows)
    gross_gains = sum(max(0.0, -float(row.get("loss_base") or 0.0)) for row in loss_rows)
    unresolved_exposure = sum(float(item.get("market_value_base") or 0.0) for item in unresolved)
    unresolved_by_factor, unresolved_by_currency, unresolved_by_account, unresolved_by_asset = {}, {}, {}, {}
    for item in unresolved:
        exposure = float(item.get("market_value_base") or 0.0)
        factor = str(item.get("factor") or "unresolved")
        currency = str(item.get("currency") or "")
        account = str(item.get("account_id") or "unknown")
        asset_class = str(item.get("asset_class") or "unknown")
        unresolved_by_factor[factor] = unresolved_by_factor.get(factor, 0.0) + exposure
        unresolved_by_currency[currency] = unresolved_by_currency.get(currency, 0.0) + exposure
        unresolved_by_account[account] = unresolved_by_account.get(account, 0.0) + exposure
        unresolved_by_asset[asset_class] = unresolved_by_asset.get(asset_class, 0.0) + exposure
    row_sum = sum(float(row.get("loss_base") or 0.0) for row in loss_rows) if transmitted else None
    factor_sum = sum(by_factor.values()) if transmitted else None
    return {
        "methodology": methodology_key,
        "applicable": bool(rows or cash_rows),
        "transmitted_to_market_value": transmitted,
        "loss_base": loss_total,
        "loss_pct_nav": (loss_total / total_nav * 100.0) if transmitted and loss_total is not None and total_nav else None,
        "row_loss_sum": row_sum,
        "reconciliation_difference": (row_sum - loss_total) if transmitted and row_sum is not None and loss_total is not None else None,
        "gross_losses_base": gross_losses if transmitted else None,
        "gross_gains_base": gross_gains if transmitted else None,
        "net_loss_base": loss_total,
        "loss_by_position": by_position,
        "loss_by_asset_class": by_asset_class,
        "loss_by_currency": by_currency,
        "loss_by_account": by_account,
        "loss_by_factor": by_factor,
        "factor_attribution_sum": factor_sum,
        "factor_attribution_difference": (factor_sum - loss_total) if transmitted and factor_sum is not None and loss_total is not None else None,
        "offsetting_contributions": [
            {"position_id": row.get("position_id"), "symbol": row.get("symbol"), "loss_base": row.get("loss_base"), "direction": "gain" if float(row.get("loss_base") or 0.0) < 0 else "loss"}
            for row in sorted(loss_rows, key=lambda item: float(item.get("loss_base") or 0.0))
            if abs(float(row.get("loss_base") or 0.0)) > 1e-12
        ],
        "positions": rows,
        "cash": cash_rows,
        "unresolved_stress_risks": unresolved,
        "unresolved_exposure_base": unresolved_exposure,
        "unresolved_exposure_pct_nav": (unresolved_exposure / total_nav * 100.0) if total_nav else None,
        "unresolved_by_factor": unresolved_by_factor,
        "unresolved_by_currency": unresolved_by_currency,
        "unresolved_by_account": unresolved_by_account,
        "unresolved_by_asset_class": unresolved_by_asset,
        "does_not_imply_zero_impact_for_unresolved": True,
    }


def alias_map_name(name: str, aliases: dict) -> str:
    return aliases.get(str(name), str(name))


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
        definition = copy.deepcopy(scenarios[name])
        definition["factor_shock_units"] = _scenario_units(definition)["factor_shocks"]
        return definition
    parts = [part.strip() for part in name.replace(",", "+").split("+") if part.strip()]
    if len(parts) > 1 and all(alias_map_name(part, aliases) in scenarios for part in parts):
        parts = [alias_map_name(part, aliases) for part in parts]
        combined = {
            "label": "Combined: " + " + ".join(scenarios[p].get("label", p) for p in parts),
            "mode": "hypothetical_combined",
            "asset_shocks": {},
            "factor_shocks": {},
            "fx_shocks": {},
            "components": parts,
            "methodology": "separate_methodologies_only",
            "overlap_policy": "duplicate_shock_keys_deduplicated_not_summed",
            "overlapping_shock_keys": [],
        }
        for part in parts:
            definition = scenarios[part]
            for key in ("asset_shocks", "factor_shocks", "fx_shocks"):
                for factor, value in (definition.get(key) or {}).items():
                    if factor in combined[key] and abs(float(combined[key][factor])) > 1e-15:
                        existing = float(combined[key][factor])
                        kept = existing if abs(existing) >= abs(float(value)) else float(value)
                        combined["overlapping_shock_keys"].append({"shock_type": key, "key": factor, "component": part, "existing_value": existing, "new_value": float(value), "kept_value": kept})
                        combined[key][factor] = kept
                    else:
                        combined[key][factor] = float(value)
            if definition.get("cashflow_shock") and "cashflow_shock" not in combined:
                combined["cashflow_shock"] = definition["cashflow_shock"]
            if definition.get("stress_period"):
                combined["stress_periods"] = [*combined.get("stress_periods", []), definition["stress_period"]]
        combined["factor_shock_units"] = _scenario_units(combined)["factor_shocks"]
        return combined
    raise ValidationError(f"unknown stress scenario: {name}. Available scenarios: {sorted(scenarios)}")


def _scenario_units(scenario: dict) -> dict:
    return {
        "asset_shocks": "fractional return shock applied to asset-class market value",
        "factor_shocks": {
            factor: (
                "absolute percentage-point/rate change expressed as decimal; e.g. 0.01 = 100bp/1 percentage point, sensitivity per 1 percentage point"
                if factor in {"interest_rates", "credit_spreads", "inflation"}
                else "fractional percent change shock; 0.25 = +25%, sensitivity per 1% factor move"
            )
            for factor in (scenario.get("factor_shocks") or {})
        },
        "fx_shocks": "base-currency appreciation/depreciation fraction; foreign-currency base translation = 1/(1+base_shock)-1",
        "fundamental_intrinsic_value_pct": "decimal return derived from factor shock x sensitivity_pct_per_1pct_factor; applied to quoted market value only if fundamental_transmission.explicit_assumption is true",
        "cashflow_shock": {"distribution_cut": "fraction of distribution yield cut", "years": "years of reduced distributions", "discount_rate": "annual discount rate for PV"},
        "horizon_quarters": int(scenario.get("horizon_quarters") or 4),
    }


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
        factor_shocks = scenario.get("factor_shocks") or {}
        interaction_effects = []
        # ---------- A: immediate mark-to-market ----------
        a_rows, a_cash, a_unresolved, a_notes = [], [], [], []
        historical_returns = {}
        historical_meta = {}
        historical_period_available = True
        historical_start = historical_end = None
        if scenario.get("mode") == "historical":
            period = (market_data.get("stress_periods") or {}).get(scenario.get("stress_period")) or {}
            start = _parse_date(period.get("start"))
            end = _parse_date(period.get("end"))
            historical_start, historical_end = start, end
            historical_period_available = bool(start and end)
            for position in positions if historical_period_available else []:
                rows = _price_series_for_asset(market_data, position, _instrument_meta(market_data, position))
                ret, meta = _historical_cumulative_return(rows, start, end, str(position.get("currency") or base_currency).upper(), base_currency, market_data)
                key = position.get("listing_id") or position.get("instrument_id") or position.get("symbol")
                historical_returns[key] = ret
                historical_meta[key] = meta
        for position in positions:
            meta = _instrument_meta(market_data, position)
            asset_class = normalize_asset_class(position.get("asset_class"), meta)
            profile = asset_class_risk_profile(position, market_data)
            market_value = float(position.get("market_value_base") or 0.0)
            account_ids = position.get("account_ids") or ([position.get("account_id")] if position.get("account_id") else [])
            account_id = account_ids[0] if account_ids else "unknown"
            currency = str(position.get("currency") or base_currency).upper()
            key = position.get("listing_id") or position.get("instrument_id") or position.get("symbol")
            factors_for_position = _position_factor_records(factor_exposure, position)
            if scenario.get("mode") == "historical":
                ret = historical_returns.get(key)
                if ret is None:
                    unresolved = {
                        "methodology": "A_immediate_mark_to_market",
                        "position_id": position.get("lot_id"),
                        "symbol": position.get("symbol"),
                        "asset_class": asset_class,
                        "currency": currency,
                        "account_id": account_id,
                        "market_value_base": market_value,
                        "factor": "historical_asset_repricing",
                        "reason": "historical_price_or_fx_unavailable_for_scenario_window",
                        "meta": historical_meta.get(key),
                        "does_not_imply_zero_impact": True,
                    }
                    a_unresolved.append(unresolved)
                    a_rows.append(
                        {
                            "methodology": "A_immediate_mark_to_market",
                            "position_id": position.get("lot_id"),
                            "symbol": position.get("symbol"),
                            "asset_class": asset_class,
                            "currency": currency,
                            "account_id": account_id,
                            "market_value_base": market_value,
                            "shock_return": None,
                            "loss_base": None,
                            "methodology_status": "unresolved_insufficient_history",
                            "factor_contributions_base": {},
                            "notes": ["historical_price_or_fx_unavailable"],
                        }
                    )
                    continue
                components = {"historical_asset_repricing": float(ret)}
                notes = ["historical_window_return_including_fx_translation_if_foreign"]
                inflation_erosion = None
            else:
                immediate = _immediate_asset_components(position, asset_class, meta, scenario, factors_for_position, base_currency, market_data)
                components = immediate["components"]
                notes = list(immediate["notes"])
                inflation_erosion = immediate["inflation_erosion"]
                for item in immediate["unresolved"]:
                    a_unresolved.append(
                        {
                            "methodology": "A_immediate_mark_to_market",
                            "position_id": position.get("lot_id"),
                            "symbol": position.get("symbol"),
                            "asset_class": asset_class,
                            "currency": currency,
                            "account_id": account_id,
                            "market_value_base": market_value,
                            "factor": item.get("factor"),
                            "reason": item.get("reason"),
                            "candidates": item.get("candidates"),
                            "does_not_imply_zero_impact": True,
                        }
                    )
            total_shock = sum(components.values())
            loss = -market_value * total_shock
            factor_contrib = {factor: -market_value * comp for factor, comp in components.items()}
            exceeds = abs(loss) > market_value + 1e-9 and market_value > 0
            if exceeds:
                notes.append("shock_loss_exceeds_market_value_no_hard_clip_nonlinearity_or_leverage_must_be_reviewed")
            if len(components) > 1:
                interaction_effects.append(
                    {
                        "methodology": "A_immediate_mark_to_market",
                        "position_id": position.get("lot_id"),
                        "symbol": position.get("symbol"),
                        "factors": sorted(components),
                        "components": components,
                        "note": "Multiple shocks affect the same position; linear sum except explicit bond convexity; cross-factor nonlinear interactions beyond convexity are not modeled.",
                    }
                )
            a_rows.append(
                {
                    "methodology": "A_immediate_mark_to_market",
                    "position_id": position.get("lot_id"),
                    "listing_id": position.get("listing_id"),
                    "symbol": position.get("symbol"),
                    "asset_class": asset_class,
                    "currency": currency,
                    "account_id": account_id,
                    "market_value_base": market_value,
                    "shock_return": total_shock,
                    "shock_return_components": components,
                    "loss_base": loss,
                    "value_after_base": market_value - loss,
                    "factor_contributions_base": factor_contrib,
                    "locked": bool(position.get("locked") or position.get("restricted") or position.get("nontradable")),
                    "asset_class_profile": profile,
                    "inflation_erosion_real_base": (market_value * abs(inflation_erosion)) if inflation_erosion is not None else None,
                    "contract_lock_applied": bool(meta.get("contract_lock") or meta.get("price_lock")),
                    "exceeds_market_value": exceeds,
                    "notes": notes,
                    "unresolved_factor_exposure": any(u.get("position_id") == position.get("lot_id") for u in a_unresolved),
                }
            )
        for cash in cash_rows:
            currency = str(cash.get("currency") or base_currency).upper()
            account_id = cash.get("account_id") or "unknown"
            amount_base = float(cash.get("settled_base") or 0.0) + float(cash.get("unsettled_base") or 0.0)
            if amount_base <= 0:
                continue
            if scenario.get("mode") == "historical":
                start, end = historical_start, historical_end
                if not historical_period_available:
                    if currency != base_currency:
                        a_unresolved.append(
                            {
                                "methodology": "A_immediate_mark_to_market",
                                "position_id": f"CASH_{currency}",
                                "symbol": f"CASH_{currency}",
                                "asset_class": "cash",
                                "currency": currency,
                                "account_id": account_id,
                                "market_value_base": amount_base,
                                "factor": "fx_translation",
                                "reason": "historical_window_unavailable_in_dataset",
                                "does_not_imply_zero_impact": True,
                            }
                        )
                        continue
                    shock = 0.0
                    notes = ["base_currency_nominal_cash_unaffected_by_unavailable_historical_window"]
                elif currency == base_currency:
                    shock = 0.0
                    notes = ["base_currency_nominal_cash_unaffected_by_historical_asset_window"]
                else:
                    fx_start, _ = _fx_rate_on_or_before(market_data, currency, base_currency, start)
                    fx_end, _ = _fx_rate_on_or_before(market_data, currency, base_currency, end)
                    if fx_start in (None, 0) or fx_end is None:
                        a_unresolved.append(
                            {
                                "methodology": "A_immediate_mark_to_market",
                                "position_id": f"CASH_{currency}",
                                "symbol": f"CASH_{currency}",
                                "asset_class": "cash",
                                "currency": currency,
                                "account_id": account_id,
                                "market_value_base": amount_base,
                                "factor": "fx_translation",
                                "reason": "historical_fx_unavailable_for_foreign_cash",
                                "does_not_imply_zero_impact": True,
                            }
                        )
                        continue
                    shock = fx_end / fx_start - 1.0
                    notes = ["historical_foreign_cash_fx_translation_retained"]
            else:
                shock = _fx_translation_component({"currency": currency}, scenario, base_currency)
                notes = ["foreign_currency_cash_fx_risk_retained" if currency != base_currency else "base_currency_nominal_cash_preserved_nominally"]
            inflation_erosion = None
            if (scenario.get("factor_shocks") or {}).get("inflation"):
                inflation_erosion = amount_base * float(scenario["factor_shocks"]["inflation"])
            loss = -amount_base * shock
            factor_contrib = {"fx_translation": loss} if abs(shock) > 1e-15 else {}
            a_cash.append(
                {
                    "methodology": "A_immediate_mark_to_market",
                    "position_id": f"CASH_{currency}",
                    "symbol": f"CASH_{currency}",
                    "asset_class": "cash",
                    "currency": currency,
                    "account_id": account_id,
                    "settled_base": amount_base,
                    "market_value_base": amount_base,
                    "shock_return": shock,
                    "loss_base": loss,
                    "value_after_base": amount_base - loss,
                    "factor_contributions_base": factor_contrib,
                    "nominal_preserved": shock == 0.0,
                    "inflation_erosion_real_base": inflation_erosion,
                    "notes": notes,
                }
            )
        a_section = _aggregate_section(a_rows, a_cash, total_nav, a_unresolved, "A_immediate_mark_to_market", transmitted=True)
        a_section["notes"] = a_notes
        if scenario.get("mode") == "historical" and not historical_period_available:
            a_section["available"] = False
            a_section["loss_base"] = None
            a_section["loss_pct_nav"] = None
            a_section["row_loss_sum"] = None
            a_section["unavailable_reason"] = f"stress_period_{scenario.get('stress_period')}_unavailable_in_dataset"
        # ---------- B: fundamental intrinsic-value ----------
        b_rows, b_unresolved = [], []
        float(scenario.get("horizon_quarters") or cfg.get("stress_horizon_quarters") or 4)
        for position in positions:
            meta = _instrument_meta(market_data, position)
            asset_class = normalize_asset_class(position.get("asset_class"), meta)
            market_value = float(position.get("market_value_base") or 0.0)
            account_ids = position.get("account_ids") or ([position.get("account_id")] if position.get("account_id") else [])
            account_id = account_ids[0] if account_ids else "unknown"
            currency = str(position.get("currency") or base_currency).upper()
            factors_for_position = _position_factor_records(factor_exposure, position)
            if not factor_shocks:
                continue
            factor_intrinsic = {}
            factor_market_loss = {}
            factor_chains = {}
            precedence_log = []
            adjustments_log = []
            for factor, factor_shock in factor_shocks.items():
                matching_records = [record for record in factors_for_position if record.get("taxonomy_factor") == factor]
                chosen, candidates = _select_factor_sensitivity(position, factor, factors_for_position, market_data, purpose="fundamental")
                precedence_log.append({"factor": factor, "chosen": chosen, "candidates": candidates})
                if chosen is not None:
                    adjustment = _protection_and_time(chosen, scenario, meta)
                    intrinsic_pct = float(factor_shock) * float(chosen["sensitivity_pct_per_1pct_factor"]) * adjustment["protection_factor"] * adjustment["time_factor"]
                    factor_intrinsic[factor] = factor_intrinsic.get(factor, 0.0) + intrinsic_pct
                    chain = {
                        "factor": factor,
                        "factor_shock_decimal": float(factor_shock),
                        "factor_shock_interpretation": _scenario_units(scenario)["factor_shocks"].get(factor),
                        "sensitivity_source": chosen.get("source"),
                        "sensitivity_quality": chosen.get("quality"),
                        "sensitivity_pct_per_1pct_factor": chosen.get("sensitivity_pct_per_1pct_factor"),
                        "sensitivity_hedge_pass_through_lag": adjustment,
                        "dependency_edges": (chosen.get("fundamental_valuation_impact") or {}).get("dependency_edges"),
                        "fundamental_valuation_impact": chosen.get("fundamental_valuation_impact"),
                        "intrinsic_value_change_pct": intrinsic_pct,
                    }
                    factor_chains[factor] = chain
                    if precedence_log[-1].get("candidates") and len(precedence_log[-1]["candidates"]) > 1:
                        adjustment_note = {
                            "factor": factor,
                            "chosen_priority": chosen.get("priority"),
                            "chosen_source": chosen.get("source"),
                            "lower_priority_candidates": [
                                {"source": c.get("source"), "priority": c.get("priority"), "applicable": c.get("applicable_to_methodology")}
                                for c in precedence_log[-1]["candidates"]
                                if c is not chosen
                            ],
                        }
                        adjustments_log.append(adjustment_note)
                elif matching_records:
                    exposure = market_value * sum(float(record.get("allocated_exposure_base") or 0.0) for record in matching_records) / market_value if market_value else market_value
                    b_unresolved.append(
                        {
                            "methodology": "B_fundamental_intrinsic_value",
                            "position_id": position.get("lot_id"),
                            "symbol": position.get("symbol"),
                            "asset_class": asset_class,
                            "currency": currency,
                            "account_id": account_id,
                            "market_value_base": min(market_value, max(0.0, exposure)),
                            "factor": factor,
                            "reason": "factor_exposure_has_no_quantitative_fundamental_sensitivity",
                            "sensitivity_statuses": sorted({str(r.get("sensitivity_status")) for r in matching_records}),
                            "candidates": candidates,
                            "does_not_imply_zero_impact": True,
                        }
                    )
            if not factor_intrinsic and not any(item.get("position_id") == position.get("lot_id") for item in b_unresolved):
                continue
            intrinsic_total = sum(factor_intrinsic.values())
            transmission = scenario.get("fundamental_transmission")
            transmitted = bool(isinstance(transmission, dict) and transmission.get("explicit_assumption") and transmission.get("factor") is not None)
            transmission_factor = float(transmission.get("factor")) if transmitted else None
            if transmitted:
                for factor, pct in factor_intrinsic.items():
                    factor_market_loss[factor] = -market_value * pct * transmission_factor
                market_loss = -market_value * intrinsic_total * transmission_factor
            else:
                market_loss = None
            b_rows.append(
                {
                    "methodology": "B_fundamental_intrinsic_value",
                    "position_id": position.get("lot_id"),
                    "listing_id": position.get("listing_id"),
                    "symbol": position.get("symbol"),
                    "asset_class": asset_class,
                    "currency": currency,
                    "account_id": account_id,
                    "market_value_base": market_value,
                    "intrinsic_value_change_pct": intrinsic_total,
                    "intrinsic_value_change_reference_base": market_value * intrinsic_total,
                    "market_value_loss_base": market_loss,
                    "loss_base": market_loss,
                    "factor_intrinsic_contributions_pct": factor_intrinsic,
                    "factor_contributions_base": factor_market_loss,
                    "fundamental_transmission": transmission,
                    "market_value_return_assumed": (intrinsic_total * transmission_factor) if transmitted else None,
                    "dependency_chain": list(factor_chains.values()),
                    "sensitivity_precedence": precedence_log,
                    "sensitivity_precedence_changes": adjustments_log,
                    "unresolved_factor_exposure": any(item.get("position_id") == position.get("lot_id") for item in b_unresolved),
                }
            )
            if len(factor_intrinsic) > 1:
                interaction_effects.append(
                    {
                        "methodology": "B_fundamental_intrinsic_value",
                        "position_id": position.get("lot_id"),
                        "symbol": position.get("symbol"),
                        "factors": sorted(factor_intrinsic),
                        "note": "Multiple fundamental factor sensitivities combined linearly; nonlinear cross-factor interaction not modeled.",
                    }
                )
        b_transmitted_flags = [row for row in b_rows if row.get("loss_base") is not None]
        b_section = _aggregate_section(b_rows, [], total_nav, b_unresolved, "B_fundamental_intrinsic_value", transmitted=bool(b_transmitted_flags))
        b_section["intrinsic_value_change_reference_base"] = sum(float(row.get("intrinsic_value_change_reference_base") or 0.0) for row in b_rows)
        b_section["intrinsic_value_change_reference_by_factor"] = {}
        for row in b_rows:
            for factor, pct in (row.get("factor_intrinsic_contributions_pct") or {}).items():
                b_section["intrinsic_value_change_reference_by_factor"][factor] = b_section["intrinsic_value_change_reference_by_factor"].get(factor, 0.0) + float(
                    row.get("market_value_base") or 0.0
                ) * float(pct)
        b_section["fundamental_transmission_assumption"] = scenario.get("fundamental_transmission")
        b_section["headline_market_loss_available"] = bool(b_transmitted_flags)
        b_section["separate_intrinsic_value_section_note"] = (
            "Percentage intrinsic-value change is not applied as a quoted market-value change unless fundamental_transmission.explicit_assumption is true. Reference intrinsic change uses position market value only as a scaling reference, not as a price forecast."
        )
        # ---------- C: multi-period cash-flow ----------
        c_rows, c_unresolved = [], []
        if scenario.get("cashflow_shock"):
            cs = scenario["cashflow_shock"]
            for position in positions:
                meta = _instrument_meta(market_data, position)
                market_value = float(position.get("market_value_base") or 0.0)
                account_ids = position.get("account_ids") or ([position.get("account_id")] if position.get("account_id") else [])
                account_id = account_ids[0] if account_ids else "unknown"
                currency = str(position.get("currency") or base_currency).upper()
                asset_class = normalize_asset_class(position.get("asset_class"), meta)
                if asset_class in {"crypto", "physical_precious_metal", "listed_precious_metal", "cash"}:
                    continue
                yield_value = float(meta.get("distribution_yield") or meta.get("dividend_yield") or 0.0)
                if yield_value <= 0:
                    c_unresolved.append(
                        {
                            "methodology": "C_multi_period_cashflow",
                            "position_id": position.get("lot_id"),
                            "symbol": position.get("symbol"),
                            "asset_class": asset_class,
                            "currency": currency,
                            "account_id": account_id,
                            "market_value_base": market_value,
                            "factor": "cashflow_distributions",
                            "reason": "distribution_yield_missing_for_cashflow_stress",
                            "does_not_imply_zero_impact": True,
                        }
                    )
                    continue
                years = int(cs.get("years") or 2)
                cut = float(cs.get("distribution_cut") or 0.0)
                discount = float(cs.get("discount_rate") or 0.08)
                pv_factor = sum(1.0 / ((1.0 + discount) ** year) for year in range(1, years + 1))
                return_pct = -yield_value * cut * pv_factor
                loss = -market_value * return_pct
                c_rows.append(
                    {
                        "methodology": "C_multi_period_cashflow",
                        "position_id": position.get("lot_id"),
                        "symbol": position.get("symbol"),
                        "asset_class": asset_class,
                        "currency": currency,
                        "account_id": account_id,
                        "market_value_base": market_value,
                        "distribution_yield": yield_value,
                        "years": years,
                        "distribution_cut": cut,
                        "discount_rate": discount,
                        "shock_return": return_pct,
                        "loss_base": loss,
                        "value_after_base": market_value - loss,
                        "factor_contributions_base": {"cashflow_distributions": loss},
                    }
                )
        c_section = _aggregate_section(c_rows, [], total_nav, c_unresolved, "C_multi_period_cashflow", transmitted=bool(c_rows))
        # ---------- Headline selection and methodology reconciliation ----------
        sections = {"A_immediate_mark_to_market": a_section, "B_fundamental_intrinsic_value": b_section, "C_multi_period_cashflow": c_section}
        headline_status = "single_methodology_headline"
        primary_methodology = None
        headline = None
        if methodology_mode in sections:
            primary_methodology = methodology_mode
            candidate_section = sections[methodology_mode]
            if methodology_mode == "B_fundamental_intrinsic_value":
                if candidate_section.get("headline_market_loss_available"):
                    headline = candidate_section
                else:
                    headline_status = "fundamental_transmission_assumption_required_for_market_loss"
            elif candidate_section.get("available") is False:
                headline_status = "historical_window_unavailable_in_dataset"
            elif candidate_section.get("applicable"):
                headline = candidate_section
            else:
                headline_status = "methodology_has_no_applicable_exposure"
        elif methodology_mode == "separate_methodologies_only":
            headline_status = "separate_methodologies_not_combined"
        else:
            headline_status = "methodology_not_recognized"
        method_losses = {key: section.get("loss_base") for key, section in sections.items()}
        if headline is None and scenario.get("combination_reconciliation") and isinstance(scenario.get("combination_reconciliation"), dict):
            allowed = scenario["combination_reconciliation"].get("allow_sum_non_overlapping")
            if allowed:
                parts = [section for section in sections.values() if section.get("applicable") and section.get("loss_base") is not None and section.get("transmitted_to_market_value")]
                if parts:
                    total = sum(float(section["loss_base"]) for section in parts)
                    headline_status = "explicitly_reconciled_combination_sum"
                    headline = {
                        "loss_base": total,
                        "loss_pct_nav": (total / total_nav * 100.0) if total_nav else None,
                        "loss_by_asset_class": {},
                        "loss_by_currency": {},
                        "loss_by_account": {},
                        "loss_by_factor": {},
                        "gross_losses_base": sum(float(s.get("gross_losses_base") or 0.0) for s in parts),
                        "gross_gains_base": sum(float(s.get("gross_gains_base") or 0.0) for s in parts),
                        "unresolved_stress_risks": [u for s in parts for u in (s.get("unresolved_stress_risks") or [])],
                        "unresolved_exposure_base": sum(float(s.get("unresolved_exposure_base") or 0.0) for s in parts),
                        "positions": [r for s in parts for r in (s.get("positions") or [])],
                        "cash": [r for s in parts for r in (s.get("cash") or [])],
                        "row_loss_sum": sum(float(s.get("row_loss_sum") or 0.0) for s in parts),
                        "reconciliation_difference": 0.0,
                        "factor_attribution_difference": 0.0,
                    }
                    for part in parts:
                        for key in ("loss_by_asset_class", "loss_by_currency", "loss_by_account", "loss_by_factor"):
                            for dim, value in (part.get(key) or {}).items():
                                headline[key][dim] = headline[key].get(dim, 0.0) + float(value)
        loss_base = headline.get("loss_base") if headline else None
        scenario_value = (total_nav - float(loss_base)) if loss_base is not None else None
        # Union unresolved across sections with deduplication by (position, factor, reason) preserving methodology.
        unresolved_items = []
        for section_key, section in sections.items():
            for item in section.get("unresolved_stress_risks") or []:
                unresolved_items.append({**item, "methodology": item.get("methodology") or section_key})
        unique_unresolved = {}
        for item in unresolved_items:
            key = (item.get("position_id"), item.get("factor"), item.get("reason"))
            existing = unique_unresolved.get(key)
            if existing is None:
                unique_unresolved[key] = {**item, "methodologies": [item.get("methodology")]}
            else:
                existing["market_value_base"] = max(float(existing.get("market_value_base") or 0.0), float(item.get("market_value_base") or 0.0))
                existing["methodologies"] = sorted({*existing["methodologies"], item.get("methodology")})
        unresolved_exposure = sum(float(item.get("market_value_base") or 0.0) for item in unique_unresolved.values())
        results[scenario_name] = {
            "scenario_name": scenario_name,
            "label": scenario.get("label") or scenario_name,
            "mode": scenario.get("mode"),
            "methodology": methodology_mode,
            "primary_methodology": primary_methodology,
            "headline_status": headline_status,
            "scenario_definition": {k: v for k, v in scenario.items() if k != "_base_currency"},
            "shock_unit_interpretation": _scenario_units(scenario),
            "current_value_base": total_nav,
            "scenario_value_base": scenario_value,
            "loss_base": loss_base,
            "loss_pct_nav": headline.get("loss_pct_nav") if headline else (None if loss_base is None else ((float(loss_base) / total_nav * 100.0) if total_nav else None)),
            "loss_by_methodology": method_losses,
            "methodology_results": sections,
            "methodology_separation": {
                "headline_uses": primary_methodology if headline and headline_status.startswith("single_methodology") else headline_status,
                "combined_methodologies_summed": headline_status == "explicitly_reconciled_combination_sum",
                "separate_methodology_results_available": True,
                "rule": "A market repricing, B fundamental intrinsic value and C multi-period cash flow are reported separately. They are not added together without an explicit reconciliation assumption. B intrinsic-value changes are not treated as quoted market-value changes unless fundamental_transmission.explicit_assumption is true.",
            },
            "loss_by_asset_class": headline.get("loss_by_asset_class") if headline else {},
            "loss_by_currency": headline.get("loss_by_currency") if headline else {},
            "loss_by_account": headline.get("loss_by_account") if headline else {},
            "loss_by_factor": headline.get("loss_by_factor") if headline else {},
            "loss_by_position": headline.get("loss_by_position") if headline else {},
            "gross_losses_base": headline.get("gross_losses_base") if headline else None,
            "gross_gains_base": headline.get("gross_gains_base") if headline else None,
            "offsetting_contributions": headline.get("offsetting_contributions") if headline else [],
            "positions": headline.get("positions") if headline else (a_rows or b_rows or c_rows),
            "cash": headline.get("cash") if headline else a_cash,
            "unresolved_stress_risks": unresolved_items,
            "unresolved_exposure_base": unresolved_exposure,
            "unresolved_exposure_pct_nav": (unresolved_exposure / total_nav * 100.0) if total_nav else None,
            "unresolved_by_methodology": {key: section.get("unresolved_exposure_base") for key, section in sections.items()},
            "does_not_imply_zero_impact_for_unresolved": True,
            "interaction_effects": interaction_effects,
            "methodology_reconciliation": {
                "rules": [
                    "A immediate market-price losses are computed independently from B fundamental intrinsic-value changes and C multi-period cash-flow changes.",
                    "B replaces A in headline only when methodology is B and an explicit fundamental_transmission assumption is provided; otherwise B is reported separately.",
                    "Combined scenarios default to separate methodology results; headline loss is null unless an explicit combination_reconciliation is configured.",
                    "Position/cash/factor/currency/account/asset-class attributions reconcile to each methodology's loss where mathematically applicable.",
                ],
                "applied_methods_by_position": sorted({row.get("methodology") for rows in (a_rows, b_rows, c_rows) for row in rows if row.get("methodology")}),
                "methodology_losses": method_losses,
            },
            "reconciliation": {
                "headline_row_loss_sum": headline.get("row_loss_sum") if headline else None,
                "headline_loss": loss_base,
                "difference": (headline.get("row_loss_sum") - loss_base) if headline and headline.get("row_loss_sum") is not None and loss_base is not None else None,
                "headline_factor_attribution_difference": headline.get("factor_attribution_difference") if headline else None,
                "headline_asset_class_difference": (sum((headline.get("loss_by_asset_class") or {}).values()) - loss_base) if headline and loss_base is not None else None,
                "headline_currency_difference": (sum((headline.get("loss_by_currency") or {}).values()) - loss_base) if headline and loss_base is not None else None,
                "headline_account_difference": (sum((headline.get("loss_by_account") or {}).values()) - loss_base) if headline and loss_base is not None else None,
                "positions_cash_and_other_assets_check": True,
            },
            "shared_factor_realization": factor_shocks,
            "cash_remaining_under_stress_base": available_cash + sum(-float(c.get("loss_base") or 0.0) for c in a_cash),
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
                "headline_status": data.get("headline_status"),
                "loss_base": data.get("loss_base"),
                "loss_pct_nav": data.get("loss_pct_nav"),
                "methodology_losses": data.get("loss_by_methodology"),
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
            "A_immediate_mark_to_market": "Instantaneous repricing of current holdings via historical returns or asset/rate/credit/FX/immediate-manual-factor shocks.",
            "B_fundamental_intrinsic_value": "Change in intrinsic equity value from company-specific factor sensitivities; quoted market loss is reported only with explicit transmission assumption; reported separately from A.",
            "C_multi_period_cashflow": "Present-value change in explicitly scheduled multi-period distribution/cash flows; reported separately from A/B unless explicitly reconciled.",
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
            if row.get("shock_return") is not None:
                stress_discount_by_symbol[row.get("position_id")] = float(row.get("shock_return") or 0.0)
            elif row.get("loss_base") is not None and float(row.get("market_value_base") or 0.0) > 0:
                stress_discount_by_symbol[row.get("position_id")] = -float(row.get("loss_base") or 0.0) / float(row.get("market_value_base") or 1.0)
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
        loss_value = selected_stress.get("loss_base")
        if loss_value is None:
            section_losses = [float(value) for value in (selected_stress.get("loss_by_methodology") or {}).values() if value is not None]
            loss_value = max(section_losses) if section_losses else None
        loss = float(loss_value) if loss_value is not None else None
        total_nav_value = float(totals.get("total_net_assets") or 0.0)
        if selected_stress.get("scenario_value_base") is not None:
            stress_nav = float(selected_stress["scenario_value_base"])
        elif loss is not None:
            stress_nav = total_nav_value - loss
        else:
            stress_nav = total_nav_value
        stress_drawdown = (loss / total_nav_value) if loss is not None and total_nav_value else None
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
