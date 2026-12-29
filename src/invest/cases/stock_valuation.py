# pylint: disable=line-too-long
# ruff: noqa: E501
"""Generic cold-cache stock valuation pipeline for arbitrary SEC-supported tickers.

The pipeline resolves identity from SEC's ticker registry, extracts current annual facts, fetches a
market profile, builds deterministic fallback assumptions anchored to reported history, optionally
requests AI forecast proposals, and runs the generic production engine and freeze logic. No
company-specific fixtures, ticker branches, or manually prepared research cases are used.
"""

from __future__ import annotations

import tempfile
from datetime import UTC, datetime
from pathlib import Path

from ..artifacts import iso_utc, load_json
from ..coercion import clamp
from ..company.ai import OpenAIClient
from ..config import env, fixtures_dir, load_dotenv, sec_user_agent
from ..data.http import CachedHttpClient
from ..data.sec import SecEdgarClient
from ..dependencies.cold_start import resolve_unseen_company
from ..errors import EvidenceError, ProviderError, ValidationError
from ..valuation.data import (
    extract_annual_history,
    extract_sec_company_inputs,
    fetch_market_snapshot,
    infer_reporting_currency,
)
from ..valuation.decision import freeze_valuation
from ..valuation.engine import value_company
from ..valuation.forecast_ai import build_valuation_evidence, propose_forecast_assumptions
from ..valuation.forecasting import historical_incremental_nwc
from ..valuation.inputs import build_cost_of_capital, build_profile
from ..valuation.library import build_template_registry
from ..valuation.methods import build_base_assumptions, build_frozen_valuation_payload

GENERIC_SCENARIOS = {
    "base": {"description": "Deterministic base forecast", "generic_overlay": {}},
    "bear": {
        "label": "Global contraction (shared macro scenario)",
        "description": "Shared global contraction factor-direction scenario (adverse global demand/activity). A company's economic outcome depends on its exposures and can be favorable or adverse; it is not a comprehensive company-level bear case.",
        "generic_overlay": {"revenue_growth_shift_y1": -0.03, "revenue_growth_shift_y2": -0.02, "margin_shift_y1": -0.015, "margin_shift_y2": -0.01},
        "shared_scenario_id": "GLOBAL_CONTRACTION",
        "factor_direction": "adverse_global_demand_activity",
        "scenario_semantics": "factor_direction_scenario_not_company_level_bear_case",
    },
    "bull": {
        "label": "Global stronger growth (shared macro scenario)",
        "description": "Shared global stronger-growth factor-direction scenario (favorable global demand/activity). A company's economic outcome depends on its exposures and can be favorable or adverse; it is not a comprehensive company-level bull case.",
        "generic_overlay": {"revenue_growth_shift_y1": 0.02, "revenue_growth_shift_y2": 0.01, "margin_shift_y1": 0.01, "margin_shift_y2": 0.005},
        "shared_scenario_id": "GLOBAL_STRONGER_GROWTH",
        "factor_direction": "favorable_global_demand_activity",
        "scenario_semantics": "factor_direction_scenario_not_company_level_bull_case",
    },
    "GLOBAL_INFLATION_SHOCK": {
        "description": "Generic cost inflation with limited pass-through",
        "label": "Global inflation shock (shared macro scenario)",
        "shared_scenario_id": "GLOBAL_INFLATION_SHOCK",
        "factor_direction": "adverse_cost_inflation",
        "scenario_semantics": "factor_direction_scenario_not_company_level_bear_case",
        "generic_overlay": {"revenue_growth_shift_y1": 0.005, "revenue_growth_shift_y2": -0.005, "margin_shift_y1": -0.01, "margin_shift_y2": -0.005},
    },
    "SUPPLY_DISRUPTION": {
        "description": "Generic temporary supply disruption",
        "label": "Supply disruption (shared factor scenario)",
        "shared_scenario_id": "SUPPLY_DISRUPTION",
        "factor_direction": "adverse_supply",
        "scenario_semantics": "factor_direction_scenario_not_company_level_bear_case",
        "generic_overlay": {"revenue_growth_shift_y1": -0.01, "margin_shift_y1": -0.01},
    },
    "TARIFF_ESCALATION_PARTIAL_YEAR": {
        "description": "Generic partial-year tariff escalation",
        "label": "Tariff escalation (shared factor scenario)",
        "shared_scenario_id": "TARIFF_ESCALATION_PARTIAL_YEAR",
        "factor_direction": "adverse_tariffs",
        "scenario_semantics": "factor_direction_scenario_not_company_level_bear_case",
        "generic_overlay": {"revenue_growth_shift_y1": -0.005, "margin_shift_y1": -0.005, "margin_shift_y2": -0.005},
    },
}


def _load_cap_data(fixtures: Path) -> dict:
    path = fixtures.parent / "real" / "valuation" / "cost_of_capital_data.json"
    return load_json(path, missing="shared cost-of-capital fixture")


def _fallback_assumptions(history: list[dict], actuals: dict, horizon: int) -> dict:
    """Build explicit deterministic fallback assumptions and a provenance/limitations list."""
    fallback_notes: list[str] = []
    revenues = [(row["metrics"].get("revenue"), row["period_end"]) for row in history if row["metrics"].get("revenue")]
    revenues = [(float(v), d) for v, d in revenues if v > 0]
    revenues.sort(key=lambda item: item[1])
    if len(revenues) >= 2:
        first_value, first_date = revenues[0]
        last_value, last_date = revenues[-1]
        years = max(1, int(last_date[:4]) - int(first_date[:4]))
        start_growth = (last_value / first_value) ** (1.0 / years) - 1.0
        start_growth = clamp(start_growth, -0.05, 0.20)
        fallback_notes.append(f"revenue growth start anchored to {years}y reported CAGR {start_growth:.2%}")
    else:
        start_growth = 0.04
        fallback_notes.append("revenue growth fallback 4% (insufficient annual revenue history)")
    terminal_growth = 0.03 if start_growth >= 0.03 else 0.025
    growth_path = [terminal_growth + (start_growth - terminal_growth) * (1.0 - t / max(1, horizon - 1)) for t in range(horizon)]
    margins = []
    for row in history[-3:]:
        revenue = row["metrics"].get("revenue")
        operating = row["metrics"].get("operating_income")
        if revenue and operating is not None:
            margins.append(float(operating) / float(revenue))
    current_margin = (float(actuals["operating_income"]) / float(actuals["revenue"])) if actuals.get("revenue") and actuals.get("operating_income") is not None else None
    if margins:
        margin = sum(margins) / len(margins)
        fallback_notes.append("operating margin anchored to last three reported years")
    elif current_margin is not None:
        margin = current_margin
    else:
        margin = 0.10
        fallback_notes.append("operating margin fallback 10% (missing history and current operating income)")
    margin = clamp(margin, -0.50, 0.65)
    tax_rate = actuals.get("cash_tax_rate")
    if tax_rate is None or not 0.0 <= float(tax_rate) <= 0.45:
        tax_rate = 0.21
        fallback_notes.append("cash tax rate fallback 21% (cash-tax fact unavailable or outlier)")
    else:
        tax_rate = float(tax_rate)
    revenue = float(actuals.get("revenue") or 1.0)

    def _history_ratio(metric_name: str) -> float | None:
        """Median of recent reported ratios for a metric when the latest actual is unavailable.

        Prevents a missing latest-year XBRL fact (common in foreign 20-F filings) from falling
        back to a generic 5% capex/D&A ratio that contradicts disclosed capital intensity.
        """
        ratios = []
        for row in history or []:
            m = row.get("metrics") or {}
            value = m.get(metric_name)
            row_revenue = m.get("revenue")
            if value is None or not row_revenue or float(row_revenue) <= 0:
                continue
            try:
                ratio = float(value) / float(row_revenue)
            except (TypeError, ValueError):
                continue
            if ratio > 0:
                ratios.append((str(row.get("period_end") or ""), ratio))
        if not ratios:
            return None
        ratios.sort(key=lambda item: item[0])
        recent = [ratio for _period, ratio in ratios[-3:]]
        return sum(recent) / len(recent)

    dep = actuals.get("depreciation_amortization")
    if dep is not None and float(dep) > 0:
        da_ratio = float(dep) / revenue
    else:
        hist_da = _history_ratio("depreciation_amortization")
        if hist_da is not None:
            da_ratio = float(hist_da)
            fallback_notes.append(f"D&A ratio anchored to historical median {da_ratio:.1%} of revenue (latest D&A fact unavailable)")
        else:
            da_ratio = 0.05
            fallback_notes.append("D&A ratio fallback 5% of revenue")
    capex = actuals.get("capex")
    if capex is not None and float(capex) > 0:
        capex_ratio = float(capex) / revenue
    else:
        hist_capex = _history_ratio("capex")
        if hist_capex is not None:
            capex_ratio = float(hist_capex)
            fallback_notes.append(f"capex ratio anchored to historical median {capex_ratio:.1%} of revenue (latest capex fact unavailable)")
        else:
            capex_ratio = 0.05
            fallback_notes.append("capex ratio fallback 5% of revenue")
    # Comparable incremental comparator: matched historical Δoperating-NWC/Δrevenue, the same
    # change/change quantity the forecast consumes. A balance/revenue level is NOT a comparator
    # for that quantity: with no matched pairs it is reported as a diagnostic only and never
    # consumed as the incremental ratio (fail closed at 0% incremental NWC).
    nwc_incremental = historical_incremental_nwc(history)
    if nwc_incremental.get("estimate") is not None:
        nwc_ratio = clamp(float(nwc_incremental["estimate"]), -0.50, 0.50)
        fallback_notes.append(
            f"incremental NWC ratio anchored to matched historical delta NWC/delta revenue "
            f"(median {float(nwc_incremental['estimate']):.1%} over {nwc_incremental.get('pair_count', 0)} comparable pairs; "
            f"components {', '.join(nwc_incremental.get('components_included') or [])})"
        )
    else:
        nwc_ratio = 0.0
        receivables = actuals.get("receivables")
        inventory = actuals.get("inventory")
        payables = actuals.get("payables")
        contract_liabilities = actuals.get("deferred_revenue")
        if contract_liabilities is None and actuals.get("deferred_revenue_current") is not None and actuals.get("deferred_revenue_noncurrent") is not None:
            contract_liabilities = float(actuals["deferred_revenue_current"]) + float(actuals["deferred_revenue_noncurrent"])
        if receivables is not None and inventory is not None and payables is not None:
            diagnostic = (float(receivables) + float(inventory) - float(payables) - float(contract_liabilities or 0.0)) / revenue
            fallback_notes.append(
                f"incremental NWC ratio 0% consumed: no matched historical delta NWC/delta revenue pairs available; "
                f"balance/revenue level {diagnostic:.1%} is diagnostic only and not consumed"
            )
        else:
            fallback_notes.append(
                "incremental NWC ratio 0% consumed: working-capital components unavailable and no matched historical delta pairs; "
                "balance/revenue proxy not consumed"
            )
    sbc = actuals.get("sbc")
    sbc_ratio = max(0.0, float(sbc) / revenue) if sbc is not None else 0.0
    if sbc is None:
        fallback_notes.append("SBC ratio fallback 0% (share-based compensation fact unavailable)")
    equity = actuals.get("stockholders_equity")
    debt = actuals.get("total_debt") or 0.0
    cash = actuals.get("cash_and_equivalents") or 0.0
    invested = float(equity or 0.0) + float(debt) - float(cash)
    nopat = float(actuals.get("operating_income") or 0.0) * (1.0 - tax_rate)
    if invested > 0 and nopat > 0:
        terminal_roi = clamp(nopat / invested, 0.08, 0.25)
        fallback_notes.append(f"terminal ROIC fallback anchored to current NOPAT/invested capital {terminal_roi:.1%}")
    else:
        terminal_roi = 0.12
        fallback_notes.append("terminal ROIC fallback 12% (invested capital or NOPAT unavailable)")
    terminal_margin = clamp(margin, 0.02, 0.75)
    return {
        "archetype": "operating company",
        "assumptions": {
            "revenue_growth": growth_path,
            "ebit_margin": [margin] * horizon,
            "cash_tax_rate": [tax_rate] * horizon,
            "dep_amort_pct_revenue": [da_ratio] * horizon,
            "capex_pct_revenue": [capex_ratio] * horizon,
            "nwc_pct_incremental_revenue": [nwc_ratio] * horizon,
            "sbc_pct_revenue": [sbc_ratio] * horizon,
            "share_dilution_pct": [0.0] * horizon,
        },
        "terminal_growth": terminal_growth,
        "terminal_roi": terminal_roi,
        "terminal_margin": terminal_margin,
        "fallback_notes": fallback_notes,
    }


def _classify_archetype(market: dict) -> str:
    industry = " ".join(str(market.get(key) or "") for key in ("industry", "sector")).lower()
    if "reit" in industry or "real estate investment trust" in industry:
        return "equity REIT"
    if "bank" in industry or "depository" in industry or "mortgage finance" in industry:
        return "bank"
    if "insurance" in industry:
        return "insurer"
    if any(term in industry for term in ("oil", "gas", "mining", "metals", "commodity", "coal")):
        return "commodity producer"
    return "operating company"


def _country_exposure(
    market: dict,
    cap_data: dict,
    *,
    domicile_country: str | None = None,
    reporting_currency: str | None = None,
) -> tuple[dict[str, float], str, str | None]:
    aliases = {
        "USA": "United States",
        "US": "United States",
        "U.S.": "United States",
        "UK": "United Kingdom",
        "U.K.": "United Kingdom",
        "GB": "United Kingdom",
        "CH": "Switzerland",
        "NL": "Netherlands",
        "DE": "Germany",
        "FR": "France",
        "JP": "Japan",
        "CA": "Canada",
        "TW": "Taiwan",
        "IE": "Ireland",
        "DK": "Denmark",
        "SE": "Sweden",
        "NO": "Norway",
        "FI": "Finland",
        "IT": "Italy",
        "ES": "Spain",
        "BE": "Belgium",
        "AT": "Austria",
        "AU": "Australia",
        "HK": "Hong Kong",
        "SG": "Singapore",
        "KR": "South Korea",
        "IN": "India",
        "BR": "Brazil",
        "MX": "Mexico",
    }
    # Reporting currency -> issuer jurisdiction fallback for foreign private issuers whose ADR
    # listing carries a US market-profile country. Never treat a listing venue as domicile.
    currency_jurisdiction = {
        "TWD": "Taiwan",
        "JPY": "Japan",
        "GBP": "United Kingdom",
        "CHF": "Switzerland",
        "CAD": "Canada",
        "AUD": "Australia",
        "HKD": "Hong Kong",
        "CNY": "China",
        "KRW": "South Korea",
        "INR": "India",
        "BRL": "Brazil",
        "MXN": "Mexico",
        "SEK": "Sweden",
        "NOK": "Norway",
        "DKK": "Denmark",
        "PLN": "Poland",
    }
    market_country = str(market.get("country") or "United States").strip()
    market_country = aliases.get(market_country, market_country)
    explicit_domicile = aliases.get(str(domicile_country or "").strip(), str(domicile_country or "").strip())
    basis = "domicile-based country exposure (FMP profile country), not revenue-weighted"
    warning = None
    if explicit_domicile and explicit_domicile not in {"", "United States"}:
        country = explicit_domicile
        basis = "domicile-based country exposure extracted from issuer filing text, not revenue-weighted"
    elif explicit_domicile:
        country = explicit_domicile
    elif market_country == "United States" and reporting_currency and str(reporting_currency).upper() not in {"USD", ""}:
        candidate = currency_jurisdiction.get(str(reporting_currency).upper())
        if candidate:
            country = candidate
            basis = f"reporting-currency domicile fallback ({reporting_currency}); listing country is not economic domicile"
            warning = f"listing_country_us_override:{reporting_currency}->{candidate}"
        else:
            country = market_country
            basis = f"listing-country fallback; reporting currency {reporting_currency} does not determine a single jurisdiction and issuer domicile evidence is absent"
            warning = f"multi_country_currency_domicile_unresolved:{reporting_currency}->{country}"
    else:
        country = market_country
    table = cap_data["damodaran"]["ctryprem"]["country_table"]
    if country in table:
        return {country: 1.0}, basis, warning
    fallback = "United States"
    if fallback in table:
        return {fallback: 1.0}, "fallback to United States country exposure because profile country was not in Damodaran country table", f"country_exposure_fallback:{country}->United States"
    raise ValidationError(f"country {country!r} not found in Damodaran country risk table")


def _cached_profile_snapshot(ticker: str, reporting_currency: str, http: CachedHttpClient) -> dict:
    snapshot = fetch_market_snapshot(ticker, http=http)
    if snapshot.get("price_currency") and snapshot["price_currency"] != reporting_currency:
        # Cold-cache generic path supports same-currency listings; FX/ADR metadata is required otherwise.
        raise ValidationError(
            f"{ticker}: listing price currency {snapshot['price_currency']} differs from SEC reporting currency {reporting_currency}; "
            "generic cold-cache path requires same-currency listing or explicit FX/ADR metadata"
        )
    return snapshot


def run_stock_valuation(  # pylint: disable=too-many-locals,too-many-statements,too-many-branches
    ticker: str,
    *,
    as_of: datetime | None = None,
    cache_dir: Path | None = None,
    ai_client: OpenAIClient | None = None,
    budget_eur: float = 3.0,
    horizon: int = 5,
    fixtures: Path | None = None,
) -> dict:
    """Run a cold-cache end-to-end valuation for one arbitrary SEC-supported ticker."""
    load_dotenv()
    as_of = (as_of or datetime.now(UTC)).astimezone(UTC)
    if as_of.tzinfo is None:
        raise ValidationError("as_of requires explicit timezone")
    fixtures = fixtures or fixtures_dir()
    cap_data = _load_cap_data(fixtures)
    if cache_dir is None:
        cache_dir = Path(tempfile.mkdtemp(prefix="invest_generic_valuation_"))
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    pre_existing = [str(path.relative_to(cache_dir)) for path in cache_dir.rglob("*") if path.is_file()]
    http = CachedHttpClient(cache_dir=cache_dir, user_agent=sec_user_agent(), min_interval_seconds=0.15)
    interventions: list[str] = []
    unavailable: list[str] = []
    registry = resolve_unseen_company(http, ticker)
    slug = str(ticker).strip().lower()
    sec = SecEdgarClient(http)
    raw_facts, _facts_response = sec.fetch_companyfacts(registry["cik"])
    reporting_currency = infer_reporting_currency(raw_facts)
    if not reporting_currency:
        raise ValidationError(f"could not infer reporting currency for {ticker} from SEC company facts")
    inputs = extract_sec_company_inputs(
        company_id=slug,
        ticker=str(ticker).upper(),
        cik=registry["cik"],
        reporting_currency=reporting_currency,
        as_of=as_of,
        http=http,
    )
    market = _cached_profile_snapshot(str(ticker).upper(), reporting_currency, http)
    if market.get("price_currency") != reporting_currency:
        raise ValidationError(f"unsupported price/reporting currency mismatch for {ticker}")
    point_in_time_status = "quotes_within_requested_cutoff"
    market_retrieved_at = market.get("retrieved_at")
    if market_retrieved_at:
        try:
            retrieved_dt = datetime.fromisoformat(str(market_retrieved_at))
            if retrieved_dt > as_of:
                point_in_time_status = "quote_retrieved_after_requested_cutoff"
                interventions.append(
                    f"point_in_time_warning: market quote retrieved at {market_retrieved_at} after requested cutoff {iso_utc(as_of)}; "
                    "treat as live current-date snapshot, not a historical point-in-time reconstruction"
                )
        except ValueError:
            point_in_time_status = "quote_timestamp_unparseable"
    history = extract_annual_history(raw_facts, as_of=as_of, reporting_currency=reporting_currency)
    actuals = inputs["actuals"]
    # Prefer current fiscal-year-end/cover shares outstanding for an as-of valuation when available;
    # weighted-average diluted shares can lag material buybacks.
    shares_cover = (inputs.get("facts") or {}).get("shares_outstanding")
    if shares_cover and shares_cover.get("value_m"):
        previous = actuals.get("diluted_shares")
        actuals["diluted_shares"] = float(shares_cover["value_m"])
        actuals["share_basis"] = "shares_outstanding_cover"
        if previous and abs(float(previous) / actuals["diluted_shares"] - 1.0) > 0.02:
            interventions.append(
                f"share_count_basis: current shares outstanding {actuals['diluted_shares']:.3f}m used instead of diluted weighted-average {float(previous):.3f}m "
                f"(period {shares_cover.get('period_end')})"
            )
    missing_required = [key for key in ("revenue", "operating_income", "cash_and_equivalents", "total_debt", "diluted_shares") if actuals.get(key) is None]
    if missing_required:
        raise ValidationError(f"{ticker}: required verified valuation inputs missing: {missing_required}")
    if actuals.get("cash_tax_rate") is None:
        actuals["cash_tax_rate"] = 0.21
        interventions.append(f"fallback: cash_tax_rate set to 21% because verified cash tax fact was unavailable (stale_metrics={list(inputs.get('stale_metrics', {}))})")
    operating_margin = (float(actuals.get("operating_income") or 0.0) / float(actuals["revenue"])) if actuals.get("revenue") else None
    if actuals.get("operating_income") is None or operating_margin is None or operating_margin <= 0.0:
        raise ValidationError(
            f"{ticker}: historical operating income/margin is non-positive; generic cold-cache path refuses to assume an unsupported turnaround without explicit recovery and financing evidence"
        )
    assumptions_fixture = _fallback_assumptions(history, actuals, horizon)
    archetype = _classify_archetype(market)
    assumptions_fixture["archetype"] = archetype
    interventions.extend([f"fallback: {note}" for note in assumptions_fixture.get("fallback_notes", [])])
    country_exposures, exposure_basis, exposure_warning = _country_exposure(
        market,
        cap_data,
        domicile_country=market.get("domicile_country"),
        reporting_currency=reporting_currency,
    )
    if exposure_warning:
        interventions.append(f"fallback: {exposure_warning}")
    company = {
        **inputs,
        "market": market,
        "valuation_currency": reporting_currency,
        "share_ratio": 1.0,
        "entity_name": registry.get("name") or inputs.get("entity_name"),
        "notes": ("Cold-cache generic valuation inputs extracted from SEC company facts/submissions and FMP profile; no company-specific fixture or manually prepared evidence was used."),
        "derived_notes": [
            f"Annual history observations used for fallback anchors: {len(history)}.",
            f"Archetype classified from FMP industry/sector: {archetype}.",
        ],
    }
    profile = build_profile(company, assumptions_fixture, cap_data, company_id=slug, ticker=str(ticker).upper())
    if market.get("market_cap") and profile.get("market_cap"):
        provider_cap_m = float(market["market_cap"]) / 1_000_000.0
        mismatch = profile["market_cap"] / provider_cap_m - 1.0
        if abs(mismatch) > 0.08:
            interventions.append(
                f"market_cap_cross_check: price*share_count {profile['market_cap']:.1f}m vs provider market cap {provider_cap_m:.1f}m ({mismatch:+.1%}); per-share values use current share count"
            )
    if archetype in {"bank", "insurer", "equity REIT"}:
        raise ValidationError(f"{ticker}: generic cold-cache archetype {archetype} requires specialized forecast inputs not available from standard SEC extraction; refusing generic DCF fallback")
    beta = market.get("beta")
    beta_source = "FMP profile beta"
    if beta is None:
        beta = 1.0
        beta_source = "fallback beta 1.0"
        interventions.append("fallback: beta set to 1.0 because FMP profile beta was unavailable")
        unavailable.append("market beta unavailable from FMP profile")
    beta_data = {"company_beta": {"beta": float(beta), "source": beta_source, "window": "provider estimate"}, "peers": []}
    cost_cap = build_cost_of_capital(
        profile,
        cap_data,
        company_id=slug,
        exposures=country_exposures,
        exposure_basis=exposure_basis,
        beta_data=beta_data,
    )
    company_evidence_input = {"companies": {slug: company}}
    evidence = build_valuation_evidence(company_evidence_input)
    evidence_by_id = {record["evidence_id"]: record for record in evidence}
    prompt_profile = {
        "company_id": slug,
        "name": profile["name"],
        "ticker": profile["ticker"],
        "archetype": archetype,
        "reporting_currency": reporting_currency,
        "valuation_currency": profile["valuation_currency"],
        "shares_m": profile["shares"],
        "actuals": actuals,
        "annual_filing": inputs.get("annual_filing"),
        "history": history,
        "stale_metrics": inputs.get("stale_metrics", {}),
        "missing_metrics": inputs.get("missing_metrics", []),
    }
    if ai_client is None:
        ai_client = OpenAIClient(api_key=env("OPENAI_API_KEY"), budget_eur=budget_eur, http=http, cache_dir=cache_dir)
    before_usage = ai_client.usage_summary()
    ai_result = propose_forecast_assumptions(
        ai_client,
        company_id=slug,
        profile=prompt_profile,
        evidence=evidence,
        dependencies_summary={
            "status": "not_researched",
            "note": "No company-specific M5.1 quantitative dependency research was performed for this generic cold-cache case; scenarios use generic explicit overlays.",
        },
        horizon=horizon,
    )
    after_usage = ai_client.usage_summary()
    ai_call = dict(ai_result.get("call") or {})
    ai_call["mode"] = ai_result.get("mode")
    if not ai_call.get("ok"):
        unavailable.append(f"AI forecast proposal unavailable: {ai_call.get('error')}")
    else:
        interventions.append("AI forecast proposal used only after validation; deterministic arithmetic and fallback assumptions remain authoritative")
    snapshot_response = ai_result if ai_result.get("payload") else None
    base_assumptions, ai_validation = build_base_assumptions(
        assumptions_fixture,
        snapshot_response,
        horizon=horizon,
        evidence_by_id=evidence_by_id,
        profile=profile,
    )
    ai_validation["ai_call"] = ai_call
    ai_validation["ai_mode"] = ai_result.get("mode")
    accepted_metrics = {row["metric"] for row in ai_validation.get("accepted", [])}
    fallback_metrics = [row["metric"] for row in base_assumptions if row["metric"] not in accepted_metrics]
    interventions.extend([f"deterministic fallback assumption used: {metric}" for metric in sorted(fallback_metrics)])
    if not ai_validation.get("accepted"):
        unavailable.append("No AI forecast assumptions accepted; all forecast paths are deterministic historical/fallback anchors")
    valuation = value_company(
        profile,
        cost_cap,
        base_assumptions=base_assumptions,
        assumptions_fixture=assumptions_fixture,
        valuation_assumptions_all={"scenarios": GENERIC_SCENARIOS},
        evidence_by_id=evidence_by_id,
        peer_metrics={"metrics": {}},
        ai_validation=ai_validation,
        horizon=horizon,
        dependency_schedule_provider=None,
    )
    valuation["milestone_5_1_integration"] = {
        "company_has_quantitative_dependencies": False,
        "note": "Generic cold-cache path did not run Milestone 5.1 quantitative dependency research; shared-scenario effects use explicit generic overlays only.",
    }
    valuation["cost_of_capital"] = cost_cap
    valuation["profile"] = profile
    registry_obj = build_template_registry()
    selection = registry_obj.select({"archetype": archetype, "available_inputs": ["forecast", "wacc", "terminal_growth", "claims", "shares_or_units"]})
    frozen_payload = build_frozen_valuation_payload(profile, valuation, as_of, include_refused_methods=False)
    frozen = freeze_valuation(frozen_payload, as_of=as_of)
    missing_information = list(dict.fromkeys(list(valuation.get("missing_information", [])) + list(inputs.get("missing_metrics", [])) + list(inputs.get("stale_metrics", {}).keys())))
    diagnostic_valuation = None
    if frozen_payload.get("authoritative") is False:
        diagnostic_valuation = valuation
        valuation = {
            "base_value_per_share": None,
            "base_upside_downside_pct": None,
            "status": "diagnostic_pending_domain_signoff",
            "domain_signoff_outstanding": True,
            "missing_inputs": diagnostic_valuation.get("missing_inputs", []),
            "diagnostic_reference": "diagnostic_valuation",
        }
    cache_metrics = http.metrics()
    result = {
        "mode": "generic_cold_cache_stock_valuation",
        "as_of": iso_utc(as_of),
        "ticker": str(ticker).upper(),
        "company_id": slug,
        "company_inputs": {
            "entity_name": company["entity_name"],
            "ticker": str(ticker).upper(),
            "cik": registry["cik"],
            "annual_filing": inputs.get("annual_filing"),
            "reporting_currency": reporting_currency,
            "stale_metrics": inputs.get("stale_metrics", {}),
            "missing_metrics": inputs.get("missing_metrics", []),
            "source_urls": inputs.get("source_urls", {}),
            "source_digests": inputs.get("source_digests", {}),
            "retrieved_at": inputs.get("retrieved_at"),
        },
        "market": market,
        "point_in_time": {
            "requested_as_of": iso_utc(as_of),
            "market_retrieved_at": market_retrieved_at,
            "status": point_in_time_status,
        },
        "historical_observations": history,
        "assumptions_fixture": assumptions_fixture,
        "base_assumptions": base_assumptions,
        "ai_validation": ai_validation,
        "ai_call": ai_call,
        "ai_usage_for_ticker": {
            "calls": int(after_usage.get("calls", 0)) - int(before_usage.get("calls", 0)),
            "input_tokens": int(after_usage.get("input_tokens", 0)) - int(before_usage.get("input_tokens", 0)),
            "output_tokens": int(after_usage.get("output_tokens", 0)) - int(before_usage.get("output_tokens", 0)),
            "estimated_cost_usd": float(after_usage.get("estimated_cost_usd", 0.0)) - float(before_usage.get("estimated_cost_usd", 0.0)),
            "estimated_cost_eur": float(after_usage.get("estimated_cost_eur", 0.0)) - float(before_usage.get("estimated_cost_eur", 0.0)),
        },
        "cost_of_capital": cost_cap,
        "valuation": valuation,
        **({"diagnostic_valuation": diagnostic_valuation} if diagnostic_valuation is not None else {}),
        "claim_bridge_status": profile["claims"].get("valuation_status"),
        "unresolved_claims": profile["claims"].get("unresolved_claims", []),
        "frozen_valuation": frozen,
        "template_selection": {**selection, "templates_used": sorted({m["template_id"] for m in valuation.get("methods", []) if m.get("applicable", True)})},
        "method_combination": valuation.get("method_combination"),
        "limitations": list(
            dict.fromkeys(
                [
                    *valuation.get("data_gaps", []),
                    (
                        "Generic cold-cache path: no M5.1 company-specific dependency research was run; "
                        "scenario effects are generic explicit overlays, not company-specific empirical transmission estimates."
                    ),
                    "Peer valuation template has no automated peer discovery in this generic path; peer method was not used unless supplied peer metrics exist.",
                    ("No manually prepared filing excerpts or segment/capacity/occupancy/capital-regulatory inputs were supplied; missing facts remain explicit gaps."),
                    "Terminal growth, terminal ROIC, terminal margin and fallback forecast anchors are deterministic assumptions based on reported actuals/history, not an analyst forecast.",
                ]
            )
        ),
        "manual_or_deterministic_interventions": list(dict.fromkeys(interventions)),
        "unavailable_inputs": list(
            dict.fromkeys(
                unavailable + [f"missing_metric:{metric}" for metric in inputs.get("missing_metrics", [])] + [f"stale_metric_rejected:{metric}" for metric in inputs.get("stale_metrics", {})]
            )
        ),
        "missing_information": missing_information,
        "cache": {
            "cache_dir": str(cache_dir),
            "pre_existing_files": pre_existing,
            "created_files": len([path for path in cache_dir.rglob("*") if path.is_file()]),
            "external_calls": int(cache_metrics.get("totals", {}).get("external_calls", 0)),
            "cache_hits": int(cache_metrics.get("totals", {}).get("cache_hits", 0)),
        },
    }
    return result


def run_stock_valuation_report(
    tickers: list[str],
    *,
    as_of: datetime | None = None,
    cache_root: Path | None = None,
    budget_eur: float = 3.0,
    horizon: int = 5,
    fixtures: Path | None = None,
) -> dict:
    """Run cold-cache generic valuations for multiple tickers under a shared AI budget."""
    load_dotenv()
    as_of = (as_of or datetime.now(UTC)).astimezone(UTC)
    budget_eur = min(float(budget_eur), 3.0)
    root = Path(cache_root) if cache_root else Path(tempfile.mkdtemp(prefix="invest_generic_valuation_"))
    root.mkdir(parents=True, exist_ok=True)
    ai_client = OpenAIClient(api_key=env("OPENAI_API_KEY"), budget_eur=budget_eur)
    results = []
    errors = []
    for ticker in tickers:
        normalized = str(ticker).strip().upper()
        if not normalized:
            continue
        cache_dir = root / normalized.lower()
        try:
            results.append(
                run_stock_valuation(
                    normalized,
                    as_of=as_of,
                    cache_dir=cache_dir,
                    ai_client=ai_client,
                    budget_eur=budget_eur,
                    horizon=horizon,
                    fixtures=fixtures,
                )
            )
        except (ValidationError, EvidenceError, ProviderError, ValueError, KeyError, OSError) as exc:
            errors.append({"ticker": normalized, "error": f"{type(exc).__name__}: {exc}"})
    usage = ai_client.usage_summary()
    return {
        "mode": "generic_cold_cache_stock_valuation_report",
        "as_of": iso_utc(as_of),
        "tickers": [str(t).strip().upper() for t in tickers if str(t).strip()],
        "results": results,
        "errors": errors,
        "ai_usage": usage,
        "budget_eur": budget_eur,
        "budget_remaining_eur": round(budget_eur - float(usage.get("estimated_cost_eur", 0.0)), 6),
        "cache_root": str(root),
    }
