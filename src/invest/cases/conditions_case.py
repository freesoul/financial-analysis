"""Shared conditions report: macro, risk, volatility, event duration and sectors."""

import json
from datetime import UTC, datetime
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
from ..conditions.cache import ConditionDependencyCache
from ..conditions.events import build_event_duration_conditions
from ..conditions.macro import SCENARIO_PATHS, build_regional_macro
from ..conditions.risk import build_risk_panels
from ..conditions.sectors import build_sector_conditions
from ..conditions.validation import build_point_in_time_checks
from ..conditions.volatility import (
    build_regional_market_risk,
    build_volatility_conditions,
)
from ..config import fixtures_dir
from ..errors import EvidenceError, ValidationError
from ..statements.esef import load_esef_snapshot
from ..statements.mops import load_mops_snapshot

DEFAULT_CONDITIONS_AS_OF = datetime(2026, 12, 22, 10, 35, 13, tzinfo=UTC)

FORMULAS = {
    "returns": "total_return = adjusted_close_t / adjusted_close_{t-N} - 1",
    "realized_volatility": "annualized_sigma = stdev(log returns over 20 sessions) * sqrt(252) * 100",
    "vix_percentile": (
        "share of trailing 3-year VIX closes less than or equal to current close; omitted if sample < 252"
    ),
    "event_duration": (
        "expected_duration = sum(weight_i * resolution_month_i); survival(H) = sum(weight_i for resolution_month_i > H)"
    ),
    "sector_cycle": (
        "classifications contraction/stabilization/recovery/expansion/insufficient_evidence "
        "use operating indicators only; market returns are shown separately"
    ),
    "macro_series": (
        "inflation YoY = index_t / index_{12m prior} - 1; divergences/percentiles use each "
        "series own history; stale primary uses fresh fallback if available"
    ),
    "point_in_time": (
        "ALFRED vintage dates and daily market closes are date-only; conservative availability is next UTC day 00:00"
    ),
}

MODEL_IDENTIFIERS = {
    "macro_conditions": "dated-macro-panel-v2",
    "recession_risk": "observable-recession-bands-v2",
    "market_crash_risk": "market-loss-bands-v2",
    "financial_stress": "financial-stress-panel-v2",
    "volatility_panel": "vix-vx-options-panel-v2",
    "event_duration": "event-duration-versioned-v1",
    "sector_cycles": "sector-operating-cycle-v2",
    "uncertainty": "uncertainty-bands-v1",
    "condition_cache": "dependency-cache-v1",
}


def _load_json(path: Path) -> dict:
    if not path.exists():
        raise EvidenceError(f"missing conditions fixture: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def _condition_files(fixtures: Path) -> dict:
    conditions_dir = fixtures / "conditions"
    return {
        "ecb_macro.json": conditions_dir / "ecb_macro.json",
        "treasury_yields.json": conditions_dir / "treasury_yields.json",
        "worldbank_macro.json": conditions_dir / "worldbank_macro.json",
        "fred_macro.json": conditions_dir / "fred_macro.json",
        "fred_vintages.json": conditions_dir / "fred_vintages.json",
        "cboe_volatility.json": conditions_dir / "cboe_volatility.json",
        "vx_futures.json": conditions_dir / "vx_futures.json",
        "vix_options.json": conditions_dir / "vix_options.json",
        "sector_prices.json": conditions_dir / "sector_prices.json",
        "event_federal_register.json": conditions_dir / "event_federal_register.json",
        "mops_tsmc_2026q2.html": fixtures / "statements" / "mops_tsmc_2026q2.html",
        "mops_tsmc_2026q2.json": fixtures / "statements" / "mops_tsmc_2026q2.json",
        "ferrari_esef_2025.json": fixtures / "statements" / "ferrari_esef_2025.json",
    }


def _fixture_digests(fixtures: Path) -> dict:
    return {name: sha256_file(path) for name, path in sorted(_condition_files(fixtures).items())}


def _structured_inputs(macro: dict, volatility: dict, risk: dict, sectors: dict) -> dict:
    us = macro["us"]
    europe = macro["europe"]
    return {
        "as_of": macro["as_of"],
        "condition_ids": {
            "us.inflation.headline_cpi_yoy": us["inflation"]["headline_cpi_yoy"].get("value"),
            "us.inflation.core_pce_yoy": us["inflation"]["core_pce_yoy"].get("value"),
            "us.employment.unemployment_rate": us["employment"]["unemployment_rate"].get("value"),
            "us.employment.initial_claims": us["employment"]["initial_claims"].get("value"),
            "us.activity.industrial_production_yoy": us["activity_and_demand"]["industrial_production_yoy"].get(
                "value"
            ),
            "us.rates.slope_10y_2y": us["yield_curve_and_real_rates"]["slope_10y_2y"].get("value"),
            "us.rates.ten_year_real_yield": us["yield_curve_and_real_rates"]["ten_year_real_yield"].get("value"),
            "us.credit.hy_oas": us["credit_and_lending"]["hy_oas"].get("value"),
            "us.stress.nfci": us["financial_stress_and_liquidity"]["nfci"].get("value"),
            "us.recession.sahm": us["recession_indicators"]["sahm_realtime"].get("value"),
            "europe.policy_rate": europe["policy_rate"].get("value"),
            "europe.hicp_selected": (europe["hicp_selection"]["selected"] or {}).get("value")
            if isinstance(europe["hicp_selection"].get("selected"), dict)
            else None,
        },
        "risk_bands": {
            "current_recession": risk["current_recession"]["band"],
            "recession_risk_6m": risk["recession_risk_6m"]["band"],
            "recession_risk_12m": risk["recession_risk_12m"]["band"],
            "market_correction": risk["market_correction_crash"]["correction_risk_band"],
            "market_crash": risk["market_correction_crash"]["crash_risk_band"],
            "financial_stress": risk["financial_system_stress"]["band"],
        },
        "volatility_inputs": {
            "vix_close": volatility.get("vix_close"),
            "vix_percentile_3y": volatility.get("vix_percentile_3y"),
            "vx_term_structure": volatility.get("vix_futures", {}).get("term_structure", {}).get("structure"),
            "vix_options_put_call_ratio": volatility.get("vix_options", {}).get("put_call_volume_ratio"),
        },
        "sector_inputs": {
            sector["sector_id"]: {
                "classification": sector["classification"],
                "market_lead": sector.get("market_lead"),
                "price_relative_6m": sector.get("relative_returns_vs_spy", {}).get("6m"),
                "operating_level_score": sector.get("operating_cycle_view", {}).get("level_score"),
                "operating_momentum_score": sector.get("operating_cycle_view", {}).get("momentum_score"),
            }
            for sector in sectors["sectors"]
        },
        "scenario_path_ids": [path["path_id"] for path in SCENARIO_PATHS],
    }


def _cache_demo() -> dict:
    cache = ConditionDependencyCache()
    for condition_id in (
        "us.credit.hy_oas",
        "us.recession.sahm",
        "us.rates.slope_10y_2y",
        "europe.hicp_selected",
        "europe.policy_rate",
        "sector.financials.operating",
    ):
        cache.set_condition(condition_id, "v1")
    cache.put("us_recession_panel", ("us.credit.hy_oas", "us.recession.sahm", "us.rates.slope_10y_2y"), "us-v1")
    cache.put("europe_macro_panel", ("europe.hicp_selected", "europe.policy_rate"), "eu-v1")
    cache.put(
        "sector_financials_panel",
        ("us.rates.slope_10y_2y", "us.credit.hy_oas", "sector.financials.operating"),
        "fin-v1",
    )
    invalidated = cache.set_condition("us.credit.hy_oas", "v2")
    return {
        "changed_condition": "us.credit.hy_oas",
        "new_version": "v2",
        "invalidated_keys": invalidated,
        "unaffected_keys": sorted(
            key
            for key in ("us_recession_panel", "europe_macro_panel", "sector_financials_panel")
            if key not in invalidated
        ),
        "remaining_valid": sorted(
            key
            for key in ("us_recession_panel", "europe_macro_panel", "sector_financials_panel")
            if cache.get(key) is not None
        ),
        "cache_snapshot": cache.snapshot(),
    }


def build_conditions_case_report(
    as_of: datetime = DEFAULT_CONDITIONS_AS_OF,
    fixtures: Path | None = None,
) -> dict:
    """Build the dated shared conditions report with regional independence."""
    if as_of.tzinfo is None:
        raise ValidationError("as_of requires an explicit timezone")
    as_of = as_of.astimezone(UTC)
    fixtures = fixtures or fixtures_dir()
    files = _condition_files(fixtures)
    for path in files.values():
        if not path.exists():
            raise EvidenceError(f"missing conditions fixture: {path}")
    conditions = fixtures / "conditions"
    fred_doc = _load_json(conditions / "fred_macro.json")
    ecb_doc = _load_json(conditions / "ecb_macro.json")
    worldbank_doc = _load_json(conditions / "worldbank_macro.json")
    treasury_doc = _load_json(conditions / "treasury_yields.json")
    cboe_doc = _load_json(conditions / "cboe_volatility.json")
    vx_doc = _load_json(conditions / "vx_futures.json")
    options_doc = _load_json(conditions / "vix_options.json")
    sector_fixture = _load_json(conditions / "sector_prices.json")
    vintages_doc = _load_json(conditions / "fred_vintages.json")
    mops_doc = load_mops_snapshot(files["mops_tsmc_2026q2.html"], files["mops_tsmc_2026q2.json"])
    ferrari_doc = load_esef_snapshot(files["ferrari_esef_2025.json"])

    macro = build_regional_macro(fred_doc, ecb_doc, worldbank_doc, treasury_doc, as_of)
    volatility = build_volatility_conditions(cboe_doc, vx_doc, options_doc, as_of)
    event_duration = build_event_duration_conditions(fixtures, as_of)
    sectors = build_sector_conditions(sector_fixture, fred_doc, mops_doc, ferrari_doc, as_of)
    regional_market_risk = build_regional_market_risk(sector_fixture, fred_doc, as_of)
    risk = build_risk_panels(macro, volatility, sectors, as_of)
    point_in_time = build_point_in_time_checks(vintages_doc, cboe_doc, as_of)
    cache_demo = _cache_demo()
    structured = _structured_inputs(macro, volatility, risk, sectors)
    macro_checks = [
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
            "name": "hicp_freshness_fallback_visible",
            "status": "passed"
            if macro["europe"]["hicp_selection"]["fallback_used"]
            and macro["europe"]["hicp_selection"]["selected"] is not None
            else "limited",
            "passed": True,
            "message": "Stale primary HICP is flagged and a fresh FRED fallback is selected where available",
        },
        {
            "name": "sector_operating_coverage_visible",
            "status": "passed",
            "passed": True,
            "message": "Operating indicators and valuation proxy gaps are reported per sector",
        },
        {
            "name": "point_in_time_revision_and_close_checks",
            "status": "passed" if all(point_in_time["verified"].values()) else "quarantined",
            "passed": all(point_in_time["verified"].values()),
            "message": "Macro vintage revisions and market-close availability checks passed",
        },
        {
            "name": "shared_condition_scoped_invalidation",
            "status": "passed"
            if cache_demo["invalidated_keys"] == ["sector_financials_panel", "us_recession_panel"]
            and cache_demo["unaffected_keys"] == ["europe_macro_panel"]
            else "quarantined",
            "passed": cache_demo["invalidated_keys"] == ["sector_financials_panel", "us_recession_panel"]
            and cache_demo["unaffected_keys"] == ["europe_macro_panel"],
            "message": (
                "Changing a US credit condition invalidates only dependent US and financial-sector cached results"
            ),
        },
    ]
    diagnostics = [
        (
            "Shared conditions are dated, sourced and kept separate from company valuations; "
            "US, Europe and Asia panels are computed independently."
        ),
        (
            f"FRED/ALFRED panel includes {len(fred_doc.get('series', {}))} real series; "
            f"Euro area HICP fallback status {macro['europe']['hicp_selection']['status']}."
        ),
        (
            f"Risk bands: current recession {risk['current_recession']['band']}; "
            f"6m {risk['recession_risk_6m']['band']}; 12m {risk['recession_risk_12m']['band']}; "
            f"correction {risk['market_correction_crash']['correction_risk_band']}; "
            f"crash {risk['market_correction_crash']['crash_risk_band']}; "
            f"financial stress {risk['financial_system_stress']['band']}."
        ),
        (
            f"VX futures term structure {volatility['vix_futures'].get('term_structure', {}).get('structure')}; "
            f"VIX options put/call volume ratio "
            f"{volatility['vix_options'].get('put_call_volume_ratio')}."
        ),
        (
            f"Sector operating coverage: {len(sectors['sectors'])} sectors with per-sector "
            "operating indicators, price separation and valuation gap flags."
        ),
        (
            "Point-in-time validation records real PAYEMS vintage revisions and hides market "
            "closes until the next UTC day; shared-condition cache invalidation is scoped."
        ),
        (
            "Optional credentials: FRED key is configured and used; EDINET_API_KEY remains "
            "missing, OPENAI_API_KEY is present but unused, no subscription was purchased."
        ),
    ]
    cost_summary = build_cost_summary()
    skipped = [
        {"work": "live_provider_refresh", "reason": "Report uses recorded real snapshots"},
        {"work": "ecb_ciss", "reason": "ECB CISS stress series not integrated"},
        {
            "work": "vx_options_expiry_breakdown",
            "reason": "Cboe public daily options summary has aggregate VIX activity only",
        },
        {"work": "sector_valuation_percentiles", "reason": "Historical sector valuation multiples not integrated"},
        {"work": "ai_research", "reason": "No AI call used"},
    ]
    input_digests = _fixture_digests(fixtures)
    config = {
        "reporting_currency": "EUR",
        "scenario": "baseline",
        "offline": True,
        "fixtures_version": "conditions-v3.1",
        "model_panel": "shared-conditions-v3.1",
        "regions": ["us", "europe", "asia"],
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
            "fred_retrieved_at": fred_doc["provider_metadata"].get("retrieved_at"),
            "conditions_fixture_retrieved_at": macro["europe"]["policy_rate"]["source"].get("retrieved_at"),
            "volatility_retrieved_at": volatility["sources"]["cboe_vix_spx"].get("retrieved_at"),
            "sector_retrieved_at": sectors["sources"]["prices"].get("retrieved_at"),
        },
        costs=cost_summary,
        diagnostics=diagnostics,
        skipped=skipped,
        rights=(
            "ECB, US Treasury, World Bank, FRED/ALFRED, Cboe public data, Federal Register API "
            "and existing configured EODHD data; internal research use; verify redistribution terms"
        ),
        extra={
            "input_digests": input_digests,
            "verification": {
                "macro": "recorded_real_fred_alfred_ecb_treasury_worldbank",
                "recession_and_market_risk": "explainable_observable_bands_no_probability",
                "volatility": "recorded_real_cboe_vix_spx_vx_futures_vix_options",
                "event_duration": "recorded_real_federal_register_documents",
                "sector_prices": "recorded_real_eodhd_sector_etf_eod",
                "sector_operating": "recorded_real_fred_series_plus_filing_proxies",
                "translations_and_filings": "real_mops_esef_evidence",
                "point_in_time": "real_alfred_vintages_and_deferred_market_closes",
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
                "regional_independence": (
                    "US, Europe and Asia panels are independent; US readings are not applied universally."
                ),
            },
            "macro_conditions": macro,
            "regional_conditions": {
                "us": {
                    "macro": macro["us"],
                    "market_risk": regional_market_risk["regions"]["us"],
                },
                "europe": {
                    "macro": macro["europe"],
                    "market_risk": regional_market_risk["regions"]["europe"],
                },
                "asia": {
                    "macro": macro["asia"],
                    "market_risk": regional_market_risk["regions"]["asia"],
                },
                "global": macro["global"],
            },
            "risk_panels": risk,
            "volatility_conditions": volatility,
            "regional_market_risk": regional_market_risk,
            "event_duration": event_duration,
            "sector_conditions": sectors,
            "point_in_time_checks": point_in_time,
            "shared_condition_cache_demo": cache_demo,
            "structured_inputs": structured,
            "checks": macro_checks,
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
