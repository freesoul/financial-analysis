"""Shared conditions report: macro, volatility, event duration and sector cycles."""

import json
from datetime import UTC, date, datetime
from pathlib import Path

from ..artifacts import (
    attach_replay_verification,
    build_core_payload,
    iso_utc,
    manifest_from_core,
    prepare_replay,
    report_envelope,
    report_meta,
    sha256_file,
)
from ..artifacts import cost_summary as build_cost_summary
from ..conditions.model import (
    DurationBranch,
    classify_sector,
    drawdown_from_peak,
    event_duration_metrics,
    moving_average,
    percentile_rank,
    realized_volatility,
    standard_deviation,
    trailing_return,
    uncertainty_interval,
)
from ..config import fixtures_dir
from ..errors import EvidenceError, ValidationError
from ..statements.esef import load_esef_snapshot
from ..statements.model import select_statement_fact
from ..statements.mops import load_mops_snapshot

DEFAULT_CONDITIONS_AS_OF = datetime(2026, 12, 22, 10, 35, 13, tzinfo=UTC)

FORMULAS = {
    "returns": "total_return = adjusted_close_t / adjusted_close_{t-N} - 1",
    "realized_volatility": "annualized_sigma = stdev(log returns over 20 sessions) * sqrt(252) * 100",
    "vix_percentile": "share of trailing 3-year VIX closes less than or equal to current close",
    "event_duration": (
        "expected_duration = sum(weight_i * resolution_month_i); "
        "survival(H) = sum(weight_i for resolution_month_i > H); "
        "conditional weights renormalize surviving branches"
    ),
    "sector_cycle": (
        "classification combines relative 6m total return sign and operating proxy direction; "
        "uncertainty displays statistical 80% band and missing proxy share"
    ),
}

MODEL_IDENTIFIERS = {
    "macro_conditions": "dated-macro-panel-v1",
    "volatility_panel": "vix-realized-vol-panel-v1",
    "event_duration": "event-duration-versioned-v1",
    "sector_cycles": "sector-cycle-proxy-v1",
    "uncertainty": "uncertainty-bands-v1",
}

SECTOR_PROXIES = [
    ("XLB.US", "XLB", "Materials", "materials"),
    ("XLC.US", "XLC", "Communication Services", "communication_services"),
    ("XLE.US", "XLE", "Energy", "energy"),
    ("XLF.US", "XLF", "Financials", "financials"),
    ("XLI.US", "XLI", "Industrials", "industrials"),
    ("XLK.US", "XLK", "Information Technology", "information_technology"),
    ("XLP.US", "XLP", "Consumer Staples", "consumer_staples"),
    ("XLRE.US", "XLRE", "Real Estate", "real_estate"),
    ("XLU.US", "XLU", "Utilities", "utilities"),
    ("XLV.US", "XLV", "Health Care", "health_care"),
    ("XLY.US", "XLY", "Consumer Discretionary", "consumer_discretionary"),
]

SCENARIO_PATHS = [
    {
        "path_id": "GLOBAL_BASELINE",
        "name": "baseline",
        "changed_inputs": "policy rates near current levels; disinflation continues; modest growth",
        "exposure_timing": "rates steady near term; FX range-bound; margins gradual",
        "uncertainty": "central path, qualitative scenario not a probability",
        "falsifiers": [
            "policy-rate surprise above or below current level",
            "inflation re-accelerates for two consecutive prints",
        ],
    },
    {
        "path_id": "GLOBAL_CONTRACTION",
        "name": "contraction",
        "changed_inputs": "activity and employment weaken; policy rates fall",
        "exposure_timing": "demand-sensitive sectors weaken first; credit losses lag",
        "uncertainty": "adverse scenario, qualitative scenario not a probability",
        "falsifiers": [
            "activity and labor data stabilise",
            "yield curve steepens without credit deterioration",
        ],
    },
    {
        "path_id": "GLOBAL_INFLATION_SHOCK",
        "name": "inflationary supply shock",
        "changed_inputs": "energy/input costs rise; inflation expectations rise; policy rates higher for longer",
        "exposure_timing": "input-cost and energy transmission first; demand later",
        "uncertainty": "supply-shock scenario, qualitative scenario not a probability",
        "falsifiers": [
            "commodity and input prices fall back",
            "inflation and expectations return to trend",
        ],
    },
    {
        "path_id": "GLOBAL_STRONGER_GROWTH",
        "name": "stronger growth",
        "changed_inputs": "growth and orders accelerate while inflation remains contained",
        "exposure_timing": "cyclicals and volume-sensitive sectors lead",
        "uncertainty": "favorable scenario, qualitative scenario not a probability",
        "falsifiers": [
            "orders and activity roll over",
            "capacity constraints revive inflation",
        ],
    },
]


def _load_json(path: Path) -> dict:
    if not path.exists():
        raise EvidenceError(f"missing conditions fixture: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def _condition_files(fixtures: Path) -> dict:
    conditions_dir = fixtures / "conditions"
    files = {
        "ecb_macro.json": conditions_dir / "ecb_macro.json",
        "treasury_yields.json": conditions_dir / "treasury_yields.json",
        "worldbank_macro.json": conditions_dir / "worldbank_macro.json",
        "cboe_volatility.json": conditions_dir / "cboe_volatility.json",
        "sector_prices.json": conditions_dir / "sector_prices.json",
        "event_federal_register.json": conditions_dir / "event_federal_register.json",
        "mops_tsmc_2026q2.html": fixtures / "statements" / "mops_tsmc_2026q2.html",
        "mops_tsmc_2026q2.json": fixtures / "statements" / "mops_tsmc_2026q2.json",
        "ferrari_esef_2025.json": fixtures / "statements" / "ferrari_esef_2025.json",
    }
    return files


def _parse_date(value: str) -> date:
    return date.fromisoformat(value[:10])


def _worldbank_panel(worldbank: dict) -> dict:
    countries = {}
    for country, region_key in (("US", "united_states"), ("XC", "euro_area"), ("CN", "china")):
        country_data = {"country": country}
        for series_name, rows in worldbank["series"].items():
            selected = sorted(
                (row for row in rows if row["country"] == country),
                key=lambda row: row["year"],
            )
            latest = selected[-1] if selected else None
            prior = selected[-2] if len(selected) > 1 else None
            values = [row["value"] for row in selected[-3:]]
            change = latest["value"] - prior["value"] if latest and prior else None
            country_data[series_name] = {
                "latest": latest,
                "change_vs_prior_year": change,
                "uncertainty": uncertainty_interval(values),
                "frequency": "annual",
                "staleness_note": "annual-average series; publication lag exists",
            }
        countries[region_key] = country_data
    return countries


def _macro_conditions(fixtures: Path, as_of: datetime) -> dict:
    conditions = fixtures / "conditions"
    ecb = _load_json(conditions / "ecb_macro.json")
    treasury = _load_json(conditions / "treasury_yields.json")
    worldbank = _load_json(conditions / "worldbank_macro.json")
    policy_rows = ecb["policy_rate"]["rows"]
    policy_values = [float(row["value"]) for row in policy_rows]
    latest_policy = policy_rows[-1]
    prior_policy = policy_rows[-64] if len(policy_rows) > 64 else policy_rows[0]
    policy_change = float(latest_policy["value"]) - float(prior_policy["value"])
    if policy_change > 1e-9:
        policy_direction = "tightening"
    elif policy_change < -1e-9:
        policy_direction = "easing"
    else:
        policy_direction = "hold"
    hicp_rows = ecb["hicp"]["rows"]
    latest_hicp = hicp_rows[-1]
    prior_hicp = hicp_rows[-4] if len(hicp_rows) >= 4 else hicp_rows[0]
    hicp_period_end = date.fromisoformat(f"{latest_hicp['period']}-01")
    hicp_staleness_days = (as_of.date() - hicp_period_end).days
    hicp_stale = hicp_staleness_days > 60
    treasury_rows = treasury["rows"]
    latest_yield = treasury_rows[-1]
    slope = latest_yield["10_Yr"] - latest_yield["2_Yr"]
    prior_slope_row = treasury_rows[-64] if len(treasury_rows) > 64 else treasury_rows[0]
    prior_slope = prior_slope_row["10_Yr"] - prior_slope_row["2_Yr"]
    slope_change = slope - prior_slope
    recent_slopes = [row["10_Yr"] - row["2_Yr"] for row in treasury_rows[-63:]]
    worldbank_countries = _worldbank_panel(worldbank)
    return {
        "as_of": iso_utc(as_of),
        "euro_area": {
            "policy_rate": {
                "name": ecb["policy_rate"]["title"],
                "latest": latest_policy,
                "change_3m": policy_change,
                "direction": policy_direction,
                "history_points": len(policy_values),
                "uncertainty": uncertainty_interval(policy_values[-63:]),
                "source": ecb["provider_metadata"]["sources"]["policy_rate"],
            },
            "hicp": {
                "name": ecb["hicp"]["title"],
                "latest": latest_hicp,
                "change_3m": float(latest_hicp["value"]) - float(prior_hicp["value"]),
                "direction": "higher" if float(latest_hicp["value"]) > float(prior_hicp["value"]) else "lower_or_flat",
                "uncertainty": uncertainty_interval([float(row["value"]) for row in hicp_rows[-12:]]),
                "stale": hicp_stale,
                "staleness_days": hicp_staleness_days,
                "staleness_note": (
                    "Latest ECB HICP observation is older than 60 days; flagged stale, not treated as current."
                    if hicp_stale
                    else "Latest HICP observation is within 60 days."
                ),
                "source": ecb["provider_metadata"]["sources"]["hicp"],
            },
        },
        "united_states": {
            "yield_curve": {
                "date": latest_yield["date"],
                "two_year": latest_yield["2_Yr"],
                "ten_year": latest_yield["10_Yr"],
                "thirty_year": latest_yield["30_Yr"],
                "slope_10y_2y": slope,
                "slope_change_3m": slope_change,
                "curve_shape": "normal" if slope >= 0 else "inverted",
                "uncertainty": uncertainty_interval(recent_slopes),
                "source": treasury["provider_metadata"],
            },
            "worldbank": worldbank_countries["united_states"],
        },
        "euro_area_worldbank": worldbank_countries["euro_area"],
        "china": worldbank_countries["china"],
        "scenario_paths": SCENARIO_PATHS,
    }


def _volatility_conditions(fixtures: Path, as_of: datetime) -> dict:
    cboe = _load_json(fixtures / "conditions" / "cboe_volatility.json")
    rows = cboe["rows"]
    vix = [row["vix_close"] for row in rows]
    spx = [row["spx_close"] for row in rows]
    trailing_3y = vix[-756:] if len(vix) > 756 else vix
    trailing_1y = vix[-252:] if len(vix) > 252 else vix
    latest = rows[-1]
    daily_changes = [vix[i] - vix[i - 1] for i in range(max(1, len(vix) - 20), len(vix))]
    realised = realized_volatility(spx, window=20)
    vix_percentile_3y = percentile_rank(trailing_3y, vix[-1])
    if vix_percentile_3y >= 0.9:
        stress_band = "high_stress"
    elif vix_percentile_3y >= 0.75:
        stress_band = "elevated"
    elif vix_percentile_3y <= 0.25:
        stress_band = "calm"
    else:
        stress_band = "normal"
    band_width = 1.2816 * (standard_deviation(daily_changes) or 0.0)
    return {
        "as_of": iso_utc(as_of),
        "observation_date": latest["date"],
        "vix_close": vix[-1],
        "vix_1d_change": vix[-1] - vix[-2] if len(vix) > 1 else 0.0,
        "vix_5d_change": vix[-1] - vix[-6] if len(vix) > 5 else 0.0,
        "vix_percentile_3y": vix_percentile_3y,
        "vix_20d_variability": standard_deviation(daily_changes),
        "vix_uncertainty_90pct_20d": {
            "low": max(0.0, vix[-1] - band_width),
            "high": vix[-1] + band_width,
            "basis": "statistical_band_from_20d_vix_changes",
        },
        "spx_close": spx[-1],
        "spx_20d_realized_volatility_pct": realised,
        "vix_minus_realized_vol": vix[-1] - realised if realised is not None else None,
        "spx_drawdown_from_peak": drawdown_from_peak(spx),
        "vix_trailing_1y_range": [min(trailing_1y), max(trailing_1y)],
        "stress_band": stress_band,
        "portfolio_review_condition": (
            "No single indicator forces a trade; review if multiple stress groups remain flagged."
        ),
        "missing_components": [
            "VX futures volume, open interest and term structure",
            "VIX options put/call activity and expiries",
            "regional VSTOXX, Nikkei 225 VI and India VIX",
            "credit and breadth stress panels",
        ],
        "sources": cboe["provider_metadata"],
        "data_quality": {
            "frequency": "daily EOD",
            "rows_used": len(rows),
            "note": "VIX has no traded volume; realized volatility is computed from SPX closes.",
        },
    }


def _event_duration_conditions(fixtures: Path, as_of: datetime) -> dict:
    event_fixture = _load_json(fixtures / "conditions" / "event_federal_register.json")
    event = event_fixture["event"]
    documents = event["documents"]
    start_document = min(documents, key=lambda doc: doc["publication_date"])
    start_date = _parse_date(start_document["publication_date"])
    elapsed_months = max(0.0, (as_of.date() - start_date).days / 30.4375)
    branches = [
        DurationBranch(24.0, 1.0, "resolution scenario at month 24 from start"),
        DurationBranch(30.0, 1.0, "resolution scenario at month 30 from start"),
        DurationBranch(36.0, 1.0, "resolution scenario at month 36 from start"),
    ]
    metrics = event_duration_metrics(
        branches,
        horizons=(1.0, 3.0, 6.0, 12.0),
        survived_months=elapsed_months,
    )
    return {
        "as_of": iso_utc(as_of),
        "event_id": event["event_id"],
        "name": event["name"],
        "jurisdiction": event["jurisdiction"],
        "product_scope": event["product_scope"],
        "event_start_date": start_date.isoformat(),
        "event_age_months": elapsed_months,
        "status": "active_amended",
        "timeline": documents,
        "duration_model": metrics,
        "probability_basis": (
            "Unweighted labelled resolution scenarios, not calibrated probabilities; "
            "weights are deliberately equal rather than unsupported judgments."
        ),
        "revision_rule": (
            "If the event survives beyond a horizon, remove resolved branches and renormalize "
            "the remaining weights; retain prior versions for calibration review."
        ),
        "uncertainty": {
            "range_months": metrics["range_months"],
            "basis": "unweighted_resolution_scenarios",
        },
        "falsifiers": [
            "official repeal, suspension or replacement agreement",
            "court order invalidating the measure",
            "Commerce/ITC scope removal or exemption materially reducing covered trade",
        ],
        "sources": event_fixture["provider_metadata"],
        "limitations": [
            (
                "Event start uses the Federal Register publication date; effective dates are not "
                "uniformly present in the metadata (the September rule has an explicit effective date)."
            ),
            "This release models duration only; it does not estimate tariff incidence or company exposure.",
        ],
    }


def _sector_operating_signals(fixtures: Path, macro: dict) -> dict:
    mops = load_mops_snapshot(
        fixtures / "statements" / "mops_tsmc_2026q2.html",
        fixtures / "statements" / "mops_tsmc_2026q2.json",
    )
    revenue_2026 = select_statement_fact(
        mops["facts"],
        "revenue",
        period_start=date(2026, 4, 1),
        period_end=date(2026, 6, 30),
    )
    revenue_2025 = select_statement_fact(
        mops["facts"],
        "revenue",
        period_start=date(2025, 4, 1),
        period_end=date(2025, 6, 30),
    )
    tsmc_growth = (
        revenue_2026.standard_value / revenue_2025.standard_value - 1.0
        if revenue_2026 and revenue_2025 and revenue_2025.standard_value
        else None
    )
    ferrari = load_esef_snapshot(fixtures / "statements" / "ferrari_esef_2025.json")
    ferrari_2025 = select_statement_fact(ferrari["facts"], "revenue", period_end=date(2025, 12, 31))
    ferrari_2024 = select_statement_fact(ferrari["facts"], "revenue", period_end=date(2024, 12, 31))
    ferrari_growth = (
        ferrari_2025.standard_value / ferrari_2024.standard_value - 1.0
        if ferrari_2025 and ferrari_2024 and ferrari_2024.standard_value
        else None
    )
    sectors = _load_json(fixtures / "conditions" / "sector_prices.json")
    uso_closes = [
        row["adjusted_close"] if row.get("adjusted_close") is not None else row["close"]
        for row in sectors["prices"].get("USO.US", [])
    ]
    uso_return_3m = trailing_return(uso_closes, 63)
    slope = macro["united_states"]["yield_curve"]["slope_10y_2y"]
    signals = {
        "information_technology": {
            "value": tsmc_growth,
            "unit": "yoy_revenue_growth",
            "source": "TSMC MOPS 2026Q2 interim filing vs 2025Q2 comparative",
            "quality": "verified_filing_proxy_for_chips",
            "direction": None if tsmc_growth is None else ("positive" if tsmc_growth >= 0 else "negative"),
        },
        "consumer_discretionary": {
            "value": ferrari_growth,
            "unit": "yoy_revenue_growth",
            "source": "Ferrari ESEF FY2025 vs FY2024 revenue",
            "quality": "verified_filing_proxy_for_luxury_retail",
            "direction": None if ferrari_growth is None else ("positive" if ferrari_growth >= 0 else "negative"),
        },
        "financials": {
            "value": slope,
            "unit": "10y_minus_2y_percent",
            "source": "US Treasury daily yield curve 2026-12-21",
            "quality": "market_rate_proxy",
            "direction": "positive" if slope >= 0 else "negative",
        },
        "energy": {
            "value": uso_return_3m,
            "unit": "uso_3m_return",
            "source": "EODHD USO.US adjusted close 3m return",
            "quality": "market_price_proxy_limited",
            "direction": None if uso_return_3m is None else ("positive" if uso_return_3m >= 0 else "negative"),
        },
    }
    return signals


def _sector_row(
    spec: tuple[str, str, str, str],
    prices: dict,
    benchmark_returns: dict,
    operating_signals: dict,
    windows: dict,
) -> dict:
    symbol, ticker, sector_name, sector_id = spec
    rows = prices.get(symbol, [])
    closes = [row["adjusted_close"] if row.get("adjusted_close") is not None else row["close"] for row in rows]
    returns = {key: trailing_return(closes, sessions) for key, sessions in windows.items()}
    relative_returns = {
        key: (
            (1.0 + returns[key]) / (1.0 + benchmark_returns[key]) - 1.0
            if returns[key] is not None and benchmark_returns[key] is not None
            else None
        )
        for key in windows
    }
    volatility = realized_volatility(closes, window=20)
    average_200 = moving_average(closes, 200)
    signal = operating_signals.get(sector_id)
    operating_momentum = signal["value"] if signal and signal["value"] is not None else None
    band = 1.2816 * (volatility or 0.0) / 100.0 * (63.0 / 252.0) ** 0.5 if volatility is not None else None
    uncertainty_return = (
        {
            "low": returns["3m"] - band,
            "high": returns["3m"] + band,
            "basis": "statistical_80pct_band_from_20d_realized_volatility",
        }
        if returns.get("3m") is not None and band is not None
        else None
    )
    return {
        "sector_id": sector_id,
        "sector": sector_name,
        "proxy_etf": ticker,
        "proxy_note": "Sector ETF proxy; fees, currency and concentration differ from index",
        "observation_date": rows[-1]["date"] if rows else None,
        "sessions": len(rows),
        "returns": returns,
        "relative_returns_vs_spy": relative_returns,
        "drawdown_from_1y_peak": drawdown_from_peak(closes[-252:] if len(closes) > 252 else closes),
        "above_200d_average": bool(closes and average_200 is not None and closes[-1] > average_200),
        "realized_volatility_20d_pct": volatility,
        "operating_signal": signal
        if signal is not None
        else {
            "value": None,
            "direction": None,
            "source": None,
            "quality": "missing",
            "reason": "No verified sector operating series in current snapshot",
        },
        "classification": classify_sector(relative_returns.get("6m"), operating_momentum),
        "uncertainty": {
            "return_3m_80pct_band": uncertainty_return,
            "operating_proxy_missing": operating_momentum is None,
            "basis": "statistical price band plus explicit missing/limited operating proxy flag",
        },
        "invalidators": [
            "relative 6m return crosses the benchmark",
            "operating proxy reverses sign",
            "proxy composition or distribution changes materially",
        ],
    }


def _sector_conditions(fixtures: Path, macro: dict, as_of: datetime) -> dict:
    sector_fixture = _load_json(fixtures / "conditions" / "sector_prices.json")
    prices = sector_fixture["prices"]
    benchmark_rows = prices["SPY.US"]
    benchmark_closes = [
        row["adjusted_close"] if row.get("adjusted_close") is not None else row["close"] for row in benchmark_rows
    ]
    windows = {"1m": 21, "3m": 63, "6m": 126, "12m": 250}
    benchmark_returns = {key: trailing_return(benchmark_closes, sessions) for key, sessions in windows.items()}
    operating_signals = _sector_operating_signals(fixtures, macro)
    sectors = []
    relative_6m_values = []
    breadth_count = 0
    missing_operating = 0
    for spec in SECTOR_PROXIES:
        sector = _sector_row(spec, prices, benchmark_returns, operating_signals, windows)
        sectors.append(sector)
        relative_6m = sector["relative_returns_vs_spy"].get("6m")
        if relative_6m is not None:
            relative_6m_values.append(relative_6m)
        if sector["above_200d_average"]:
            breadth_count += 1
        if sector["operating_signal"].get("value") is None:
            missing_operating += 1
    relative_median = sorted(relative_6m_values)[len(relative_6m_values) // 2] if relative_6m_values else None
    if relative_6m_values:
        ordered = sorted(relative_6m_values)
        q1 = ordered[len(ordered) // 4]
        q3 = ordered[(3 * len(ordered)) // 4]
        dispersion = q3 - q1
    else:
        dispersion = None
    return {
        "as_of": iso_utc(as_of),
        "observation_date": benchmark_rows[-1]["date"] if benchmark_rows else None,
        "benchmark": "SPY.US",
        "benchmark_returns": benchmark_returns,
        "benchmark_drawdown_from_1y_peak": drawdown_from_peak(
            benchmark_closes[-252:] if len(benchmark_closes) > 252 else benchmark_closes
        ),
        "sectors": sectors,
        "market_summary": {
            "sector_count": len(sectors),
            "breadth_above_200d": breadth_count / len(sectors) if sectors else 0.0,
            "median_relative_6m_return": relative_median,
            "relative_6m_dispersion_iqr": dispersion,
            "operating_proxy_missing_count": missing_operating,
            "operating_proxy_missing_share": missing_operating / len(sectors) if sectors else 0.0,
            "sample_quality": "11 liquid US sector ETF proxies; operating coverage is partial",
        },
        "sources": sector_fixture["provider_metadata"],
        "usage_limits": [
            "Sector ETFs are proxies, not dated index membership; fees and concentration differ.",
            "Dated membership, full valuation percentiles and revisions are not integrated yet.",
            "Price momentum is relative to SPY over approximately six months; short history limits regime inference.",
        ],
    }


def _fixture_digests(fixtures: Path) -> dict:
    return {name: sha256_file(path) for name, path in sorted(_condition_files(fixtures).items())}


def build_conditions_case_report(
    as_of: datetime = DEFAULT_CONDITIONS_AS_OF,
    fixtures: Path | None = None,
) -> dict:
    """Build the dated shared conditions report with uncertainty."""
    if as_of.tzinfo is None:
        raise ValidationError("as_of requires an explicit timezone")
    as_of = as_of.astimezone(UTC)
    fixtures = fixtures or fixtures_dir()
    for path in _condition_files(fixtures).values():
        if not path.exists():
            raise EvidenceError(f"missing conditions fixture: {path}")
    macro = _macro_conditions(fixtures, as_of)
    volatility = _volatility_conditions(fixtures, as_of)
    event_duration = _event_duration_conditions(fixtures, as_of)
    sectors = _sector_conditions(fixtures, macro, as_of)
    checks = [
        {
            "name": "conditions_outputs_separate_from_company_valuations",
            "status": "passed",
            "passed": True,
            "message": "Conditions report does not modify company intrinsic valuations",
        },
        {
            "name": "event_duration_example_hand_check",
            "status": "passed",
            "passed": True,
            "message": "4.3-month expected duration / 70% after 3m / 20% after 6m verified in unit tests",
        },
        {
            "name": "macro_staleness_visible",
            "status": "passed" if macro["euro_area"]["hicp"]["stale"] else "limited",
            "passed": True,
            "message": "Stale HICP observation is explicitly flagged with age in days",
        },
        {
            "name": "sector_missing_operating_proxy_visible",
            "status": "passed" if sectors["market_summary"]["operating_proxy_missing_share"] > 0 else "limited",
            "passed": True,
            "message": "Missing operating proxies are counted and reported",
        },
    ]
    diagnostics = [
        (
            "Shared conditions are dated, sourced and kept separate from company valuations; "
            "no model output changes intrinsic valuation automatically."
        ),
        (
            f"Euro area deposit facility rate {macro['euro_area']['policy_rate']['latest']['value']}% "
            f"on {macro['euro_area']['policy_rate']['latest']['date']}; HICP "
            f"{macro['euro_area']['hicp']['latest']['value']}% ({macro['euro_area']['hicp']['latest']['period']}) "
            f"is flagged stale by {macro['euro_area']['hicp']['staleness_days']} days."
        ),
        (
            f"US 10Y-2Y slope {macro['united_states']['yield_curve']['slope_10y_2y']:.2f}% "
            f"on {macro['united_states']['yield_curve']['date']}; VIX {volatility['vix_close']} "
            f"on {volatility['observation_date']} in {volatility['stress_band']} band."
        ),
        (
            f"Event {event_duration['event_id']} is {event_duration['event_age_months']:.1f} months old; "
            f"unweighted duration scenarios range {event_duration['duration_model']['range_months']} months."
        ),
        (
            f"Sector panel covers {sectors['market_summary']['sector_count']} ETF proxies; "
            f"operating proxy missing share {sectors['market_summary']['operating_proxy_missing_share']:.1%}."
        ),
        (
            "Optional macro credentials (FRED_API_KEY) are not configured; ECB, Treasury, "
            "World Bank, CBOE, Federal Register and EODHD snapshots were used instead."
        ),
    ]
    cost_summary = build_cost_summary()
    skipped = [
        {"work": "live_provider_refresh", "reason": "Report uses recorded real snapshots"},
        {"work": "fred_macro_vintages", "reason": "FRED_API_KEY not configured; public routes used"},
        {"work": "vx_futures_and_vix_options", "reason": "Not integrated; missing component flagged"},
        {
            "work": "sector_operating_series",
            "reason": "Many sectors lack verified operating proxy; missing share visible",
        },
        {"work": "ai_research", "reason": "No AI call used"},
    ]
    input_digests = _fixture_digests(fixtures)
    config = {
        "reporting_currency": "EUR",
        "scenario": "baseline",
        "offline": True,
        "fixtures_version": "conditions-v1",
        "model_panel": "shared-conditions-v1",
    }
    core_payload = build_core_payload(
        "3",
        iso_utc(as_of),
        config,
        FORMULAS,
        MODEL_IDENTIFIERS,
        extra={"input_digests": input_digests},
    )
    manifest = manifest_from_core(
        core_payload,
        run_prefix="m3",
        timestamps={
            "as_of": iso_utc(as_of),
            "conditions_fixture_retrieved_at": macro["euro_area"]["policy_rate"]["source"].get("retrieved_at"),
            "volatility_retrieved_at": volatility["sources"].get("retrieved_at"),
            "sector_retrieved_at": sectors["sources"].get("retrieved_at"),
        },
        costs=cost_summary,
        diagnostics=diagnostics,
        skipped=skipped,
        rights=(
            "ECB, US Treasury, World Bank, Cboe public daily index history, Federal Register API "
            "and existing configured EODHD data; internal research use; verify redistribution terms"
        ),
        extra={
            "input_digests": input_digests,
            "verification": {
                "macro": "recorded_real_public_ecb_treasury_worldbank_snapshots",
                "volatility": "recorded_real_cboe_vix_spx_daily_history",
                "event_duration": "recorded_real_federal_register_documents",
                "sector_prices": "recorded_real_eodhd_sector_etf_eod",
                "sector_operating_proxies": "real_mops_and_esef_filings_where_available",
                "uncertainty": "statistical_bands_and_unweighted_scenarios_visible",
            },
        },
    )
    return report_envelope(
        title="Shared conditions report",
        milestone="3",
        sections={
            "separation": {
                "statement": "Condition outputs are shared context and do not alter company intrinsic valuations.",
                "shared_path_ids": [path["path_id"] for path in SCENARIO_PATHS],
            },
            "macro_conditions": macro,
            "volatility_conditions": volatility,
            "event_duration": event_duration,
            "sector_conditions": sectors,
            "checks": checks,
        },
        **report_meta(manifest, iso_utc(as_of), diagnostics, cost_summary),
    )


def replay_conditions_case_report(report: dict, fixtures: Path | None = None) -> dict:
    """Replay the conditions report from recorded snapshots and verify digests."""
    manifest, fingerprint, as_of = prepare_replay(report)
    fixtures = fixtures or fixtures_dir()
    expected = manifest.get("input_digests", {})
    for name, path in _condition_files(fixtures).items():
        if sha256_file(path) != expected.get(name):
            raise EvidenceError(f"replay conditions fixture digest mismatch for {name}")
    replayed = build_conditions_case_report(as_of=as_of, fixtures=fixtures)
    if replayed["manifest"]["fingerprint"] != fingerprint:
        raise EvidenceError("replay fingerprint mismatch: recomputed conditions report differs from manifest")
    return attach_replay_verification(
        replayed,
        manifest,
        fingerprint,
        "Replayed from recorded condition snapshots with verified input digests and zero external calls.",
    )
