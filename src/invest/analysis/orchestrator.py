"""Unified generic research and valuation orchestrator: ``invest analyze TICKER``."""

# ruff: noqa: E501
# pylint: disable=line-too-long

from __future__ import annotations

import copy
import json
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from ..artifacts import iso_utc
from ..cases.stock_valuation import GENERIC_SCENARIOS, _classify_archetype, _country_exposure, _fallback_assumptions
from ..company.ai import OpenAIClient
from ..config import env, fixtures_dir, load_dotenv, sec_user_agent
from ..data.http import CachedHttpClient
from ..data.sec import SecEdgarClient
from ..dependencies.cold_start import resolve_unseen_company
from ..errors import ValidationError
from ..valuation.decision import freeze_valuation
from ..valuation.engine import value_company
from ..valuation.external import compare_frozen_to_external, fetch_external_analyst_checks
from ..valuation.forecast_ai import propose_forecast_assumptions
from ..valuation.inputs import build_cost_of_capital, build_profile
from ..valuation.methods import build_base_assumptions, build_frozen_valuation_payload
from .acquisition import _profile_snapshot
from .dependencies import run_generic_dependency_research
from .economic_validation import run_adversarial_review, validate_economic_forecast
from .eligibility import assess_eligibility
from .evidence import run_initial_acquisition
from .financials import acquire_financial_package
from .peers import discover_peers
from .reliability import _compute_claim_bounds, _confidence_and_uncertainty
from .research import build_company_research
from .stability import _metrics_from_run, run_forecast_stability

DEPTH_HORIZONS = {"quick": 5, "standard": 7, "deep": 10}


def _load_cap_data(fixtures: Path) -> dict:
    path = fixtures / "valuation" / "cost_of_capital_data.json"
    if not path.exists():
        raise ValidationError(f"missing shared cost-of-capital fixture: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def _peer_beta_data(peers: dict) -> dict:
    peer_rows = []
    for ticker, row in sorted((peers.get("peer_metrics") or {}).items()):
        if not row.get("included"):
            continue
        if row.get("beta") is None or row.get("debt_to_equity") is None:
            continue
        peer_rows.append({"peer": ticker, "beta": row.get("beta"), "debt_to_equity": row.get("debt_to_equity"), "tax_rate": 0.21})
    return {"peers": peer_rows}


def _peer_metrics_for_engine(peers: dict) -> dict:
    metrics = {}
    for ticker, row in sorted((peers.get("peer_metrics") or {}).items()):
        if not row.get("included"):
            continue
        source = row.get("source") or {}
        metrics[ticker] = {
            "evToEBITDA": row.get("ev_ebitda"),
            "evToEBIT": row.get("ev_ebit"),
            "pe": row.get("pe"),
            "source_url": source.get("profile_source") or source.get("provider") or "",
            "period_end": row.get("period_end"),
            "accounting_standard": row.get("accounting_standard"),
        }
    return {"metrics": metrics}


def _terminal_fixture(fallback: dict, saved_terminal: dict) -> dict:
    fixture = copy.deepcopy(fallback)
    for metric, record in (saved_terminal or {}).items():
        fixture[metric] = record["value"]
    return fixture


def _dependency_summary(dependencies: dict) -> dict:
    coverage = dependencies.get("coverage", {})
    rows = []
    for row in dependencies.get("dependencies", [])[:10]:
        rows.append(
            {
                "edge_id": row.get("edge_id"),
                "mechanism": row.get("mechanism"),
                "financial_line": row.get("financial_line"),
                "estimation_method": row.get("estimation_method"),
                "quantified": row.get("quantified"),
                "uncertainty": row.get("uncertainty"),
                "evidence_ids": row.get("evidence_ids"),
                "scenario_contributions": row.get("scenario_contributions"),
            }
        )
    return {
        "accepted_edges": coverage.get("accepted_edges"),
        "quantitative_edges": coverage.get("quantitative_edges"),
        "qualitative_edges": coverage.get("qualitative_edges"),
        "research_rounds": len(coverage.get("research_rounds", [])),
        "stopping_reasons": coverage.get("stopping_reasons"),
        "materials": rows,
        "unquantified": dependencies.get("qualitative_dependencies", [])[:5],
    }


def _scenario_schedule_provider(profile: dict, dependencies: dict):
    schedules = dependencies.get("scenario_schedules_reporting_currency", {})
    mapping = {"bear": "GLOBAL_CONTRACTION", "bull": "GLOBAL_STRONGER_GROWTH", "base": "baseline"}
    rate = float(profile.get("reporting_to_valuation_rate") or 1.0)

    def provider(_company_id: str, scenario_name: str, _horizon: int) -> tuple[dict | None, dict]:
        shared = mapping.get(scenario_name, scenario_name)
        schedule = schedules.get(shared)
        if not schedule or not schedule.get("lines"):
            return None, {"source": "no_quantitative_dependency_schedule_for_scenario", "shared_scenario": shared}
        # A line set with only zero/empty shocks cannot transmit scenario effects; fall back to generic overlay.
        nonzero = any(any(abs(float(value)) > 1e-12 for value in (line.get("values") or [])) for line in (schedule.get("lines") or {}).values())
        if not nonzero:
            return None, {"source": "zero_quantitative_dependency_shock_for_shared_scenario", "shared_scenario": shared}
        converted = copy.deepcopy(schedule)
        for line in converted.get("lines", {}).values():
            for key in ("values", "low_values", "high_values"):
                if key in line:
                    line[key] = [float(value) / rate for value in line[key]]
        converted["shared_scenario"] = shared
        converted["currency_conversion"] = f"{profile['reporting_currency']}_m / {rate:.6f} -> {profile['valuation_currency']}_m"
        converted["applied_lines"] = sorted(converted.get("lines", {}).keys())
        return converted, {"source": "generic_m51_dependency_schedule", "shared_scenario": shared, "applied_lines": converted["applied_lines"]}

    return provider


def analyze_ticker(  # pylint: disable=too-many-locals,too-many-statements,too-many-branches
    ticker: str,
    *,
    exchange: str | None = None,
    as_of: datetime | None = None,
    reporting_currency: str | None = None,
    research_depth: str = "standard",
    budget_eur: float = 5.0,
    refresh: bool = False,
    cache_dir: Path | None = None,
    ai_client: OpenAIClient | None = None,
    fixtures: Path | None = None,
    stability_runs: int = 0,
    stability_budget_eur: float = 0.75,
    horizon: int | None = None,
) -> dict:
    """Run the unified generic research-to-valuation pipeline for one ticker."""
    load_dotenv()
    ticker = str(ticker or "").strip().upper()
    if not ticker:
        raise ValidationError("ticker is required")
    as_of = (as_of or datetime.now(UTC)).astimezone(UTC)
    if as_of.tzinfo is None:
        raise ValidationError("as_of requires an explicit timezone")
    depth = (research_depth or "standard").lower()
    if depth not in DEPTH_HORIZONS:
        raise ValidationError("research_depth must be quick, standard or deep")
    horizon = int(horizon or DEPTH_HORIZONS[depth])
    fixtures = fixtures or fixtures_dir()
    cache_root = Path(cache_dir) if cache_dir else Path(tempfile.mkdtemp(prefix=f"invest_analyze_{ticker.lower()}_"))
    if refresh:
        cache_root = Path(tempfile.mkdtemp(prefix=f"invest_refresh_{ticker.lower()}_"))
    cache_root.mkdir(parents=True, exist_ok=True)
    pre_existing = [str(path.relative_to(cache_root)) for path in cache_root.rglob("*") if path.is_file()]
    http = CachedHttpClient(cache_dir=cache_root, user_agent=sec_user_agent(), min_interval_seconds=0.12)
    local_ai = ai_client is None
    if local_ai:
        ai_client = OpenAIClient(api_key=env("OPENAI_API_KEY"), budget_eur=budget_eur, http=http, cache_dir=cache_root / "_ai_cache")
    ai_before = ai_client.usage_summary()
    interventions = []
    # 1. Identity and market profile.
    identity = resolve_unseen_company(http, ticker)
    company_id = ticker.lower()
    market = _profile_snapshot(ticker, http, identity, as_of)
    if exchange:
        market["requested_exchange"] = exchange
    if (market.get("beta_detail") or {}).get("status") == "computed_short_window_provider_limited":
        interventions.append("beta_fallback_warning: EODHD short-window daily beta used because FMP beta unavailable; beta is lower-confidence and should be sensitivity-tested")
    if market["price_currency"] != str(reporting_currency or market["price_currency"]):
        # reporting_currency is an override for SEC facts, not market price; keep listing currency for valuation.
        pass
    point_in_time_status = "quotes_within_requested_cutoff"
    if market.get("retrieved_at"):
        try:
            if datetime.fromisoformat(str(market["retrieved_at"])) > as_of:
                point_in_time_status = "quote_retrieved_after_requested_cutoff"
        except ValueError:
            point_in_time_status = "quote_timestamp_unparseable"
    # 2. Financial statements, intermediate results, reconciliation, FX/ADS and claim gaps.
    financial_package = acquire_financial_package(
        ticker=ticker,
        cik=identity["cik"],
        identity_name=identity["name"],
        market=market,
        http=http,
        as_of=as_of,
        exchange=exchange,
        reporting_currency_override=reporting_currency,
        refresh=refresh,
        allow_fmp=bool(market.get("fmp_available", True)),
    )
    fq = financial_package["financial_data_quality"]
    if fq["fx_translation"]["status"] != "verified":
        raise ValidationError(f"{ticker}: FX translation unavailable")
    ads = financial_package["ads_ratio"]
    if not market.get("market_cap"):
        actuals_for_cap = financial_package["company_inputs"]["actuals"]
        raw_sec_shares = actuals_for_cap.get("shares_outstanding") or actuals_for_cap.get("diluted_shares")
        if raw_sec_shares and ads.get("ratio"):
            market["market_cap"] = float(market["price"]) * (float(raw_sec_shares) / float(ads["ratio"]))
            market["market_cap_source"] = "EODHD price x SEC share count / estimated ADS ratio fallback"
            interventions.append("market_cap_fallback: FMP profile market cap unavailable; computed from EODHD price and SEC shares/ADS ratio")
    # Compute historical growth early for peer size/growth basket selection and economic validation.
    history_rows = financial_package["company_inputs"].get("history", [])
    revs = [(float(r["metrics"]["revenue"]), str(r["period_end"])) for r in history_rows if (r.get("metrics") or {}).get("revenue")]
    if len(revs) >= 2 and revs[0][0] > 0:
        years = max(1, int(revs[-1][1][:4]) - int(revs[0][1][:4]))
        financial_package["financial_data_quality"]["history_cagr"] = (revs[-1][0] / revs[0][0]) ** (1 / years) - 1
    # 3. Automatic peer discovery (independent of multiples).
    sec = SecEdgarClient(http)
    submissions, _ = sec.fetch_submissions(identity["cik"])
    peers = discover_peers(
        ticker=ticker,
        cik=identity["cik"],
        company_name=identity["name"],
        submissions=submissions,
        subject_market=market,
        subject_valuation_currency=market["price_currency"],
        subject_annual_report_date=(fq.get("annual_report_date") if isinstance(fq.get("annual_report_date"), str) else str(fq.get("annual_report_date"))),
        subject_accounting_standard=(financial_package["company_inputs"]["actuals"].get("reporting_standard")),
        subject_profile=market,
        http=http,
        as_of=as_of,
        subject_revenue_m=(float(financial_package["company_inputs"]["actuals"].get("revenue") or 0.0) / float(financial_package["fx_translation"].get("reporting_per_valuation") or 1.0)),
        subject_revenue_cagr=financial_package["financial_data_quality"].get("history_cagr"),
        subject_capex_pct_revenue=(
            float(financial_package["company_inputs"]["actuals"].get("capex") or 0.0) / float(financial_package["company_inputs"]["actuals"].get("revenue") or 1.0)
            if financial_package["company_inputs"]["actuals"].get("revenue")
            else None
        ),
    )
    # 4. Initial public evidence acquisition.
    acquisition = run_initial_acquisition(
        company_id=company_id,
        identity={**identity, "ticker": ticker},
        financial_package=financial_package,
        peers=peers,
        market=market,
        http=http,
        as_of=as_of,
        depth=depth,
        fixtures=fixtures,
    )
    # 5. Recursive dependency research (M5.1 planner + deterministic estimator + shared scenarios).
    dependencies = run_generic_dependency_research(
        company_id=company_id,
        identity={**identity, "ticker": ticker},
        financial_package=financial_package,
        acquisition=acquisition,
        market=market,
        ai_client=ai_client,
        as_of=as_of,
        depth=depth,
        fixtures=fixtures,
        horizon_quarters=4,
        valuation_horizon=horizon,
    )
    evidence = acquisition["evidence"]
    evidence_by_id = {record["evidence_id"]: record for record in evidence}
    # 6. Company research (business, management, guidance, red flags, news, geopolitical, sector).
    # Temporary profile for research/fallback (full profile built after we have fallback).
    company_for_profile = {
        "company_id": company_id,
        "ticker": ticker,
        "entity_name": identity["name"],
        "reporting_currency": financial_package["reporting_currency"],
        "valuation_currency": market["price_currency"],
        "fx_translation": {"reporting_per_valuation": financial_package["fx_translation"]["reporting_per_valuation"]},
        "share_ratio": ads["ratio"],
        "actuals": financial_package["company_inputs"]["actuals"],
        "market": market,
        "annual_filing": financial_package["company_inputs"]["annual_filing"],
        "notes": "Unified generic analysis input acquired dynamically; demo fixtures are not used.",
        "derived_notes": [],
    }
    incomes = float(financial_package["company_inputs"]["actuals"].get("revenue") or 0.0)
    op_income = float(financial_package["company_inputs"]["actuals"].get("operating_income") or 0.0)
    if incomes <= 0 or op_income <= 0:
        raise ValidationError(
            f"{ticker}: generic analyze requires positive historical revenue and operating income; loss-making turnaround path is refused without explicit financing/turnaround evidence"
        )
    archetype = _classify_archetype(market)
    if archetype != "operating company":
        raise ValidationError(
            f"{ticker}: automatic generic analyze currently supports operating companies; archetype {archetype!r} requires specialized bank/REIT/insurer assumptions not yet generated by this pipeline"
        )
    # Build initial profile with dummy fallback to support claims/currency conversion.
    preliminary_fallback = _fallback_assumptions(history_rows, financial_package["company_inputs"]["actuals"], horizon)
    preliminary_fallback["archetype"] = archetype
    profile = build_profile(company_for_profile, preliminary_fallback, _load_cap_data(fixtures), company_id=company_id, ticker=ticker)
    # 7. Company research using M4 roles and deterministic helpers.
    research = build_company_research(
        profile=profile,
        company_inputs=financial_package["company_inputs"],
        history=history_rows,
        evidence=evidence,
        conditions_report=acquisition["conditions_report"],
        market=market,
        peers=peers,
        financial_data_quality=financial_package["financial_data_quality"],
        ai_client=ai_client,
    )
    # 8. Cost of capital with peer beta inputs and domicile country exposure.
    cap_data = _load_cap_data(fixtures)
    exposures, exposure_basis, exposure_warning = _country_exposure(market, cap_data)
    if exposure_warning:
        interventions.append(f"country_exposure_fallback:{exposure_warning}")
    beta_own = market.get("beta")
    beta_data = {"company_beta": {"beta": beta_own, "source": "FMP profile beta", "window": "provider estimate"} if beta_own is not None else None, "peers": _peer_beta_data(peers)["peers"]}
    if beta_own is None:
        beta_data["company_beta"] = {"beta": 1.0, "source": "fallback beta 1.0 (FMP beta unavailable)", "window": "fallback"}
        interventions.append("beta_fallback: FMP profile beta unavailable; used 1.0 with disclosed low confidence")
    cost_cap = build_cost_of_capital(
        profile,
        cap_data,
        company_id=company_id,
        exposures=exposures,
        exposure_basis=exposure_basis + "; peer beta set from discovered peer profiles",
        beta_data=beta_data,
    )
    # 9. Fallback forecast assumptions and AI forecast proposal.
    fallback_fixture = _fallback_assumptions(history_rows, financial_package["company_inputs"]["actuals"], horizon)
    fallback_fixture["archetype"] = archetype
    # Fallback anchors based on profile actuals in valuation currency and history ratios are currency invariant.
    prompt_profile = {
        "company_id": company_id,
        "name": profile["name"],
        "ticker": ticker,
        "archetype": archetype,
        "reporting_currency": profile["reporting_currency"],
        "valuation_currency": profile["valuation_currency"],
        "shares_m": profile["shares"],
        "actuals": profile["actuals"],
        "history": history_rows,
        "claims": {
            k: v
            for k, v in profile["claims"].items()
            if k
            not in {
                "excess_cash",
                "total_debt",
                "leases",
                "minority_interest",
                "preferred_stock",
                "other_claims",
                "nonoperating_assets",
                "finance_lease_liabilities",
                "operating_lease_liabilities",
                "short_term_investments",
                "cash_and_equivalents",
            }
        },
    }
    proposal = propose_forecast_assumptions(
        ai_client,
        company_id=company_id,
        profile=prompt_profile,
        evidence=evidence,
        dependencies_summary=_dependency_summary(dependencies),
        horizon=horizon,
        compact=True,
    )
    base_assumptions, ai_validation = build_base_assumptions(
        fallback_fixture,
        proposal if proposal.get("payload") else None,
        horizon=horizon,
        evidence_by_id=evidence_by_id,
        profile=profile,
    )
    ai_validation["proposal_call"] = proposal.get("call")
    ai_validation["proposal_mode"] = proposal.get("mode")
    # Terminal assumptions proposed by AI (optional; fallback used if absent/rejected).
    saved_terminal = {}
    for row in ai_validation.get("accepted", []):
        if row.get("metric") in {"terminal_growth", "terminal_roi", "terminal_margin"} and row.get("values"):
            value = float(row["values"][-1])
            if row["metric"] == "terminal_growth" and not -0.05 <= value <= 0.08:
                continue
            if row["metric"] in {"terminal_roi", "terminal_margin"} and not 0 < value <= 1:
                continue
            saved_terminal[row["metric"]] = {"value": value, "provenance": row.get("provenance"), "rationale": row.get("rationale"), "mechanism": row.get("mechanism")}
    assumptions_fixture = _terminal_fixture(fallback_fixture, saved_terminal)
    # 10. Economic validation + adversarial review before acceptance.
    economic_validation = validate_economic_forecast(
        profile=profile,
        assumptions=base_assumptions,
        ai_validation=ai_validation,
        history=history_rows,
        peers=peers,
        evidence=evidence,
        conditions=acquisition["conditions_report"],
        dependencies=dependencies,
        horizon=horizon,
    )
    final_base_assumptions = economic_validation.get("accepted_assumptions", base_assumptions)
    adversarial = run_adversarial_review(
        ai_client=ai_client,
        profile=profile,
        assumptions=final_base_assumptions,
        evidence=evidence,
        economic_validation=economic_validation,
        peers=peers,
        dependencies=dependencies,
        conditions=acquisition["conditions_report"],
    )
    ai_validation["economic_validation"] = economic_validation
    ai_validation["adversarial_review"] = adversarial
    # 11. Independent valuation with dependency schedules, peer method, scenarios, reverse DCF, sensitivities.
    provider = _scenario_schedule_provider(profile, dependencies)
    valuation = value_company(
        profile,
        cost_cap,
        base_assumptions=final_base_assumptions,
        assumptions_fixture=assumptions_fixture,
        valuation_assumptions_all={"scenarios": GENERIC_SCENARIOS},
        evidence_by_id=evidence_by_id,
        peer_metrics=_peer_metrics_for_engine(peers),
        ai_validation=ai_validation,
        horizon=horizon,
        dependency_schedule_provider=provider,
    )
    valuation["cost_of_capital"] = cost_cap
    valuation["profile"] = profile
    # 12. Claim bounds, uncertainty and conditional/refusal handling.
    claims_bounds = _compute_claim_bounds(profile, peers, financial_package["company_inputs"].get("stale_metrics", {}), valuation)
    if adv_high := [c for c in adversarial.get("material_challenges", []) if str(c.get("severity", "")).lower() == "high"]:
        interventions.append(f"adversarial_high_severity_challenges:{len(adv_high)}")
    # 13. Freeze internal valuation BEFORE external analyst data retrieval.
    frozen_payload = build_frozen_valuation_payload(profile, valuation, as_of, include_refused_methods=False)
    frozen = freeze_valuation(frozen_payload, as_of=as_of)
    frozen_at = iso_utc(datetime.now(UTC))
    # 14. External analyst cross-checks acquired only after freeze.
    external_raw = fetch_external_analyst_checks(
        http,
        ticker=ticker,
        fmp_key=env("FMP_API_KEY"),
        finnhub_key=env("FINNHUB_API_KEY"),
        skip_fmp=not bool(market.get("fmp_available", True)),
    )
    external_for_compare = external_raw
    try:
        external_comparison = compare_frozen_to_external(frozen_valuation=frozen, external=external_for_compare)
    except (ValidationError, ValueError, KeyError) as exc:
        external_comparison = {"error": f"{type(exc).__name__}: {exc}", "difference": {"external_target_consensus": None}}
    # 15. Optional repeated AI forecast stability for this company (separate budget).
    stability = None
    if stability_runs and stability_runs > 1:
        fallback_base, fallback_validation = build_base_assumptions(fallback_fixture, None, horizon=horizon, evidence_by_id=evidence_by_id, profile=profile)
        stability_context = {
            "profile": profile,
            "cost_cap": cost_cap,
            "fallback": {**fallback_fixture, "base_assumptions": fallback_base, "ai_validation": fallback_validation},
            "evidence": evidence,
            "valuation_assumptions_all": {"scenarios": GENERIC_SCENARIOS},
            "peer_metrics": _peer_metrics_for_engine(peers),
            "prompt_profile": prompt_profile,
            "history": history_rows,
            "peers": peers,
            "conditions": acquisition["conditions_report"],
            "dependencies": dependencies,
            "primary_value": valuation.get("base_value_per_share"),
            "primary_metrics": _metrics_from_run(final_base_assumptions, assumptions_fixture),
            "as_of": iso_utc(as_of),
        }
        stability = run_forecast_stability(
            companies={company_id: stability_context}, runs_per_company=int(stability_runs), budget_eur=float(stability_budget_eur), horizon=horizon, cache_root=cache_root / "_stability"
        )
        stability = stability["companies"].get(company_id)
    # 16. Confidence, uncertainty and attractiveness separation.
    confidence = _confidence_and_uncertainty(
        profile=profile,
        financial_package=financial_package,
        research=research,
        peers=peers,
        dependencies=dependencies,
        valuation=valuation,
        economic_validation=economic_validation,
        adversarial=adversarial,
        claims_bounds=claims_bounds,
        stability=stability,
        market=market,
    )
    eligibility = assess_eligibility(
        evidence_count=len(evidence),
        research=research,
        financial_data_quality=financial_package["financial_data_quality"],
        valuation=valuation,
        claims_bounds=claims_bounds,
        economic_validation=economic_validation,
        adversarial=adversarial,
        peers=peers,
        confidence=confidence,
        stability=stability,
        provenance={
            "actuals": profile["actuals"],
            "claims": profile["claims"],
            "short_window_beta": (market.get("beta_detail") or {}).get("status") == "computed_short_window_provider_limited",
            "fx_ads_low_confidence": ads.get("confidence") == "low" or financial_package["fx_translation"].get("status") != "verified",
            "newer_interim_filed": bool(financial_package["financial_data_quality"].get("newer_interim_filed")),
        },
    )
    # Scenario-specific forecasts and valuation range.
    scenarios = {}
    for sid, row in (valuation.get("scenarios") or {}).items():
        if not isinstance(row, dict):
            continue
        scenarios[sid] = {
            "value_per_share": row.get("value_per_share"),
            "upside_downside_pct": ((row.get("value_per_share") / profile["price"] - 1.0) * 100.0) if row.get("value_per_share") is not None and profile["price"] else None,
            "scenario_type": row.get("scenario_type"),
            "comprehensive_adverse_base_favorable_case": row.get("comprehensive_adverse_base_favorable_case"),
            "channels_modeled": row.get("channels_modeled"),
            "channels_omitted": row.get("channels_omitted"),
            "interpretation_note": row.get("interpretation_note"),
            "financial_estimates": row.get("financial_estimates"),
        }
    scenario_values = [row["value_per_share"] for row in scenarios.values() if row.get("value_per_share") is not None]
    method_values = [
        ((m.get("outputs") or {}).get("value_per_share")) for m in valuation.get("methods", []) if m.get("applicable", True) and (m.get("outputs") or {}).get("value_per_share") is not None
    ]
    range_low = min([*scenario_values, *method_values, claims_bounds.get("low_value_per_share", 0.0)]) if (scenario_values or method_values) else None
    range_high = max([*scenario_values, *method_values, claims_bounds.get("high_value_per_share", 0.0)]) if (scenario_values or method_values) else None
    valuation_range = {
        "low": range_low,
        "base": valuation.get("base_value_per_share"),
        "high": range_high,
        "basis": "min/max of scenario values, applicable method outputs and claim-bound equity range; not a probability-weighted confidence interval",
        "claim_bound_low": claims_bounds.get("low_value_per_share"),
        "claim_bound_high": claims_bounds.get("high_value_per_share"),
        "method_values": method_values,
        "scenario_values": scenario_values,
    }
    # Dependency integrated valuation changes per shared scenario.
    dependency_value_impacts = {}
    base_value = valuation.get("base_value_per_share")
    for sid in ("GLOBAL_INFLATION_SHOCK", "SUPPLY_DISRUPTION", "TARIFF_ESCALATION_PARTIAL_YEAR", "GLOBAL_STRONGER_GROWTH", "GLOBAL_CONTRACTION"):
        if sid in scenarios and scenarios[sid].get("value_per_share") is not None and base_value:
            dependency_value_impacts[sid] = {
                "value_delta_per_share": scenarios[sid]["value_per_share"] - base_value,
                "value_change_pct": (scenarios[sid]["value_per_share"] / base_value - 1.0) * 100.0,
                "channels_modeled": scenarios[sid].get("channels_modeled"),
            }
    # 17. Assemble research report result.
    ai_after = ai_client.usage_summary()
    ai_usage = {
        "calls": int(ai_after.get("calls", 0)) - int(ai_before.get("calls", 0)),
        "input_tokens": int(ai_after.get("input_tokens", 0)) - int(ai_before.get("input_tokens", 0)),
        "output_tokens": int(ai_after.get("output_tokens", 0)) - int(ai_before.get("output_tokens", 0)),
        "estimated_cost_usd": float(ai_after.get("estimated_cost_usd", 0.0)) - float(ai_before.get("estimated_cost_usd", 0.0)),
        "estimated_cost_eur": float(ai_after.get("estimated_cost_eur", 0.0)) - float(ai_before.get("estimated_cost_eur", 0.0)),
    }
    http_metrics = http.metrics()
    source_urls = sorted(
        {
            str(url)
            for url in [
                *((financial_package["company_inputs"].get("source_urls") or {}).values()),
                market.get("source_url"),
                *external_raw.get("sources", []),
                *[record.get("source_url") for record in evidence],
            ]
            if url
        }
    )
    point_estimate_justified = not claims_bounds.get("point_estimate_refused")
    result = {
        "milestone": "Generic Research Integration and Valuation Reliability",
        "mode": "unified_generic_analysis",
        "as_of": iso_utc(as_of),
        "ticker": ticker,
        "exchange": exchange or market.get("exchange"),
        "research_depth": depth,
        "horizon_years": horizon,
        "identity": {**identity, "ticker": ticker, "exchange": exchange or market.get("exchange"), "reporting_currency": financial_package["reporting_currency"]},
        "market": market,
        "point_in_time": {"requested_as_of": iso_utc(as_of), "market_retrieved_at": market.get("retrieved_at"), "status": point_in_time_status},
        "financial_package": {k: v for k, v in financial_package.items() if k != "fmp_statements"},
        "financial_data_quality": financial_package["financial_data_quality"],
        "fx_translation": financial_package["fx_translation"],
        "ads_ratio_estimate": ads,
        "profile": profile,
        "claims": profile["claims"],
        "claim_bounds": claims_bounds,
        "point_estimate_justified": point_estimate_justified,
        "point_estimate_refusal_reasons": claims_bounds.get("refusal_reasons", []),
        "base_value_per_share_published": valuation.get("base_value_per_share") if point_estimate_justified else None,
        "base_value_per_share_conditional": valuation.get("base_value_per_share"),
        "cost_of_capital": cost_cap,
        "peers": peers,
        "peer_metrics_for_engine": _peer_metrics_for_engine(peers),
        "research": research,
        "evidence": evidence,
        "evidence_summary": {
            "total_records": len(evidence),
            "by_kind": {kind: sum(1 for r in evidence if r.get("kind") == kind) for kind in sorted({r.get("kind") for r in evidence})},
            "unique_source_urls": len(source_urls),
            "unique_domains_or_sources": sorted({str(r.get("provider") or "unknown") for r in evidence}),
            "source_urls": source_urls[:120],
        },
        "conditions_report": acquisition["conditions_report"],
        "conditions_context": acquisition["conditions_context"],
        "dependencies": dependencies,
        "dependency_summary": _dependency_summary(dependencies),
        "dependency_value_impacts": dependency_value_impacts,
        "forecast": {
            "assumptions": final_base_assumptions,
            "assumptions_fixture": assumptions_fixture,
            "ai_proposal": {k: proposal.get(k) for k in ("mode", "call", "payload")} if isinstance(proposal, dict) else {},
            "ai_validation": {k: v for k, v in ai_validation.items() if k != "adversarial_review"},
            "economic_validation": economic_validation,
            "adversarial_review": adversarial,
            "base_forecast": valuation.get("base_forecast"),
        },
        "valuation": valuation,
        "valuation_model": {
            "methods": valuation.get("methods"),
            "method_combination": valuation.get("method_combination"),
            "scenarios": scenarios,
            "sensitivities": valuation.get("sensitivity"),
            "driver_contributions": valuation.get("driver_contributions"),
            "terminal_value_dependence": valuation.get("terminal_value_dependence"),
            "reverse_dcf": valuation.get("reverse_dcf"),
            "market_implied": valuation.get("market_implied"),
            "uncertainty_confidence": confidence,
            "valuation_range": valuation_range,
            "investment_attractiveness": {
                "base_upside_downside_pct": valuation.get("base_upside_downside_pct"),
                "bear_upside_downside_pct": scenarios.get("bear", {}).get("upside_downside_pct"),
                "bull_upside_downside_pct": scenarios.get("bull", {}).get("upside_downside_pct"),
                "external_target": (external_comparison.get("difference") or {}).get("external_target_consensus"),
                "internal_vs_external_pct": (external_comparison.get("difference") or {}).get("internal_vs_external_pct"),
                "note": "Attractiveness is reported separately from confidence/data/model quality and business risk.",
            },
        },
        "frozen_valuation": frozen,
        "freeze_order": {"internal_frozen_at": frozen_at, "frozen_before_external": True, "original_freeze_claim": "internal valuation frozen before external analyst retrieval in this run"},
        "external_analyst_comparison": {
            "raw": external_raw,
            "comparison": external_comparison,
            "retrieved_after_internal_freeze": True,
            "note": "Internal valuation was frozen before external analyst data were fetched; external targets never mutate frozen internal value.",
        },
        "ai_stability": stability,
        "confidence": confidence,
        "eligibility": eligibility,
        "ai_usage": ai_usage,
        "cache": {
            "cache_root": str(cache_root),
            "pre_existing_files": pre_existing,
            "created_files": len([p for p in cache_root.rglob("*") if p.is_file()]),
            "http_metrics_totals": http_metrics.get("totals"),
            "http_provider_metrics": http_metrics.get("providers"),
            "warm_or_cold": "cold_empty" if not pre_existing else "warm_or_prepopulated",
        },
        "interventions": interventions,
        "limitations": list(
            dict.fromkeys(
                [
                    *((financial_package["financial_data_quality"] or {}).get("warnings", [])),
                    *(claims_bounds.get("refusal_reasons", [])),
                    "Country risk premium exposure uses domicile as a single-country fallback unless stated otherwise; production revenue/asset geography mapping is not yet automated.",
                    "AI forecast assumptions are structurally and economically validated but remain analyst-reviewable estimates; adversarial challenges and stability dispersion widen uncertainty rather than guarantee correctness.",
                    "Generic pipeline currently supports operating companies with positive historical operating income; bank/REIT/insurer/negative-margin turnarounds are explicitly refused pending specialized assumption acquisition.",
                    "External analyst targets are consensus context only and are not used to change internal assumptions.",
                ]
            )
        ),
        "report_context": {
            "archetype": archetype,
            "horizon_years": horizon,
            "research_depth": depth,
        },
    }
    return result
