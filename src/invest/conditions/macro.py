"""Regional macro condition panels with freshness fallbacks and scenario paths."""

from datetime import date, datetime

from ..artifacts import iso_utc
from .model import uncertainty_interval
from .series import summarize_series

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


def _source(fred_doc: dict, series_id: str) -> dict:
    sources = fred_doc.get("provider_metadata", {}).get("sources", {})
    source = sources.get(series_id, {})
    return {
        "provider": "FRED",
        "series_id": series_id,
        "source_url": source.get("observations_url"),
        "retrieved_at": source.get("retrieved_at"),
        "sha256": source.get("observations_sha256"),
    }


def _summary(fred_doc: dict, series_id: str, as_of: datetime, **kwargs) -> dict:
    series = fred_doc.get("series", {}).get(series_id)
    if series is None:
        return {
            "series_id": series_id,
            "status": "missing",
            "reason": "series absent from recorded FRED snapshot",
        }
    return summarize_series(series, as_of=as_of, source=_source(fred_doc, series_id), **kwargs)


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


def _inversion_days(series: dict, as_of: datetime, lookback: int = 63) -> int:
    dates = series.get("dates", [])
    values = series.get("values", [])
    selected = [
        float(value)
        for date_raw, value in zip(dates, values, strict=True)
        if date.fromisoformat(str(date_raw)[:10]) <= as_of.date()
    ]
    return sum(1 for value in selected[-lookback:] if value < 0)


def _ecb_policy_and_hicp(ecb: dict, fred_doc: dict, as_of: datetime) -> dict:
    policy_rows = [row for row in ecb["policy_rate"]["rows"] if date.fromisoformat(row["date"]) <= as_of.date()]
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
    policy_summary = {
        "series_id": "ECB.DFR",
        "title": ecb["policy_rate"]["title"],
        "unit": "percent",
        "value": float(latest_policy["value"]),
        "date": latest_policy["date"],
        "previous_value": float(prior_policy["value"]),
        "previous_date": prior_policy["date"],
        "change": policy_change,
        "change_3m": policy_change,
        "change_basis": "about 3 months of daily observations",
        "direction": policy_direction,
        "percentile": None,
        "percentile_sufficient": False,
        "sample_size": len(policy_values),
        "percentile_note": "ECB DFR snapshot retains 180 recent observations only; no long percentile",
        "last_three": policy_rows[-3:],
        "freshness": {
            "age_days": max(0, (as_of.date() - date.fromisoformat(latest_policy["date"])).days),
            "stale": False,
            "rule": "daily policy decision series",
        },
        "stale": False,
        "source": ecb["provider_metadata"]["sources"]["policy_rate"],
        "latest": latest_policy,
    }
    hicp_rows = ecb["hicp"]["rows"]
    hicp_dates = [f"{row['period']}-01" for row in hicp_rows]
    hicp_series = {
        "series_id": "ECB.HICP",
        "title": ecb["hicp"]["title"],
        "units": "% yoy",
        "frequency": "monthly",
        "last_updated": ecb["provider_metadata"]["sources"]["hicp"].get("retrieved_at"),
        "dates": hicp_dates,
        "values": [float(row["value"]) for row in hicp_rows],
    }
    primary = summarize_series(
        hicp_series,
        as_of=as_of,
        mode="level",
        source=ecb["provider_metadata"]["sources"]["hicp"],
    )
    primary.update(
        {
            "latest": hicp_rows[-1],
            "staleness_days": primary["freshness"]["age_days"],
            "staleness_note": (
                "Latest ECB HICP observation is older than 90 days; flagged stale."
                if primary["stale"]
                else "Latest HICP observation is within freshness window."
            ),
        }
    )
    # Preserve the old 3m comparison on primary while adding fallback selection.
    prior_hicp = hicp_rows[-4] if len(hicp_rows) >= 4 else hicp_rows[0]
    primary["change_3m"] = float(hicp_rows[-1]["value"]) - float(prior_hicp["value"])
    primary["direction"] = "higher" if primary["change_3m"] > 0 else "lower_or_flat"
    fallback = _summary(fred_doc, "CP0000EZ19M086NEST", as_of, mode="yoy")
    fallback["fallback_role"] = "Euro area HICP index YoY computed from FRED CP0000EZ19M086NEST"
    if not primary["stale"]:
        selected = primary
        fallback_used = False
        selection_status = "primary_fresh"
    elif fallback.get("status") == "available" and not fallback.get("stale"):
        selected = fallback
        fallback_used = True
        selection_status = "primary_stale_fallback_fresh"
    elif fallback.get("status") == "available":
        selected = fallback
        fallback_used = True
        selection_status = "primary_stale_fallback_also_stale"
    else:
        selected = None
        fallback_used = False
        selection_status = "no_fresh_source"
    return {
        "policy_rate": policy_summary,
        "hicp": primary,
        "hicp_fallback": fallback,
        "hicp_selection": {
            "status": selection_status,
            "primary_stale": primary["stale"],
            "fallback_used": fallback_used,
            "fallback_reason": (
                "ECB HICP observation is stale beyond the frequency-aware freshness window"
                if primary["stale"]
                else None
            ),
            "selected": selected,
        },
    }


def build_regional_macro(
    fred_doc: dict,
    ecb: dict,
    worldbank: dict,
    treasury: dict,
    as_of: datetime,
) -> dict:
    """Build independent US, Europe, Asia and global macro condition panels."""
    worldbank_panel = _worldbank_panel(worldbank)
    us_inflation = {
        "headline_cpi_yoy": _summary(fred_doc, "CPIAUCSL", as_of, mode="yoy"),
        "core_cpi_yoy": _summary(fred_doc, "CPILFESL", as_of, mode="yoy"),
        "headline_pce_yoy": _summary(fred_doc, "PCEPI", as_of, mode="yoy"),
        "core_pce_yoy": _summary(fred_doc, "PCEPILFE", as_of, mode="yoy"),
    }
    us_employment = {
        "payrolls_yoy": _summary(fred_doc, "PAYEMS", as_of, mode="yoy"),
        "payrolls_level": _summary(fred_doc, "PAYEMS", as_of, mode="level"),
        "unemployment_rate": _summary(fred_doc, "UNRATE", as_of, mode="level"),
        "initial_claims": _summary(fred_doc, "ICSA", as_of, mode="level"),
        "job_openings": _summary(fred_doc, "JTSJOL", as_of, mode="level"),
        "average_weekly_hours": _summary(fred_doc, "AWHAETP", as_of, mode="level"),
    }
    us_activity = {
        "industrial_production_yoy": _summary(fred_doc, "INDPRO", as_of, mode="yoy"),
        "industrial_production_level": _summary(fred_doc, "INDPRO", as_of, mode="level"),
        "real_pce_yoy": _summary(fred_doc, "PCEC96", as_of, mode="yoy"),
        "nominal_pce_yoy": _summary(fred_doc, "PCE", as_of, mode="yoy"),
        "retail_sales_yoy": _summary(fred_doc, "RSAFS", as_of, mode="yoy"),
        "consumer_sentiment": _summary(fred_doc, "UMCSENT", as_of, mode="level"),
        "real_disposable_income_yoy": _summary(fred_doc, "DSPIC96", as_of, mode="yoy"),
    }
    slope_series = fred_doc["series"]["T10Y2Y"]
    slope_3m_series = fred_doc["series"]["T10Y3M"]
    us_rates = {
        "slope_10y_2y": _summary(fred_doc, "T10Y2Y", as_of, mode="level", change_days=90),
        "slope_10y_3m": _summary(fred_doc, "T10Y3M", as_of, mode="level", change_days=90),
        "inversion_days_3m": _inversion_days(slope_series, as_of),
        "inversion_days_3m_10y3m": _inversion_days(slope_3m_series, as_of),
        "ten_year_real_yield": _summary(fred_doc, "DFII10", as_of, mode="level", change_days=90),
    }
    us_credit = {
        "hy_oas": _summary(fred_doc, "BAMLH0A0HYM2", as_of, mode="level", change_days=90),
        "ig_oas": _summary(fred_doc, "BAMLC0A0CM", as_of, mode="level", change_days=90),
        "baa_10y_spread": _summary(fred_doc, "BAA10Y", as_of, mode="level", change_days=90),
        "lending_standards_large_mid": _summary(fred_doc, "DRTSCILM", as_of, mode="level"),
        "lending_standards_small": _summary(fred_doc, "DRTSCIS", as_of, mode="level"),
    }
    us_stress = {
        "nfci": _summary(fred_doc, "NFCI", as_of, mode="level", change_days=28),
        "stlfsi4": _summary(fred_doc, "STLFSI4", as_of, mode="level", change_days=28),
        "fed_balance_sheet": _summary(fred_doc, "WALCL", as_of, mode="level", change_days=90),
        "overnight_reverse_repo": _summary(fred_doc, "RRPONTSYD", as_of, mode="level", change_days=30),
    }
    us_recession = {
        "sahm_realtime": _summary(fred_doc, "SAHMREALTIME", as_of, mode="level"),
        "nber_recession_indicator": _summary(fred_doc, "USREC", as_of, mode="level"),
        "cfnai": _summary(fred_doc, "CFNAI", as_of, mode="level"),
    }
    europe = _ecb_policy_and_hicp(ecb, fred_doc, as_of)
    europe["worldbank"] = worldbank_panel["euro_area"]
    asia = {
        "china": {
            "worldbank": worldbank_panel["china"],
            "cpi_yoy": _summary(fred_doc, "CPALTT01CNM659N", as_of, mode="level"),
        },
        "japan": {
            "status": "insufficient_snapshot",
            "note": "Bank of Japan/Statistics Bureau Japan not integrated; no US proxy substituted",
        },
        "coverage_note": "Asia panel uses China plus regional market proxies; Japan macro remains a visible gap.",
    }
    treasury_rows = treasury["rows"]
    latest_yield = treasury_rows[-1]
    slope = latest_yield["10_Yr"] - latest_yield["2_Yr"]
    recent_slopes = [row["10_Yr"] - row["2_Yr"] for row in treasury_rows[-63:]]
    old_yield_curve = {
        "date": latest_yield["date"],
        "two_year": latest_yield["2_Yr"],
        "ten_year": latest_yield["10_Yr"],
        "thirty_year": latest_yield["30_Yr"],
        "slope_10y_2y": slope,
        "curve_shape": "normal" if slope >= 0 else "inverted",
        "uncertainty": uncertainty_interval(recent_slopes),
        "source": treasury["provider_metadata"],
    }
    return {
        "as_of": iso_utc(as_of),
        "us": {
            "region": "United States",
            "currency": "USD",
            "inflation": us_inflation,
            "employment": us_employment,
            "activity_and_demand": us_activity,
            "yield_curve_and_real_rates": us_rates,
            "credit_and_lending": us_credit,
            "financial_stress_and_liquidity": us_stress,
            "recession_indicators": us_recession,
            "source_note": "US macro series from FRED/ALFRED; US readings are not applied to other regions.",
        },
        "europe": {
            "region": "Europe / Euro area",
            "currency": "EUR",
            "policy_rate": europe["policy_rate"],
            "hicp": europe["hicp"],
            "hicp_fallback": europe["hicp_fallback"],
            "hicp_selection": europe["hicp_selection"],
            "worldbank": europe["worldbank"],
            "coverage_note": (
                "Euro area policy and HICP series; ECB HICP primary stale fallback selected from FRED index."
            ),
        },
        "asia": asia,
        "global": {
            "scope": "Cross-region comparison only; regional panels remain independent and no US proxy is universal.",
            "regional_availability": {
                "us": "rich_fred_panel",
                "europe": "ecb_and_fred_fallback_plus_worldbank",
                "asia": "china_worldbank_and_cpi; japan_gap",
            },
            "scenario_paths": SCENARIO_PATHS,
        },
        # Backward-compatible keys retained for existing consumers.
        "euro_area": {
            "policy_rate": europe["policy_rate"],
            "hicp": europe["hicp"],
            "hicp_fallback": europe["hicp_fallback"],
            "hicp_selection": europe["hicp_selection"],
        },
        "united_states": {
            "yield_curve": old_yield_curve,
            "worldbank": worldbank_panel["united_states"],
            "detailed": "See macro_conditions.us for the expanded FRED panel.",
        },
        "euro_area_worldbank": worldbank_panel["euro_area"],
        "china": worldbank_panel["china"],
        "scenario_paths": SCENARIO_PATHS,
    }
