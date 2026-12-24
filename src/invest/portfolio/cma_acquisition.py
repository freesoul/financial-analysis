# pylint: disable=line-too-long
"""Milestone 7.2 reliability — automatic capital market assumption acquisition.

Builds capital-market-assumption *anchors* from real, dated, sourced observations
where available, reusing the existing FRED (and ECB reference-FX) provider stack
and cache. Every input records its value, observation date, freshness, confidence,
provenance and economic rationale, and is classified as one of:

* ``observed`` — a direct provider observation (e.g. 10y Treasury yield);
* ``derived`` — computed from observations (e.g. equity earnings yield = 1/PE);
* ``forecast`` — an expectation series (e.g. 10y breakeven inflation);
* ``assumption`` — a subjective long-run assumption with rationale;
* ``fallback_default`` — a static default used only because a live observation was
  unavailable (explicitly labelled; never presented as current-market-informed).

The output feeds :func:`invest.portfolio.assumptions.build_capital_market_assumptions`
as `anchors`, so a default-only allocation can be distinguished from a
current-market-informed one (``sources_complete`` / ``all_observed`` flags and a
per-anchor ``data_class``).
"""

from __future__ import annotations

from datetime import date

# FRED series used for each anchor. (value transform in _derive_anchors)
FRED_SERIES = {
    "us_10y": "DGS10",
    "us_2y": "DGS2",
    "us_30y": "DGS30",
    "us_real_10y": "DFII10",
    "us_breakeven_10y": "T10YIE",
    "us_fed_funds": "FEDFUNDS",
    "us_hy_oas": "BAMLH0A0HYM2",
    "us_ig_oas": "BAMLC0A0CM",
    "us_cpi": "CPIAUCSL",
    "ecb_policy": "ECBDFR",
    "eur_hicp": "CP0000EZ19M086NEST",
    "de_10y": "IRLTLT01DEM156N",
    "eur_hy_oas": "BAMLHE00EHYIOAS",
    "sp500": "SP500",
    "usd_index": "DTWEXBGS",
}

# Maximum acceptable age (days) before an observation is called stale; frequency-aware.
MAX_AGE_DAYS = {
    "us_10y": 7,
    "us_2y": 7,
    "us_30y": 7,
    "us_real_10y": 7,
    "us_breakeven_10y": 7,
    "us_fed_funds": 45,
    "us_hy_oas": 7,
    "us_ig_oas": 7,
    "us_cpi": 70,
    "ecb_policy": 45,
    "eur_hicp": 70,
    "de_10y": 45,
    "eur_hy_oas": 7,
    "sp500": 7,
    "usd_index": 7,
}

# Subjective long-run assumptions (used for inputs without a clean observation and for
# the structural components of forward returns). Clearly classified as assumptions.
STRUCTURAL_ASSUMPTIONS = {
    "equity_growth_nominal": (0.045, "Long-run nominal earnings growth plus net buyback yield; not a forecast."),
    "credit_loss_rate": (0.004, "Long-run IG expected default x LGD; overridable."),
    "gold_real_return": (0.005, "Long-run gold real return above inflation (monetary premium); highly uncertain."),
    "commodity_real_return": (0.0, "Commodities have ~zero long-run real return (spot tracks inflation)."),
    "crypto_expected_return": (0.06, "No cashflow; defensible premium over cash with a wide band; highly uncertain."),
    "real_estate_cap_rate": (0.05, "Long-run rental cap rate; regional and levered differences excluded."),
    "real_estate_growth_real": (0.01, "Long-run real rent growth net of depreciation."),
    "equity_earnings_growth": (0.05, "Long-run nominal earnings growth anchor used to derive earnings yield when no PE is observed."),
}


def _fresh_class(age_days: int | None, max_age: int) -> str:
    if age_days is None:
        return "unknown"
    return "fresh" if age_days <= max_age else "stale"


def _confidence(data_class: str, fresh_class: str, series_age_days: int | None, max_age: int) -> str:
    if data_class in {"observed", "derived", "forecast"}:
        if fresh_class == "fresh":
            return "high"
        if data_class == "forecast":
            return "medium"
        return "medium"
    if data_class == "assumption":
        return "medium"
    return "low"


def _observe(fred, series_id: str, *, as_of: date) -> dict | None:
    """Fetch the latest non-missing observation for a FRED series as of ``as_of``."""
    try:
        obs, meta = fred.observations(series_id, observation_end=as_of.isoformat(), limit=10, sort_order="desc")
    except Exception:  # pylint: disable=broad-exception-caught
        return None
    rows = [row for row in (obs.get("observations") or []) if row.get("value") not in (".", "", None)]
    for row in rows:
        try:
            obs_date = date.fromisoformat(row["date"])
        except (ValueError, TypeError):
            continue
        if obs_date <= as_of:
            return {"series_id": series_id, "value": float(row["value"]), "date": row["date"], "title": meta.get("title"), "units": meta.get("units")}
    return None


def _entry(value, *, data_class: str, rationale: str, observation=None, source: str = "FRED", as_of: date | None = None, max_age_days: int = 7, derived_from=None, confidence_override=None) -> dict:
    obs_date = observation.get("date") if observation else None
    age_days = None
    if obs_date and as_of:
        try:
            age_days = (as_of - date.fromisoformat(obs_date)).days
        except (ValueError, TypeError):
            age_days = None
    fresh = _fresh_class(age_days, max_age_days)
    return {
        "value": value,
        "data_class": data_class,
        "observation_date": obs_date,
        "age_days": age_days,
        "freshness": fresh,
        "confidence": confidence_override or _confidence(data_class, fresh, age_days, max_age_days),
        "provenance": {"source": source, "series_id": (observation or {}).get("series_id"), "title": (observation or {}).get("title"), "derived_from": derived_from or []},
        "rationale": rationale,
    }


def acquire_cma_inputs(fred, *, as_of: date | None = None, observed: dict | None = None, http_get=None) -> dict:
    """Acquire dated macro/valuation observations and derive CMA anchors with provenance.

    ``observed`` optionally injects already-fetched observations keyed by anchor-series
    name (e.g. for offline tests); missing keys fall back to a live FRED fetch; if FRED
    is unavailable the anchor degrades to a clearly-labelled static default.
    """
    as_of = as_of or date.today()
    observations: dict[str, dict | None] = {}
    for name, series_id in FRED_SERIES.items():
        observations[name] = (observed or {}).get(name) if observed and name in observed else (_observe(fred, series_id, as_of=as_of) if fred is not None else None)

    def _val(name):
        obs = observations.get(name)
        return obs["value"] if obs else None

    def _mk(name, value, *, data_class, rationale, max_key=None, derived_from=None, source="FRED", confidence_override=None):
        max_age = MAX_AGE_DAYS.get(max_key or name, 7)
        return _entry(
            value,
            data_class=data_class,
            rationale=rationale,
            observation=observations.get(name),
            source=source,
            as_of=as_of,
            max_age_days=max_age,
            derived_from=derived_from,
            confidence_override=confidence_override,
        )

    inputs = {}

    # Cash / policy rates.
    if _val("ecb_policy") is not None:
        inputs["policy_rate"] = _mk("ecb_policy", round(_val("ecb_policy") / 100.0, 6), data_class="observed", rationale="ECB deposit facility rate (EUR short rate).", max_key="ecb_policy")
    elif _val("us_fed_funds") is not None:
        inputs["policy_rate"] = _mk(
            "us_fed_funds",
            round(_val("us_fed_funds") / 100.0, 6),
            data_class="observed",
            rationale="US fed funds used as cash-rate fallback (no EUR policy rate available).",
            max_key="us_fed_funds",
            confidence_override="medium",
        )
    else:
        inputs["policy_rate"] = _entry(0.02, data_class="fallback_default", rationale="Static cash-rate default (no live policy rate).", source="default", as_of=as_of, max_age_days=7)

    # Inflation: EUR HICP YoY (derived from index), else US CPI, else breakeven.
    inflation = _derive_inflation_yoy(fred, observations, as_of)
    if inflation is not None:
        inputs["inflation"] = inflation
    elif _val("us_breakeven_10y") is not None:
        inputs["inflation"] = _mk(
            "us_breakeven_10y",
            round(_val("us_breakeven_10y") / 100.0, 6),
            data_class="forecast",
            rationale="10y breakeven inflation as an expectation proxy (no CPI YoY available).",
            max_key="us_breakeven_10y",
            confidence_override="medium",
        )
    else:
        inputs["inflation"] = _entry(0.02, data_class="fallback_default", rationale="Static 2% inflation default.", source="default", as_of=as_of)

    # Government bond yield (10y): prefer EUR (German), else US.
    if _val("de_10y") is not None:
        inputs["govt_bond_yield"] = _mk(
            "de_10y", round(_val("de_10y") / 100.0, 6), data_class="observed", rationale="German 10y government yield (EUR risk-free proxy).", max_key="de_10y", confidence_override="medium"
        )
    elif _val("us_10y") is not None:
        inputs["govt_bond_yield"] = _mk(
            "us_10y", round(_val("us_10y") / 100.0, 6), data_class="observed", rationale="US 10y Treasury yield (no EUR 10y available).", max_key="us_10y", confidence_override="medium"
        )
    else:
        inputs["govt_bond_yield"] = _entry(0.03, data_class="fallback_default", rationale="Static 3% 10y yield default.", source="default", as_of=as_of)

    # Credit spread IG (EUR HY->IG proxy if only HY available; else US IG OAS).
    if _val("us_ig_oas") is not None:
        inputs["credit_spread_ig"] = _mk("us_ig_oas", round(_val("us_ig_oas") / 100.0, 6), data_class="observed", rationale="US IG corporate OAS.", max_key="us_ig_oas")
    elif _val("eur_hy_oas") is not None:
        # HY OAS overstates IG; use a documented fraction as a derived IG proxy (flagged derived).
        inputs["credit_spread_ig"] = _mk(
            "eur_hy_oas",
            round(_val("eur_hy_oas") / 100.0 * 0.45, 6),
            data_class="derived",
            rationale="EUR HY OAS scaled (x0.45) to an IG proxy (no direct IG OAS available); derived estimate.",
            max_key="eur_hy_oas",
            derived_from=["eur_hy_oas"],
            confidence_override="low",
        )
    else:
        inputs["credit_spread_ig"] = _entry(0.011, data_class="fallback_default", rationale="Static IG spread default.", source="default", as_of=as_of)

    # Equity earnings yield: 1/PE. Derive PE from S&P 500 level and a trailing-earnings anchor
    # if available; otherwise assume a long-run PE -> earnings yield (assumption, not observed).
    ey = _derive_earnings_yield(observations, as_of, http_get=http_get)
    inputs["equity_earnings_yield"] = ey

    # Real yield exposure (reported, not a direct anchor).
    if _val("us_real_10y") is not None:
        inputs["real_yield_10y"] = _mk("us_real_10y", round(_val("us_real_10y") / 100.0, 6), data_class="observed", rationale="US 10y TIPS real yield.", max_key="us_real_10y")

    # Structural assumptions (clearly classified).
    for key, (value, rationale) in STRUCTURAL_ASSUMPTIONS.items():
        inputs[key] = _entry(value, data_class="assumption", rationale=rationale, source="structural_assumption", as_of=as_of, max_age_days=3650, confidence_override="medium")

    # Summary of data quality.
    classes = [row["data_class"] for row in inputs.values()]
    observed_count = sum(1 for c in classes if c in {"observed", "derived", "forecast"})
    fallback_count = sum(1 for c in classes if c == "fallback_default")
    material = ("policy_rate", "inflation", "govt_bond_yield", "credit_spread_ig", "equity_earnings_yield")
    material_observed = sum(1 for k in material if inputs.get(k, {}).get("data_class") in {"observed", "derived", "forecast"})
    stale = [k for k, row in inputs.items() if row.get("freshness") == "stale"]
    reliability = _reliability_summary(inputs, material)
    return {
        "as_of": as_of.isoformat(),
        "inputs": inputs,
        "anchors": {k: row["value"] for k, row in inputs.items() if row.get("value") is not None},
        "reliability": reliability,
        "data_quality": {
            "observed_or_derived_count": observed_count,
            "fallback_default_count": fallback_count,
            "material_inputs_observed": f"{material_observed}/{len(material)}",
            "sources_complete": material_observed == len(material),
            # all_observed: strictly every input is a live observation/derived/forecast AND fresh (no assumption, no fallback).
            "all_observed": fallback_count == 0 and all(c in {"observed", "derived", "forecast"} for c in classes) and not stale,
            # a static default-only allocation must never be presented as current-market-informed.
            "has_any_observation": observed_count > 0,
            "stale_inputs": stale,
            "assumption_inputs": [k for k, row in inputs.items() if row.get("data_class") == "assumption"],
            "estimated_inputs": [k for k, row in inputs.items() if row.get("data_class") == "derived"],
        },
        "note": (
            "Anchors are real dated observations where available; estimated (derived), forecasts, structural "
            "assumptions and labelled fallback defaults are distinguished per input. all_observed is true only when "
            "every input is a fresh observation/derived/forecast with no assumption or fallback; current_market_informed "
            "requires at least one genuine live observation and is not claimed for a default-only set."
        ),
    }


def _reliability_summary(inputs: dict, material: tuple[str, ...]) -> dict:
    """Classify each input on the observed→fallback reliability ladder and summarise.

    Distinguishes: observed (direct, fresh), observed_stale (direct but past its max age),
    estimated (derived), forecast (expectation series), assumption (structural), and
    fallback (static default). Reports whether current equity valuation was actually
    observed, which is material for any equity-vs-bond attractiveness claim.
    """
    ladder = {}
    for key, row in inputs.items():
        dc = row.get("data_class")
        fresh = row.get("freshness")
        if dc == "observed" and fresh == "stale":
            level = "observed_stale"
        elif dc in {"observed", "derived", "forecast", "assumption", "fallback_default"}:
            level = {"observed": "observed", "derived": "estimated", "forecast": "forecast", "assumption": "assumption", "fallback_default": "fallback"}[dc]
        else:
            level = "unknown"
        ladder[key] = {
            "level": level,
            "data_class": dc,
            "freshness": fresh,
            "observation_date": row.get("observation_date"),
            "age_days": row.get("age_days"),
            "confidence": row.get("confidence"),
            "is_material": key in material,
        }
    counts = {}
    for info in ladder.values():
        counts[info["level"]] = counts.get(info["level"], 0) + 1
    ey = ladder.get("equity_earnings_yield", {})
    return {
        "levels": ladder,
        "counts": counts,
        "material_levels": {k: ladder[k]["level"] for k in material if k in ladder},
        "equity_valuation_observed": ey.get("level") in {"observed", "observed_stale", "estimated"},
        "equity_valuation_level": ey.get("level"),
        "stale": [k for k, v in ladder.items() if v["level"] == "observed_stale"],
        "assumptions": [k for k, v in ladder.items() if v["level"] == "assumption"],
        "fallbacks": [k for k, v in ladder.items() if v["level"] == "fallback"],
        "summary": (
            f"{counts.get('observed', 0)} observed-fresh, {counts.get('observed_stale', 0)} observed-stale, "
            f"{counts.get('estimated', 0)} estimated, {counts.get('forecast', 0)} forecast, {counts.get('assumption', 0)} structural assumption, "
            f"{counts.get('fallback', 0)} fallback. Equity valuation "
            + ("observed" if ey.get("level") in {"observed", "observed_stale", "estimated"} else "NOT observed (structural assumption)")
            + "."
        ),
    }


def _derive_inflation_yoy(fred, observations: dict, as_of: date) -> dict | None:
    for name, max_age in (("eur_hicp", 70), ("us_cpi", 70)):
        obs = observations.get(name)
        if not obs or not obs.get("value"):
            continue
        try:
            hist, _meta = fred.observations(FRED_SERIES[name], observation_end=as_of.isoformat(), limit=20, sort_order="desc")
        except Exception:  # pylint: disable=broad-exception-caught
            hist = None
        if hist:
            rows = [(r["date"], float(r["value"])) for r in hist.get("observations") or [] if r.get("value") not in (".", "", None)]
            # YoY from the same month a year earlier (12 monthly observations back).
            if len(rows) >= 13:
                latest_date, latest_val = rows[0]
                prior = rows[12]
                yoy = (latest_val / prior[1]) - 1.0 if prior[1] else None
                if yoy is not None:
                    return _entry(
                        round(yoy, 6),
                        data_class="derived",
                        rationale=f"YoY {name} from index ratio ({latest_date} vs {prior[0]}).",
                        observation={"series_id": FRED_SERIES[name], "date": latest_date, "title": obs.get("title")},
                        as_of=as_of,
                        max_age_days=max_age,
                        derived_from=[name],
                        confidence_override="high",
                    )
    return None


def _derive_earnings_yield(observations: dict, as_of: date, http_get=None) -> dict:
    """Equity earnings yield (1/PE): live-attempt, else a clearly labelled structural assumption.

    A free, current broad-market trailing P/E is not reliably available from the configured
    providers (FRED's free earnings-yield series end in the 1930s; Yahoo quoteSummary is
    rate-limited/auth-gated). We attempt a live read via ``http_get`` when supplied; if it
    fails we fall back to a documented long-run earnings yield classified as a *structural
    assumption* (never as observed). Callers must disclose when equity valuation was not
    observed.
    """
    if http_get is not None:
        live = _try_live_earnings_yield(http_get)
        if live is not None:
            return live
    return _entry(
        0.045,
        data_class="assumption",
        rationale="Long-run equity earnings yield (~1/22x) used as the valuation anchor; NOT a current observed PE (no free, reliable live index-earnings series is wired).",
        source="structural_assumption",
        as_of=as_of,
        max_age_days=3650,
        confidence_override="low",
    )


def _try_live_earnings_yield(http_get) -> dict | None:
    """Best-effort live trailing earnings yield from a broad-market ETF P/E via Yahoo.

    Returns an ``estimated`` (derived) entry on success, or None when the live source is
    unavailable/blocked — the caller then uses the labelled assumption. This never fabricates
    an observation: a failed or implausible read yields None.
    """
    try:
        pe = _yahoo_trailing_pe(http_get, "SPY")
    except Exception:  # pylint: disable=broad-exception-caught
        pe = None
    if not pe or not 5.0 <= float(pe) <= 60.0:
        return None
    return _entry(
        round(1.0 / float(pe), 6),
        data_class="derived",
        rationale=f"Live equity earnings yield = 1/trailing PE from broad-market ETF (SPY trailing PE {float(pe):.2f}); derived estimate, US-centric.",
        source="yahoo_quote",
        as_of=None,
        max_age_days=7,
        derived_from=["SPY_trailing_pe"],
        confidence_override="medium",
    )


def _yahoo_trailing_pe(http_get, symbol: str) -> float | None:
    """Fetch a trailing PE via Yahoo quoteSummary using the crumb+cookie flow; None on failure."""
    import json  # local import
    import urllib.parse  # local import

    # http_get is expected to accept a URL and return bytes/str; cookies/crumb are best-effort.
    try:
        summary = http_get(f"https://query1.finance.yahoo.com/v10/finance/quoteSummary/{symbol}?modules=summaryDetail")
        data = json.loads(summary)
        pe = (((data.get("quoteSummary") or {}).get("result") or [{}])[0].get("summaryDetail") or {}).get("trailingPE")
        if isinstance(pe, dict):
            pe = pe.get("raw")
        return float(pe) if pe is not None else None
    except Exception:  # pylint: disable=broad-exception-caught
        _ = urllib.parse  # referenced to keep import intent explicit
        return None


def build_anchored_cmas(fred=None, *, as_of: date | None = None, observed: dict | None = None, base_currency: str = "EUR", http_get=None) -> dict:
    """Acquire inputs and build CMAs, returning both the CMAs and the acquisition record.

    The returned ``cmas`` is exactly what :func:`build_capital_market_assumptions`
    produces from the acquired anchors, so downstream allocation is unchanged in shape;
    ``acquisition`` carries the per-anchor provenance/quality.
    """
    from .assumptions import build_capital_market_assumptions  # local import to avoid cycle

    acquisition = acquire_cma_inputs(fred, as_of=as_of, observed=observed, http_get=http_get)
    cmas = build_capital_market_assumptions(acquisition["anchors"], base_currency=base_currency, as_of=acquisition["as_of"])
    cmas["acquisition"] = acquisition
    cmas["data_quality"] = acquisition["data_quality"]
    cmas["reliability"] = acquisition["reliability"]
    # Current-market-informed only when there is at least one genuine live observation and the
    # material inputs are not dominated by fallbacks. A default-only set is never "informed".
    dq = acquisition["data_quality"]
    cmas["current_market_informed"] = bool(dq.get("has_any_observation")) and dq.get("fallback_default_count", 0) <= 1
    return cmas


def compare_default_vs_acquired(acquired_cmas: dict, *, base_currency: str = "EUR", as_of: str | None = None, horizon: int = 5) -> dict:
    """Compare automatically acquired CMAs against the static default assumptions."""
    from .assumptions import build_capital_market_assumptions, cma_annual_returns  # local import

    default_cmas = build_capital_market_assumptions(None, base_currency=base_currency, as_of=as_of)
    rows = []
    for asset in acquired_cmas.get("assumptions") or {}:
        a5 = ((acquired_cmas["assumptions"].get(asset) or {}).get("horizons") or {}).get(horizon) or {}
        d5 = ((default_cmas["assumptions"].get(asset) or {}).get("horizons") or {}).get(horizon) or {}
        rows.append(
            {
                "asset_class": asset,
                "default_central": d5.get("nominal_annual_central"),
                "acquired_central": a5.get("nominal_annual_central"),
                "delta": round((a5.get("nominal_annual_central") or 0) - (d5.get("nominal_annual_central") or 0), 6),
                "acquired_confidence": a5.get("confidence"),
            }
        )
    return {
        "horizon_years": horizon,
        "rows": rows,
        "default_flat": {k: round(v, 6) for k, v in cma_annual_returns(default_cmas, f"central_{horizon}y").items()},
        "acquired_flat": {k: round(v, 6) for k, v in cma_annual_returns(acquired_cmas, f"central_{horizon}y").items()},
        "acquired_data_quality": acquired_cmas.get("data_quality"),
        "note": "Differences reflect dated observed inputs replacing static defaults; a near-identical result means the market is near the long-run assumption or the input is still a fallback.",
    }
