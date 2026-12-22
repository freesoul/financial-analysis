"""Explainable recession, market-loss and financial-stress assessments."""

from ..artifacts import iso_utc


def _value(summary: dict | None) -> float | None:
    if not summary or summary.get("status") != "available":
        return None
    return summary.get("value")


def _change_pct(summary: dict | None) -> float | None:
    if not summary:
        return None
    value = summary.get("value")
    previous = summary.get("previous_value")
    change = summary.get("change")
    if change is not None and previous:
        return change / abs(previous) * 100.0
    if value is not None and previous:
        return (value / previous - 1.0) * 100.0
    return None


def _signal(
    name: str,
    reading,
    rule: str,
    triggered: bool,
    *,
    percentile: float | None = None,
    sample_size: int | None = None,
    source: dict | None = None,
    note: str = "",
) -> dict:
    return {
        "name": name,
        "reading": reading,
        "rule": rule,
        "triggered": bool(triggered),
        "percentile": percentile,
        "sample_size": sample_size,
        "source": source or {},
        "note": note,
    }


def _band(triggered_count: int, total: int, thresholds: tuple[int, int, int] = (1, 2, 4)) -> str:
    if total == 0:
        return "insufficient_evidence"
    if triggered_count >= thresholds[2]:
        return "high"
    if triggered_count >= thresholds[1]:
        return "elevated"
    if triggered_count >= thresholds[0]:
        return "moderate"
    return "low"


def _recession_current(us: dict) -> dict:
    employment = us["employment"]
    activity = us["activity_and_demand"]
    rates = us["yield_curve_and_real_rates"]
    credit = us["credit_and_lending"]
    stress = us["financial_stress_and_liquidity"]
    recession = us["recession_indicators"]
    sahm = recession["sahm_realtime"]
    unrate = employment["unemployment_rate"]
    payrolls = employment["payrolls_yoy"]
    claims = employment["initial_claims"]
    indpro = activity["industrial_production_yoy"]
    slope = rates["slope_10y_2y"]
    hy = credit["hy_oas"]
    nfci = stress["nfci"]
    cfnai = recession["cfnai"]
    unrate_change = None
    if unrate.get("last_three"):
        unrate_change = unrate["last_three"][-1]["value"] - unrate["last_three"][0]["value"]
    claims_change_pct = _change_pct(claims)
    signals = [
        _signal(
            "sahm_rule_realtime",
            _value(sahm),
            "Sahm real-time indicator >= 0.50",
            (_value(sahm) or -9) >= 0.50,
            percentile=sahm.get("percentile"),
            sample_size=sahm.get("sample_size"),
            source=sahm.get("source"),
        ),
        _signal(
            "unemployment_rate_level",
            _value(unrate),
            "unemployment rate >= 4.5% or rising >= 0.3pp over last three observations",
            (_value(unrate) or 0) >= 4.5 or (unrate_change or 0) >= 0.3,
            percentile=unrate.get("percentile"),
            sample_size=unrate.get("sample_size"),
            source=unrate.get("source"),
            note=f"3-observation change {unrate_change}",
        ),
        _signal(
            "payrolls_yoy",
            _value(payrolls),
            "payroll growth year-over-year <= 0%",
            (_value(payrolls) or 9) <= 0.0,
            percentile=payrolls.get("percentile"),
            sample_size=payrolls.get("sample_size"),
            source=payrolls.get("source"),
        ),
        _signal(
            "initial_claims_trend",
            claims_change_pct,
            "initial claims up >= 10% versus base observation",
            (claims_change_pct or -9) >= 10.0,
            percentile=claims.get("percentile"),
            sample_size=claims.get("sample_size"),
            source=claims.get("source"),
        ),
        _signal(
            "industrial_production_yoy",
            _value(indpro),
            "industrial production year-over-year <= 0%",
            (_value(indpro) or 9) <= 0.0,
            percentile=indpro.get("percentile"),
            sample_size=indpro.get("sample_size"),
            source=indpro.get("source"),
        ),
        _signal(
            "yield_curve_slope",
            _value(slope),
            "current 10Y-2Y slope < 0 (inverted)",
            (_value(slope) or 9) < 0.0,
            percentile=slope.get("percentile"),
            sample_size=slope.get("sample_size"),
            source=slope.get("source"),
        ),
        _signal(
            "credit_spread_stress",
            _value(hy),
            "high-yield OAS historical percentile >= 80%",
            (hy.get("percentile") or 0) >= 0.80,
            percentile=hy.get("percentile"),
            sample_size=hy.get("sample_size"),
            source=hy.get("source"),
        ),
        _signal(
            "financial_conditions_nfci",
            _value(nfci),
            "Chicago Fed NFCI > 0 (tighter than average)",
            (_value(nfci) or -9) > 0.0,
            percentile=nfci.get("percentile"),
            sample_size=nfci.get("sample_size"),
            source=nfci.get("source"),
        ),
        _signal(
            "cfnai_activity",
            _value(cfnai),
            "Chicago Fed CFNAI <= -0.70 (recessionary activity threshold)",
            (_value(cfnai) or 0) <= -0.70,
            percentile=cfnai.get("percentile"),
            sample_size=cfnai.get("sample_size"),
            source=cfnai.get("source"),
        ),
    ]
    triggered = sum(1 for signal in signals if signal["triggered"])
    return {
        "assessment": "current_recession_conditions",
        "band": _band(triggered, len(signals)),
        "triggered_count": triggered,
        "signal_count": len(signals),
        "signals": signals,
        "probability_published": False,
        "calibration_status": "observable_indicators_only; no out-of-sample probability calibration",
        "narrative": ("Assesses whether recessionary conditions are currently observable; not a probability forecast."),
    }


def _recession_forward(us: dict, horizon_months: int) -> dict:
    employment = us["employment"]
    activity = us["activity_and_demand"]
    rates = us["yield_curve_and_real_rates"]
    credit = us["credit_and_lending"]
    stress = us["financial_stress_and_liquidity"]
    recession = us["recession_indicators"]
    slope = rates["slope_10y_2y"]
    slope3m = rates["slope_10y_3m"]
    claims = employment["initial_claims"]
    payrolls = employment["payrolls_yoy"]
    indpro = activity["industrial_production_yoy"]
    hy = credit["hy_oas"]
    ig = credit["ig_oas"]
    baa = credit.get("baa_10y_spread", {})
    standards = credit["lending_standards_large_mid"]
    nfci = stress["nfci"]
    cfnai = recession["cfnai"]
    claims_pct = _change_pct(claims)
    payrolls_change = payrolls.get("change")
    industrial_change = indpro.get("change")
    signals = [
        _signal(
            "yield_curve_inversion",
            {"10y2y": _value(slope), "10y3m": _value(slope3m)},
            "10Y-2Y or 10Y-3M slope inverted or inverted for any of last 63 sessions",
            (_value(slope) or 9) < 0 or (_value(slope3m) or 9) < 0 or rates.get("inversion_days_3m", 0) > 0,
            percentile=slope.get("percentile"),
            sample_size=slope.get("sample_size"),
            source=slope.get("source"),
        ),
        _signal(
            "initial_claims_momentum",
            claims_pct,
            "initial claims momentum +10% or more versus base observation",
            (claims_pct or -9) >= 10.0,
            percentile=claims.get("percentile"),
            sample_size=claims.get("sample_size"),
            source=claims.get("source"),
        ),
        _signal(
            "credit_spreads_elevated",
            {"hy": _value(hy), "ig": _value(ig), "baa": _value(baa)},
            "HY OAS percentile >= 80%, Baa percentile >= 80%, or HY 3m change >= +0.5pp",
            (hy.get("percentile") or 0) >= 0.80
            or (baa.get("percentile") or 0) >= 0.80
            or (hy.get("change") or 0) >= 0.5,
            percentile=hy.get("percentile"),
            sample_size=hy.get("sample_size"),
            source=hy.get("source"),
        ),
        _signal(
            "financial_conditions_tight",
            _value(nfci),
            "NFCI > 0 or percentile >= 75%",
            (_value(nfci) or -9) > 0 or (nfci.get("percentile") or 0) >= 0.75,
            percentile=nfci.get("percentile"),
            sample_size=nfci.get("sample_size"),
            source=nfci.get("source"),
        ),
        _signal(
            "industrial_production_momentum",
            {"yoy": _value(indpro), "monthly_change": industrial_change},
            "industrial production YoY <= 0 or latest change < 0",
            (_value(indpro) or 9) <= 0 or (industrial_change or 0) < 0,
            percentile=indpro.get("percentile"),
            sample_size=indpro.get("sample_size"),
            source=indpro.get("source"),
        ),
        _signal(
            "payrolls_momentum",
            {"yoy": _value(payrolls), "monthly_change": payrolls_change},
            "payroll growth YoY <= 0 or latest change <= 0",
            (_value(payrolls) or 9) <= 0 or (payrolls_change or 0) <= 0,
            percentile=payrolls.get("percentile"),
            sample_size=payrolls.get("sample_size"),
            source=payrolls.get("source"),
        ),
        _signal(
            "lending_standards_tightening",
            _value(standards),
            "net percentage of banks tightening C&I standards > 0",
            (_value(standards) or -9) > 0,
            percentile=standards.get("percentile"),
            sample_size=standards.get("sample_size"),
            source=standards.get("source"),
        ),
        _signal(
            "activity_index",
            _value(cfnai),
            "CFNAI below -0.35 (below-trend growth)",
            (_value(cfnai) or 0) < -0.35,
            percentile=cfnai.get("percentile"),
            sample_size=cfnai.get("sample_size"),
            source=cfnai.get("source"),
        ),
    ]
    if horizon_months >= 12:
        signals.extend(
            [
                _signal(
                    "sahm_rule_warning",
                    _value(recession["sahm_realtime"]),
                    "Sahm real-time indicator >= 0.30 warning threshold",
                    (_value(recession["sahm_realtime"]) or -9) >= 0.30,
                    percentile=recession["sahm_realtime"].get("percentile"),
                    source=recession["sahm_realtime"].get("source"),
                ),
                _signal(
                    "consumer_demand_momentum",
                    _value(activity["real_pce_yoy"]),
                    "real PCE YoY <= 0%",
                    (_value(activity["real_pce_yoy"]) or 9) <= 0,
                    percentile=activity["real_pce_yoy"].get("percentile"),
                    source=activity["real_pce_yoy"].get("source"),
                ),
            ]
        )
    triggered = sum(1 for signal in signals if signal["triggered"])
    return {
        "assessment": f"recession_risk_{horizon_months}m",
        "horizon_months": horizon_months,
        "band": _band(triggered, len(signals), (1, 2, 4)),
        "triggered_count": triggered,
        "signal_count": len(signals),
        "signals": signals,
        "probability_published": False,
        "calibration_status": (
            "observable indicator stress band only; numerical probabilities require "
            "out-of-sample calibration against recession labels"
        ),
        "uncertainty": {
            "basis": "signal count and individual historical percentiles; no probability",
            "missing_indicators": ["manufacturers new orders not linked in this forward panel"],
        },
        "revision_rule": "Recompute at each release/vintage; do not overwrite prior dated results.",
    }


def _financial_stress(macro: dict, volatility: dict, sectors: dict) -> dict:
    us = macro["us"]
    credit = us["credit_and_lending"]
    stress = us["financial_stress_and_liquidity"]
    hy = credit["hy_oas"]
    ig = credit["ig_oas"]
    baa = credit.get("baa_10y_spread", {})
    standards = credit["lending_standards_large_mid"]
    nfci = stress["nfci"]
    stlfsi = stress["stlfsi4"]
    vix = volatility
    breadth = sectors["market_summary"]["breadth_above_200d"]
    signals = [
        _signal(
            "high_yield_credit_spread",
            _value(hy),
            "HY OAS percentile >= 80% or 3m change >= +0.5pp",
            (hy.get("percentile") or 0) >= 0.80 or (hy.get("change") or 0) >= 0.5,
            percentile=hy.get("percentile"),
            sample_size=hy.get("sample_size"),
            source=hy.get("source"),
        ),
        _signal(
            "investment_grade_credit_spread",
            _value(ig),
            "IG OAS percentile >= 80%",
            (ig.get("percentile") or 0) >= 0.80,
            percentile=ig.get("percentile"),
            sample_size=ig.get("sample_size"),
            source=ig.get("source"),
        ),
        _signal(
            "baa_10y_credit_spread",
            _value(baa),
            "Moody's Baa-10Y spread percentile >= 80% or 3m change >= +0.5pp",
            (baa.get("percentile") or 0) >= 0.80 or (baa.get("change") or 0) >= 0.5,
            percentile=baa.get("percentile"),
            sample_size=baa.get("sample_size"),
            source=baa.get("source"),
        ),
        _signal(
            "nfci_stress",
            _value(nfci),
            "NFCI > 0 or percentile >= 75%",
            (_value(nfci) or -9) > 0 or (nfci.get("percentile") or 0) >= 0.75,
            percentile=nfci.get("percentile"),
            sample_size=nfci.get("sample_size"),
            source=nfci.get("source"),
        ),
        _signal(
            "stlfsi_stress",
            _value(stlfsi),
            "St. Louis financial stress index > 0 or percentile >= 75%",
            (_value(stlfsi) or -9) > 0 or (stlfsi.get("percentile") or 0) >= 0.75,
            percentile=stlfsi.get("percentile"),
            sample_size=stlfsi.get("sample_size"),
            source=stlfsi.get("source"),
        ),
        _signal(
            "lending_standards_tightening",
            _value(standards),
            "net banks tightening C&I standards > 0",
            (_value(standards) or -9) > 0,
            percentile=standards.get("percentile"),
            sample_size=standards.get("sample_size"),
            source=standards.get("source"),
        ),
        _signal(
            "volatility_stress",
            vix.get("vix_close"),
            "VIX 3y percentile >= 75% or realized-vol percentile >= 75%",
            (vix.get("vix_percentile_3y") or 0) >= 0.75 or (vix.get("spx_realized_volatility_percentile") or 0) >= 0.75,
            percentile=vix.get("vix_percentile_3y"),
            sample_size=vix.get("historical_coverage", {}).get("vix_spx_sessions"),
        ),
        _signal(
            "market_breadth",
            breadth,
            "share of sectors above 200-day average <= 0.25",
            breadth <= 0.25,
            sample_size=sectors["market_summary"]["sector_count"],
            note="Sector breadth proxy using US sector ETFs",
        ),
    ]
    triggered = sum(1 for signal in signals if signal["triggered"])
    return {
        "assessment": "financial_system_stress",
        "band": _band(triggered, len(signals)),
        "triggered_count": triggered,
        "signal_count": len(signals),
        "signals": signals,
        "probability_published": False,
        "missing_components": [
            "ECB CISS financial stress indicator not yet integrated",
            "Correlation, liquidity and drawdown tape measures not yet integrated",
        ],
        "note": (
            "Separate from recession and market-loss panels; uses credit, liquidity, lending and volatility stress."
        ),
    }


def _market_correction_crash(volatility: dict, sectors: dict, macro: dict) -> dict:
    vix = volatility
    vx = vix.get("vix_futures", {})
    options = vix.get("vix_options", {})
    us = macro["us"]
    stress = us["financial_stress_and_liquidity"]
    nfci = stress["nfci"]
    drawdown = vix.get("spx_drawdown_from_peak")
    vix_percentile = vix.get("vix_percentile_3y")
    realized_percentile = vix.get("spx_realized_volatility_percentile")
    term_structure = vx.get("term_structure", {}) if isinstance(vx, dict) else {}
    options_turnover = options.get("turnover", {}) if isinstance(options, dict) else {}
    breadth = sectors["market_summary"]["breadth_above_200d"]
    signals = [
        _signal(
            "benchmark_drawdown",
            drawdown,
            "current SPX drawdown <= -5% (watch) / <= -10% (correction condition)",
            drawdown is not None and drawdown <= -0.05,
            percentile=vix.get("spx_drawdown_percentile"),
            sample_size=vix.get("historical_coverage", {}).get("vix_spx_sessions"),
        ),
        _signal(
            "vix_level_percentile",
            vix.get("vix_close"),
            "VIX trailing-3y percentile >= 75%",
            (vix_percentile or 0) >= 0.75,
            percentile=vix_percentile,
            sample_size=vix.get("historical_coverage", {}).get("vix_spx_sessions"),
        ),
        _signal(
            "realized_volatility_percentile",
            vix.get("spx_20d_realized_volatility_pct"),
            "20-day SPX realized volatility percentile >= 75%",
            (realized_percentile or 0) >= 0.75,
            percentile=realized_percentile,
            sample_size=vix.get("historical_coverage", {}).get("vix_spx_sessions"),
        ),
        _signal(
            "vix_fast_move",
            vix.get("vix_5d_change"),
            "VIX 5-day change >= +5 points",
            (vix.get("vix_5d_change") or 0) >= 5.0,
        ),
        _signal(
            "vx_term_structure",
            term_structure.get("second_minus_front"),
            "VX front/second term structure in backwardation (second < front)",
            (term_structure.get("second_minus_front") or 0) < 0,
            note="VX term structure unavailable reduces coverage"
            if not term_structure
            else "Standard monthly front vs second VX contract",
        ),
        _signal(
            "vix_options_activity",
            {
                "put_call_volume_ratio": options.get("put_call_volume_ratio"),
                "volume_vs_60s_median": options_turnover.get("volume_vs_60s_median"),
            },
            "put/call volume ratio >= 1.0 or volume >= 1.5x 60-session median",
            (options.get("put_call_volume_ratio") or 0) >= 1.0
            or (options_turnover.get("volume_vs_60s_median") or 0) >= 1.5,
            sample_size=options.get("sample_quality", {}).get("sessions"),
            note="VIX options daily aggregate only; expiry breakdown unavailable",
        ),
        _signal(
            "sector_breadth_weak",
            breadth,
            "share of sectors above 200-day average <= 0.35",
            breadth <= 0.35,
            sample_size=sectors["market_summary"]["sector_count"],
        ),
        _signal(
            "financial_conditions_stress",
            _value(nfci),
            "NFCI > 0 or percentile >= 75%",
            (_value(nfci) or -9) > 0 or (nfci.get("percentile") or 0) >= 0.75,
            percentile=nfci.get("percentile"),
            sample_size=nfci.get("sample_size"),
        ),
    ]
    triggered = sum(1 for signal in signals if signal["triggered"])
    crash_severe = sum(
        1
        for signal in signals
        if signal["triggered"]
        and (
            signal["name"]
            in (
                "vix_level_percentile",
                "realized_volatility_percentile",
                "vx_term_structure",
            )
            or (signal["name"] == "benchmark_drawdown" and drawdown is not None and drawdown <= -0.10)
        )
    )
    return {
        "assessment": "market_correction_and_crash_risk",
        "definitions": {
            "correction": "close at least 10% below current benchmark close within 63 sessions",
            "crash": "close at least 20% below current benchmark close within 126 sessions",
        },
        "correction_risk_band": _band(triggered, len(signals), (1, 2, 4)),
        "crash_risk_band": _band(crash_severe, len(signals), (1, 2, 3)),
        "triggered_count": triggered,
        "severe_triggered_count": crash_severe,
        "signal_count": len(signals),
        "signals": signals,
        "current_metrics": {
            "spx_drawdown_from_peak": drawdown,
            "vix_close": vix.get("vix_close"),
            "vix_percentile_3y": vix_percentile,
            "vix_5d_change": vix.get("vix_5d_change"),
            "spx_20d_realized_volatility_pct": vix.get("spx_20d_realized_volatility_pct"),
            "vx_term_structure": term_structure.get("structure"),
            "vix_options_put_call_ratio": options.get("put_call_volume_ratio"),
            "sector_breadth_above_200d": breadth,
        },
        "probability_published": False,
        "calibration_status": (
            "No numeric probability published; bands use observable stress conditions "
            "and historical percentiles. Out-of-sample calibration against threshold-loss labels is required first."
        ),
        "historical_coverage": vix.get("historical_coverage", {}),
        "uncertainty": {
            "sample_sufficient_for_3y_percentile": vix.get("historical_coverage", {}).get("percentile_3y_sufficient"),
            "percentile_basis": "3-year trailing history where sufficient; no probability",
        },
        "falsifiers": [
            "VIX and realized volatility fall back below 50th percentile with term structure in contango",
            "benchmark recovers above prior peak and breadth improves",
            "credit and liquidity stress indicators normalize",
        ],
    }


def build_risk_panels(macro: dict, volatility: dict, sectors: dict, as_of) -> dict:
    """Build separate recession, market-loss and financial-stress assessments."""
    us = macro["us"]
    return {
        "as_of": iso_utc(as_of),
        "separation_note": (
            "Recession conditions, forward recession risk, market correction/crash risk and "
            "financial stress are separate panels with different indicators and horizons; "
            "no numeric probabilities are published without calibration."
        ),
        "current_recession": _recession_current(us),
        "recession_risk_6m": _recession_forward(us, 6),
        "recession_risk_12m": _recession_forward(us, 12),
        "market_correction_crash": _market_correction_crash(volatility, sectors, macro),
        "financial_system_stress": _financial_stress(macro, volatility, sectors),
        "regional_independence": (
            "US risk panels use US series; Europe and Asia regional panels are built "
            "from their own sources and gaps are shown."
        ),
    }
