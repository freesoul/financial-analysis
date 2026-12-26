# pylint: disable=too-many-lines,line-too-long,too-many-locals,too-many-branches,too-many-statements,duplicate-code
# ruff: noqa: E501, RUF001
"""Build Milestone 7.5.4B.1 WP11 case studies (A-D) from cached evidence only.

Offline/deterministic: no network, no AI calls, portfolios untouched. Uses cached
primary-document bodies in .cache/invest/events/, cached company analyses in
.cache/invest/dev/m736_groupA/ (plus the frozen ADBE regression document), and
production APIs (activate_company_dependencies, revalue_event_scenario_via_engine,
summarize_company_event_intelligence, build_dependencies_research_report,
assess_beneficiary_candidates). Writes:
  docs/audit/m7_5_4b_1_case_studies.json
  docs/audit/m7_5_4b_1_case_studies.md
"""

from __future__ import annotations

import os

os.environ.setdefault("INVEST_OFFLINE", "1")

import html
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from invest.analysis.event_financial_integration import (  # noqa: E402
    activate_company_dependencies,
    revalue_event_scenario_via_engine,
)
from invest.analysis.event_pipeline import summarize_company_event_intelligence  # noqa: E402
from invest.analysis.event_transmission import assess_beneficiary_candidates, assess_event_thesis_change  # noqa: E402
from invest.cases.dependencies_research_case import build_dependencies_research_report  # noqa: E402

EVENTS_CACHE = ROOT / ".cache" / "invest" / "events"
GROUP_A = ROOT / ".cache" / "invest" / "dev" / "m736_groupA"
OUT_JSON = ROOT / "docs" / "audit" / "m7_5_4b_1_case_studies.json"
OUT_MD = ROOT / "docs" / "audit" / "m7_5_4b_1_case_studies.md"
AS_OF = "2026-12-26"

# Cache-key prefixes (full stems resolved by glob; the sidecar .json holds URL/date/sha).
E_EIA = "05b20f3b"
E_FRED_LONG = "a31e904a"
E_FRED_RECENT = "ad58848e"
E_FEDREG = "d5d3a53c"
E_ADBE = "53dc0cdf"
E_RHEINMETALL = "b611986d"
E_LEONARDO = "608b667a"
E_EU = "ca1feb50"
E_BAE = "4001ded6"


def _redact(url) -> str:
    return re.sub(r"api_key=[^&]*", "api_key=REDACTED", str(url or ""))


def _sidecar(prefix: str) -> dict:
    matches = sorted(EVENTS_CACHE.glob(f"{prefix}*.json"))
    assert matches, f"missing cached sidecar for {prefix}"
    path = matches[0]
    meta = json.loads(path.read_text(encoding="utf-8"))
    body = path.with_suffix(".body")
    return {
        "cache_key": path.stem,
        "url": _redact(meta.get("url")),
        "retrieved_at": meta.get("retrieved_at"),
        "status": meta.get("status"),
        "content_type": meta.get("content_type"),
        "sha256": meta.get("sha256"),
        "body_bytes": body.stat().st_size if body.exists() else None,
        "body_path": str(body.relative_to(ROOT)) if body.exists() else None,
    }


def _body_text(prefix: str) -> str:
    matches = sorted(EVENTS_CACHE.glob(f"{prefix}*.body"))
    assert matches, f"missing cached body for {prefix}"
    raw = matches[0].read_text(encoding="utf-8", errors="ignore")
    text = re.sub(r"<script.*?</script>", " ", raw, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r"<style.*?</style>", " ", text, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def _snippet(text: str, needle: str, before: int = 120, after: int = 280) -> str:
    idx = text.lower().find(needle.lower())
    assert idx >= 0, f"evidence needle not found: {needle!r}"
    return text[max(0, idx - before) : idx + after].strip()


def _load_result(path: Path) -> dict:
    payload = json.loads(path.read_text(encoding="utf-8"))
    results = payload.get("results") if isinstance(payload, dict) else None
    assert isinstance(results, list) and results and isinstance(results[0], dict), f"no results[0] in {path}"
    return results[0]


def _fmt(value, digits: int = 2) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, (int, float)):
        return f"{value:,.{digits}f}"
    return str(value)


# ---------------------------------------------------------------- evidence register
def build_evidence_register() -> dict:
    register: dict[str, dict] = {}
    specs = {
        "EV_EIA_STEO_05b20f3b": (E_EIA, "EIA Short-Term Energy Outlook, Global oil markets page (official Dec 8, 2026 release)"),
        "EV_FRED_BRENT_a31e904a": (E_FRED_LONG, "FRED DCOILBRENTEU daily Brent observations 2024-01-01..2026-12-26 (long pull)"),
        "EV_FRED_BRENT_ad58848e": (E_FRED_RECENT, "FRED DCOILBRENTEU recent daily Brent observations to 2026-12-25 (descending pull)"),
        "EV_FEDREG_2026_25447_d5d3a53c": (E_FEDREG, "Federal Register full text, FR Doc. 2026-25447 (BIS interim final rule)"),
        "EV_ADBE_EX99_53dc0cdf": (E_ADBE, "Adobe Q4/FY2026 earnings exhibit adbeex991q426.htm (SEC Ex-99.1)"),
        "EV_RHEINMETALL_b611986d": (E_RHEINMETALL, "Rheinmetall press release 17/12/2026, artillery ammunition call-off"),
        "EV_LEONARDO_608b667a": (E_LEONARDO, "Leonardo/Intermarine press release 23-12-2026, sixth next-generation minehunter addendum"),
        "EV_EU_EDIP_ca1feb50": (E_EU, "European Commission news article 21 December 2026, EDIP Common Procurement Action grants"),
        "EV_BAE_BLOCKED_4001ded6": (E_BAE, "BAE Systems press-release URL fetch result (blocked; insufficient)"),
    }
    for evidence_id, (prefix, label) in specs.items():
        meta = _sidecar(prefix)
        meta.update({"evidence_id": evidence_id, "label": label, "retrieval": "cached_cache_only_no_network_in_this_run"})
        register[evidence_id] = meta
    # Company-analysis cache provenance (file-level; these are large frozen documents).
    for ticker, fname in (("XOM", "xom_quick.json"), ("DAL", "dal_quick.json"), ("ASML", "asml_quick.json")):
        path = GROUP_A / fname
        assert path.exists(), f"missing cached analysis {path}"
        register[f"EV_ANALYSIS_{ticker}"] = {
            "evidence_id": f"EV_ANALYSIS_{ticker}",
            "label": f"Cached quick analysis {fname} (results[0] used; as_of 2026-12-20)",
            "path": str(path.relative_to(ROOT)),
            "bytes": path.stat().st_size,
            "retrieval": "cached_cache_only_no_network_in_this_run",
        }
    adbe_frozen = ROOT / "docs" / "audit" / "m7_3_6_1_regression_ADBE.json"
    register["EV_ANALYSIS_ADBE_FROZEN"] = {
        "evidence_id": "EV_ANALYSIS_ADBE_FROZEN",
        "label": "Frozen ADBE regression analysis docs/audit/m7_3_6_1_regression_ADBE.json (results[0])",
        "path": str(adbe_frozen.relative_to(ROOT)),
        "bytes": adbe_frozen.stat().st_size,
        "retrieval": "cached_cache_only_no_network_in_this_run",
    }
    register["EV_BAE_BLOCKED_4001ded6"]["key_facts"] = [
        "Cached body is 924 bytes and contains only an Incapsula block page ('Request unsuccessful'); no substantive BAE press-release text was acquired. Contents are NOT used."
    ]
    return register


# ---------------------------------------------------------------- Case A
def build_case_a(register: dict) -> dict:
    eia_text = _body_text(E_EIA)

    # FRED Brent observations (both pulls must agree on the latest print).
    def _fred_obs(prefix: str) -> dict:
        path = next(EVENTS_CACHE.glob(f"{prefix}*.body"))
        payload = json.loads(path.read_text(encoding="utf-8"))
        obs = {o["date"]: float(o["value"]) for o in payload.get("observations") or [] if o.get("value") not in (".", "", None)}
        return obs

    fred_long = _fred_obs(E_FRED_LONG)
    fred_recent = _fred_obs(E_FRED_RECENT)
    latest_date = max(fred_long)
    latest_value = fred_long[latest_date]
    assert latest_date == "2026-12-22" and abs(latest_value - 93.05) < 1e-9, (latest_date, latest_value)
    assert abs(fred_recent["2026-12-22"] - 93.05) < 1e-9
    selected_obs = {d: fred_recent[d] for d in ("2026-10-02", "2026-10-30", "2026-11-30", "2026-12-01", "2026-12-08", "2026-12-22") if d in fred_recent}
    window_peak_date = max(fred_recent, key=lambda d: fred_recent[d])

    xom_doc = _load_result(GROUP_A / "xom_quick.json")
    dal_doc = _load_result(GROUP_A / "dal_quick.json")

    # XOM disclosed sensitivity, verified from the cached 10-K excerpt record.
    xom_sens = ((xom_doc.get("dependencies") or {}).get("disclosed_sensitivities") or {}).get("sensitivities") or []
    xom_brent = [s for s in xom_sens if str(s.get("benchmark", "")).lower().startswith("brent")]
    assert len(xom_brent) == 1, xom_sens
    xom_sens = xom_brent[0]
    assert float(xom_sens["sensitivity_per_unit_m"]) == 700.0 and xom_sens["tax_basis"] == "after_tax"

    # DAL fuel edge in the cached analysis (quarterly sensitivity).
    dal_edges = (dal_doc.get("dependencies") or {}).get("dependencies") or []
    dal_fuel_edge = next(e for e in dal_edges if e.get("dependency_id") == "effective_fuel_price_expense")
    dal_q_sens = float((dal_fuel_edge.get("uncertainty") or {})["base"])
    assert abs(dal_q_sens - 1067.25) < 1e-9, dal_q_sens

    # Empirical Brent -> jet-fuel translation from the production M5.1 research report (fixtures replay, offline).
    research = build_dependencies_research_report(company_filter=["dal"])
    empirical = [m for m in (research.get("empirical_models") or []) if m.get("edge_id") == "brent_to_jet_price"]
    assert empirical, "brent_to_jet_price empirical model missing"
    emp = empirical[0]
    audit = emp.get("audit") or {}
    regime = audit.get("regime") or {}
    regimes = regime.get("regimes") or {}
    beta_high = float(regimes["high"]["beta"])  # USD/gallon per USD/bbl
    beta_low = float(regimes["low"]["beta"])
    threshold = float(regime["threshold_value"])
    assert abs(beta_high - 0.04027126744129782) < 1e-12 and abs(beta_low - 0.025892401754486) < 1e-12
    gallons_per_barrel = 42.0
    # Baseline Brent (93.05) is above the empirical threshold (67.862), so the high regime is the applicable one.
    assert latest_value >= threshold
    fuel_translation_high = {
        "delta_fuel_usd_per_gallon_per_brent_usd_per_bbl": beta_high,
        "estimation_method": "C_regression_derived_relationship",
        "evidence_ids": list(emp.get("evidence_ids") or []),
        "evidence_quote": (
            "Selected lag 0; regime slopes: independent_level < 67.862 -> 0.0258924 $/gal per $/bbl; "
            ">= 67.862 -> 0.0402713 $/gal per $/bbl; substituted formula slope*42 gives "
            "1.6914 jet USD/bbl per Brent USD/bbl in the high regime."
        ),
        "regression": {
            "edge_id": emp.get("edge_id"),
            "cause_id": emp.get("cause_id"),
            "effect_id": emp.get("effect_id"),
            "method": emp.get("method"),
            "sample_size_differences": audit.get("sample_size"),
            "coverage": [audit.get("coverage_start"), audit.get("coverage_end")],
            "frequency": audit.get("frequency"),
            "transform": audit.get("transform"),
            "selected_lag": audit.get("selected_lag"),
            "selected_beta_usd_per_gallon_per_usd_per_bbl": audit.get("selected_beta"),
            "full_sample_beta_usd_per_gallon_per_usd_per_bbl": audit.get("full_sample_beta"),
            "r2_lag0": (audit.get("lags_tested") or [{}])[0].get("r2"),
            "regime_threshold_usd_per_bbl": threshold,
            "slope_low_usd_per_gallon_per_usd_per_bbl": beta_low,
            "slope_high_usd_per_gallon_per_usd_per_bbl": beta_high,
            "jet_usd_per_bbl_per_brent_usd_per_bbl_high": beta_high * gallons_per_barrel,
            "jet_usd_per_bbl_per_brent_usd_per_bbl_low": beta_low * gallons_per_barrel,
            "gallons_per_barrel_declared_constant": gallons_per_barrel,
            "causal_status": emp.get("causal_status"),
            "limitations": emp.get("limitations"),
        },
        "limitations": [
            "Observational (differences) regression, not a causal estimate; refining/crack-spread mechanism is the causal story, statistics only calibrate magnitude.",
            "High/low regime split at Brent 67.862 USD/bbl is data-driven and may reflect structural breaks/mix; baseline Brent 93.05 places scenarios in the high regime unless price falls below threshold.",
            "Translation is Gulf Coast jet fuel vs Brent; Delta's all-in effective price also reflects basis, taxes, refinery (Monroe) economics, hedging and consumption response, none modelled here.",
        ],
    }
    fuel_translation_low = {
        **fuel_translation_high,
        "delta_fuel_usd_per_gallon_per_brent_usd_per_bbl": beta_low,
        "evidence_quote": "Low-regime sensitivity only (independent_level < 67.862 USD/bbl); shown as a sensitivity, not the main case.",
    }

    event = {
        "canonical_event_id": "EVT_OIL_EIA_2026_12",
        "title": "Middle East oil supply disruption constrains Hormuz flows (EIA STEO Dec 8, 2026)",
        "summary": (
            "EIA estimates Middle East crude production shut-ins averaged 3.2 mb/d in November 2026 "
            "(1.8 mb/d in October; 10.9 mb/d peak in May), flows through the Strait of Hormuz remain "
            "constrained, and Brent averaged $96/bbl in November before blowing back above that in early December."
        ),
        "event_category": "supply_disruption",
        "entities": [],
        "jurisdictions": ["GLOBAL"],
        "products": ["Brent crude oil"],
    }

    scenarios = [
        {
            "scenario_name": "short_lived_up5_12m",
            "label": "Short-lived +$5/bbl for 12 months, then back to baseline (terminal unchanged)",
            "factor_delta_usd_per_bbl": 5.0,
            "duration_months": 12,
            "horizon_years": 5,
            "structural_terminal_change": False,
            "assumption_origin": "analyst-chosen conditional scenario (NOT an EIA forecast)",
        },
        {
            "scenario_name": "persistent_up5_5y_terminal_unchanged",
            "label": "Persistent +$5/bbl across the 5-year forecast horizon; terminal value held at frozen base",
            "factor_delta_usd_per_bbl": 5.0,
            "duration_months": None,
            "horizon_years": 5,
            "structural_terminal_change": False,
            "assumption_origin": "analyst-chosen conditional scenario (NOT an EIA forecast)",
        },
        {
            "scenario_name": "normalization_down10_12m",
            "label": "Normalization -$10/bbl for 12 months, then back to baseline (terminal unchanged)",
            "factor_delta_usd_per_bbl": -10.0,
            "duration_months": 12,
            "horizon_years": 5,
            "structural_terminal_change": False,
            "assumption_origin": "analyst-chosen conditional scenario (NOT an EIA forecast)",
        },
    ]

    companies_out: dict[str, dict] = {}
    docs = {"XOM": xom_doc, "DAL": dal_doc}
    for ticker, doc in docs.items():
        rows = []
        for scen in scenarios:
            shock = {
                "commodity": "brent_crude",
                "factor_unit": "USD_per_bbl",
                "factor_delta": scen["factor_delta_usd_per_bbl"],
                "scenario_name": scen["scenario_name"],
                "duration_months": scen["duration_months"],
                "horizon_years": scen["horizon_years"],
            }
            if ticker == "DAL":
                shock["fuel_price_translation"] = fuel_translation_high
            activation = activate_company_dependencies(event, doc, shock=shock)
            valuation = revalue_event_scenario_via_engine(
                doc,
                event_id=event["canonical_event_id"],
                scenario_name=scen["scenario_name"],
                adjustments_by_line=activation.get("adjustments_by_line") or {},
                structural_terminal_change=bool(scen["structural_terminal_change"]),
                duration={"duration_months": scen["duration_months"], "label": scen["label"]},
            )
            act_row = (activation.get("activations") or [{}])[0]
            rows.append(
                {
                    "scenario_name": scen["scenario_name"],
                    "label": scen["label"],
                    "assumption_origin": scen["assumption_origin"],
                    "brent_delta_usd_per_bbl": scen["factor_delta_usd_per_bbl"],
                    "brent_scenario_level_usd_per_bbl": round(latest_value + scen["factor_delta_usd_per_bbl"], 2),
                    "duration_months": scen["duration_months"],
                    "structural_terminal_change": scen["structural_terminal_change"],
                    "activation_status": "activated" if activation.get("activations") else "refused_or_missing_bridge",
                    "activation": act_row,
                    "adjustments_by_line_usd_m": activation.get("adjustments_by_line"),
                    "missing_bridges": activation.get("missing_bridges"),
                    "refused": activation.get("refused"),
                    "valuation_status": valuation.get("status"),
                    "valuation_reasons": valuation.get("reasons"),
                    "original_intrinsic_value": valuation.get("original_intrinsic_value"),
                    "adjusted_intrinsic_value": valuation.get("adjusted_intrinsic_value"),
                    "intrinsic_value_change": valuation.get("intrinsic_value_change"),
                    "terminal_value_treatment": valuation.get("terminal_value_treatment"),
                }
            )
        companies_out[ticker] = {
            "cached_analysis": register[f"EV_ANALYSIS_{ticker}"]["path"],
            "baseline": {
                "base_value_per_share_usd": (doc.get("valuation") or {}).get("base_value_per_share"),
                "currency": (doc.get("valuation") or {}).get("valuation_currency"),
                "unit": (doc.get("valuation") or {}).get("unit"),
                "shares_m": (doc.get("valuation") or {}).get("shares"),
                "market_price": (doc.get("valuation") or {}).get("market_price"),
                "wacc": (doc.get("cost_of_capital") or {}).get("wacc"),
                "valuation_status": (doc.get("valuation") or {}).get("valuation_status"),
                "unresolved_claims": (doc.get("valuation") or {}).get("unresolved_claims"),
            },
            "scenarios": rows,
        }

    # Guards/sensitivities (production functions, main translation withheld / low regime).
    dal_no_translation = activate_company_dependencies(
        event,
        dal_doc,
        shock={"commodity": "brent_crude", "factor_unit": "USD_per_bbl", "factor_delta": 5.0, "scenario_name": "dal_no_translation_guard", "duration_months": 12, "horizon_years": 5},
    )
    dal_low = activate_company_dependencies(
        event,
        dal_doc,
        shock={
            "commodity": "brent_crude",
            "factor_unit": "USD_per_bbl",
            "factor_delta": 5.0,
            "scenario_name": "dal_low_regime_sensitivity_up5_12m",
            "duration_months": 12,
            "horizon_years": 5,
            "fuel_price_translation": fuel_translation_low,
        },
    )

    # Independent arithmetic reconstruction (uses only the disclosed/estimated sensitivity constants,
    # not the production activation function) for selected numerical effects.
    independent_checks: list[dict] = []
    for ticker, payload in companies_out.items():
        for row in payload["scenarios"]:
            delta = float(row["brent_delta_usd_per_bbl"])
            if ticker == "XOM":
                expected = delta * 700.0
                formula_text = "delta_brent * 700 USDm after-tax per USD/bbl"
            else:
                expected = delta * beta_high * dal_q_sens * 4.0
                formula_text = "delta_brent * beta_high_USD_per_gal_per_bbl * (1067.25 USDm per USD/gal per quarter * 4)"
            actual = (row.get("activation") or {}).get("annual_effect_m")
            actual_float = float(actual) if actual is not None else None
            independent_checks.append(
                {
                    "ticker": ticker,
                    "scenario_name": row["scenario_name"],
                    "formula": formula_text,
                    "brent_delta_usd_per_bbl": delta,
                    "independent_annual_effect_usd_m": round(expected, 6),
                    "production_activation_annual_effect_usd_m": actual_float,
                    "absolute_difference_usd_m": round(abs(expected - actual_float), 9) if actual_float is not None else None,
                    "matches_production": actual_float is not None and abs(expected - actual_float) < 1e-6,
                }
            )
    assert independent_checks and all(item["matches_production"] for item in independent_checks), independent_checks

    case = {
        "case_id": "A_oil_supply_disruption_xom_dal",
        "title": "Case A — Oil-supply disruption: ExxonMobil (XOM) vs Delta (DAL)",
        "event_vs_observation_vs_scenario": {
            "event_occurrence_established": {
                "statement": (
                    "A Middle East supply-side disruption occurred/documented: EIA (official, release Dec 8, 2026; "
                    "forecast completed Dec 3, 2026) estimates crude production shut-ins averaged 3.2 mb/d in "
                    "November 2026 (up from 1.8 mb/d in October, below a 10.9 mb/d peak in May), attacks on oil "
                    "infrastructure and constrained Strait of Hormuz flows (limited tanker availability, "
                    "ship-to-ship transfers, bypass routes) kept exports constrained into December."
                ),
                "quotes": [
                    _snippet(eia_text, "production shut-ins increased in November"),
                    _snippet(eia_text, "constrained oil flows through the Strait of Hormuz"),
                    _snippet(eia_text, "oil inventories are building"),
                ],
                "evidence_ids": ["EV_EIA_STEO_05b20f3b"],
            },
            "commodity_price_observation": {
                "statement": (
                    "FRED DCOILBRENTEU is a daily Brent spot observation series only. Latest print in both cached "
                    "pulls: 2026-12-22 = 93.05 USD/bbl. The observation establishes the price level on that date; "
                    "by itself it establishes neither the disruption nor its cause, and no causal attribution of "
                    "the Dec 22 print to the disruption is made here."
                ),
                "latest_date": latest_date,
                "latest_value_usd_per_bbl": latest_value,
                "selected_observations_usd_per_bbl": selected_obs,
                "peak_date_in_recent_pull": window_peak_date,
                "peak_value_usd_per_bbl_in_recent_pull": fred_recent[window_peak_date],
                "evidence_ids": ["EV_FRED_BRENT_a31e904a", "EV_FRED_BRENT_ad58848e"],
            },
            "eia_price_path_forecast_not_scenario_input": (
                "EIA forecasts Brent ~$95/bbl in December 2026, below $90/bbl in 2Q27 and ~$77/bbl average in 4Q27 "
                "as inventories build (+1.2 mb/d in 4Q26 after >2.0 mb/d draws in the prior two quarters) and "
                "Middle East (ex-Iran) production returns to pre-conflict averages by end-2Q27; Iran exports stay "
                "constrained. This is EIA's forecast path. The +/- scenario deltas below are analyst-chosen "
                "conditionals layered on the observed 93.05 baseline — they are NOT EIA forecasts and carry no probability."
            ),
            "duration_evidence": (
                "No intrinsic duration is assigned. EIA's conditional path implies normalization through 2027 "
                "(workarounds, UAE pipeline capacity expected online in 2027, inventory rebuild), while warning "
                "Hormuz flows 'will likely remain susceptible to disruption'. Persistence/reversal are monitored "
                "via shut-ins, tanker/transit flows, inventories and Brent level vs the 67.862 regime threshold."
            ),
        },
        "shared_mechanism": (
            "One shared Brent factor, two different company channels: XOM upstream earnings rise with Brent "
            "(disclosed after-tax sensitivity); DAL fuel expense rises with the effective jet-fuel price, which "
            "moves with Brent via the empirical refinery pass-through (NOT one-for-one per barrel). "
            "Brent beta and jet-fuel beta are kept distinct throughout."
        ),
        "xom_disclosed_sensitivity_verified": {
            "benchmark": xom_sens.get("benchmark"),
            "factor_unit": xom_sens.get("factor_unit"),
            "sensitivity_per_unit_m_usd": float(xom_sens["sensitivity_per_unit_m"]),
            "sensitivity_units": xom_sens.get("sensitivity_units"),
            "tax_basis": xom_sens.get("tax_basis"),
            "financial_metric": xom_sens.get("financial_metric"),
            "scope": xom_sens.get("scope"),
            "exclusions": xom_sens.get("exclusions"),
            "period_year": xom_sens.get("period_year"),
            "approximate_language": xom_sens.get("approximate_language"),
            "evidence_id_in_filing": xom_sens.get("evidence_id"),
            "source_url": _redact(xom_sens.get("source_url")),
            "quote": xom_sens.get("quote"),
            "derived": "+$5/bbl => +$3,500m after-tax upstream earnings (annual, before timing); -$10/bbl => -$7,000m. Scope is upstream consolidated + equity company only, excludes derivatives; it is NOT consolidated profit or FCFF without the explicit bridge recorded by the activation (after_tax_income line, engine applies without second tax; no incremental D&A/capex/WC assumed — disclosed assumption, see limitations).",
        },
        "dal_fuel_channel_verified": {
            "cached_edge_dependency_id": dal_fuel_edge.get("dependency_id"),
            "cached_edge_mechanism": dal_fuel_edge.get("mechanism"),
            "sensitivity_per_quarter_usd_m_per_usd_per_gallon": dal_q_sens,
            "derived_annual_sensitivity_usd_m_per_usd_per_gallon": dal_q_sens * 4.0,
            "derived_annual_consumption_gallons_m": dal_q_sens * 4.0,
            "note": (
                "4,269m gallons/year / 4 quarters = 1,067.25 USDm per USD/gallon per quarter at fixed consumption. "
                "The production activation multiplies the quarterly edge by 4 for a sustained annual effect. "
                "Without an empirical Brent->effective-jet-fuel translation the production function refuses to "
                "quantify (see guard below) — a barrel of Brent is never assumed to become a barrel/gallon of jet fuel 1:1."
            ),
            "fuel_price_translation_high_regime": fuel_translation_high,
            "fuel_price_translation_low_regime_sensitivity": fuel_translation_low,
        },
        "dal_no_translation_guard": {
            "activations": dal_no_translation.get("activations"),
            "missing_bridges": dal_no_translation.get("missing_bridges"),
            "interpretation": "Production guard works: with no verified translation, DAL Brent exposure is reported as a missing bridge, not quantified.",
        },
        "dal_low_regime_sensitivity": {
            "activation": (dal_low.get("activations") or [{}])[0],
            "adjustments_by_line_usd_m": dal_low.get("adjustments_by_line"),
            "interpretation": "Low-regime slope (0.0258924 $/gal per $/bbl) shown only as sensitivity; main case uses high regime because baseline Brent 93.05 > 67.862 threshold.",
        },
        "companies": companies_out,
        "independent_financial_impact_reconstruction": {
            "method": "Recomputed annual USDm operating/earnings effects from disclosed XOM Brent sensitivity and the independently fitted M5.1 empirical Brent->jet translation plus disclosed DAL gallon sensitivity, without calling the production activation function; then compared to production route outputs.",
            "max_absolute_difference_usd_m": max(item["absolute_difference_usd_m"] or 0.0 for item in independent_checks),
            "all_match": all(item["matches_production"] for item in independent_checks),
            "checks": independent_checks,
        },
        "opposing_effects_demonstrated": (
            "Same Brent delta: XOM intrinsic value rises when Brent rises (after-tax upstream sensitivity); "
            "DAL intrinsic value falls when Brent rises (pre-tax fuel cost). Signs reverse under normalization. "
            "See companies.XOM/DAL scenario tables for engine-computed deltas (USD/share, USDm EV/equity)."
        ),
        "double_counting_notes": [
            "Baseline valuations are frozen cached quick analyses as of 2026-12-20; FRED baseline print is 2026-12-22. Scenario deltas are incremental to those frozen baselines and are labelled analyst-chosen; no claim is made that the baseline already embeds (or excludes) Dec 22 Brent — overlap is unresolved and must be checked before any portfolio aggregation.",
            "XOM: disclosed sensitivity activation suppresses the overlapping native Brent dependency edge in the same call (production guard), avoiding double counting within the activation.",
            "DAL: only the effective-fuel-price edge is activated via the empirical translation; the qualitative brent_to_expense edge in the cached graph is not separately quantified.",
        ],
        "limitations": [
            "XOM bridge: after-tax upstream earnings sensitivity is applied as an after_tax_income adjustment with engine tax not re-applied and no incremental D&A/capex/working-capital modelled. Scope excludes derivatives and non-upstream segments; consolidated effect may differ (refining/chemicals offsets or amplifications unquantified; jet crack-spread edge in cached XOM graph is qualitative).",
            "DAL bridge: pre-tax operating-expense adjustment flows through engine cash tax; no fare pass-through, demand/capacity response, hedging, refinery (Monroe) margin offset, basis/timing lag modelled. Lag_months is 0 in all scenarios (immediate within-year effect as coded by _timed_path).",
            "Scenario price levels are mechanical deltas on the Dec 22, 2026 print (93.05). Brent regime (high/low at 67.862) is held at the high-regime slope even in the -$10 scenario (level 83.05 remains above threshold); a deeper fall below threshold would require the low-regime slope.",
            "Terminal value is held at the frozen base in every scenario (structural_terminal_change=False). A persistent 5-year shock therefore still does not capitalise into terminal value — by design; a structural claim would need separate evidence.",
            "Valuation deltas are conditional intrinsic-value changes, not predicted market-price moves. Frozen baselines are conditional on unresolved claims listed per company.",
            "EIA text documents constrained flows/shut-ins/volatility but does not, in the cached excerpt, name the conflict parties or a start date; none is asserted here. Causation between the disruption and any single daily Brent print is not established.",
        ],
    }
    register["EV_EIA_STEO_05b20f3b"]["key_facts"] = [
        "Release Dec 8, 2026; forecast completed Dec 3, 2026; next release Jan 12, 2027.",
        "Middle East production shut-ins averaged 3.2 mb/d in Nov 2026 (1.8 mb/d Oct; 10.9 mb/d peak in May); shut-ins essentially flat in Dec on constrained Hormuz flows.",
        "Brent averaged $96/bbl in Nov ($28/b lower than Oct), pushed back above November average in first week of Dec; EIA expects ~$95/bbl in Dec, below $90 in 2Q27, ~$77/bbl avg in 4Q27.",
        "Global inventories building >1.2 mb/d in 4Q26 after falling >2.0 mb/d avg over prior two quarters; 2026 consumption ~2.3 mb/d below 2025 (China + Middle East air-travel/economic reduction cited).",
    ]
    register["EV_FRED_BRENT_a31e904a"]["key_facts"] = [f"Daily DCOILBRENTEU 2024-01-01..2026-12-26 ({len(fred_long)} non-missing obs extracted); latest {latest_date} = {latest_value} USD/bbl."]
    register["EV_FRED_BRENT_ad58848e"]["key_facts"] = [
        f"Recent descending pull to 2026-12-25; confirms 2026-12-22 = 93.05 USD/bbl; peak in pull {window_peak_date} = {fred_recent[window_peak_date]} USD/bbl."
    ]
    register["EV_EIA_STEO_05b20f3b"]["quotes"] = case["event_vs_observation_vs_scenario"]["event_occurrence_established"]["quotes"]
    return case


# ---------------------------------------------------------------- Case B
def build_case_b(register: dict) -> dict:
    rule_text = _body_text(E_FEDREG)
    asml_doc = _load_result(GROUP_A / "asml_quick.json")
    from invest.analysis.event_intelligence import company_context

    ctx = company_context(asml_doc)
    rule_products = [
        "large-scale helium refrigeration systems",
        "cryogenic electronic computer design automation (Cryo-ECAD) software",
        "ultra-stable resonator cavities",
        "backside power delivery (BSPD) software and technology",
    ]
    # Substantive excerpt for the pipeline: SUMMARY + DATES + license-requirement paragraphs from the cached full text.
    excerpt = (
        _snippet(rule_text, "worldwide licensing requirement", 200, 900)
        + " "
        + _snippet(rule_text, "This rule is effective December 15, 2026", 100, 400)
        + " "
        + _snippet(rule_text, "worldwide license requirement for the new items in ECCNs", 100, 700)
    )
    item = {
        "item_id": register["EV_FEDREG_2026_25447_d5d3a53c"]["cache_key"],
        "source_id": "federal_register",
        "title": "Implementation of Certain Controls on Critical Quantum and Semiconductor Technologies (FR Doc. 2026-25447)",
        "summary": excerpt,
        "text": excerpt,
        "url": register["EV_FEDREG_2026_25447_d5d3a53c"]["url"],
        "document_id": "2026-25447",
        "published_at": "2026-12-15",
        "discovered_at": "2026-12-15",
        "publisher": "Federal Register / Bureau of Industry and Security",
        "accessible": True,
        "entities": [],
        "jurisdiction": ["US"],
        "products": rule_products,
        "event_category": "export_control",
        "lifecycle_status": "effective",
        "discovery_only": False,
    }
    # NOTE: entities intentionally empty — the rule does not name ASML, and no ASML entity is injected.
    # Applicability is tested by the pipeline against ASML's cached product/geography context.
    doc2 = dict(asml_doc)
    doc2["ticker"] = "ASML"
    doc2["as_of"] = AS_OF
    bundle = {"as_of": AS_OF, "documents": [item]}
    pipeline = summarize_company_event_intelligence(doc2, depth="quick", online=False, event_bundle=bundle, event_cache_dir=str(EVENTS_CACHE))
    events = pipeline.get("events") or []
    assert events, "ASML pipeline produced no events"
    ev = events[0]
    asml_products = list(ctx.get("products") or [])
    matched_exact = sorted({p.lower() for p in rule_products} & {p.lower() for p in asml_products})

    case = {
        "case_id": "B_semiconductor_export_restrictions_asml",
        "title": "Case B — Semiconductor export restrictions (FR 2026-25447) vs ASML; TSMC/NVIDIA context",
        "rule_established": {
            "document": "Federal Register Vol. 91 No. 239 (Dec 15, 2026), FR Doc. 2026-25447, BIS interim final rule, RIN 0694-AK17, Docket 260918-0010",
            "action": "Interim final rule (enacted/effective), NOT a pending bill or proposal. Comments due Feb 16, 2027 do not suspend effectiveness.",
            "effective_date": "2026-12-15",
            "jurisdiction": "US Export Administration Regulations (EAR); worldwide licensing requirement under new Regional Stability (RS) reason for control, Sec. 742.6(a)(15)/(b)(16), applications reviewed case-by-case.",
            "controlled_categories_exact": rule_products,
            "eccns_implicated": ["3A004", "3D007", "3D008", "3E001 (for 3A004 commodities)", "3E005", "6A004.a.5", "6A005.d.7/.e.4", "6C004.g", "6E001 (for listed 6A/6C commodities)"],
            "licensing_notes": [
                "License exceptions limited to GOV (Sec. 740.11(b) US Government provision) and STA (Sec. 740.20(c)(1)) for Country Group A:5 destinations.",
                "Deemed-export/deemed-reexport exclusion for specified 3E/6E technology and 3D008 software unless to persons whose most recent citizenship/permanent residency is Country Group D:1 or D:5.",
                "Items treated as critical technologies for CFIUS purposes under 50 U.S.C. 4565(a)(6)(A)(ii) via the RS reason.",
            ],
            "quotes": [
                _snippet(rule_text, "worldwide licensing requirement", 0, 700),
                _snippet(rule_text, "This rule is effective December 15, 2026", 0, 300),
                _snippet(rule_text, "reviewed on a case-by-case basis", 200, 300),
            ],
            "evidence_ids": ["EV_FEDREG_2026_25447_d5d3a53c"],
        },
        "production_pipeline_run": {
            "depth": "quick",
            "online": False,
            "ai_calls": pipeline.get("ai_calls"),
            "canonical_event_count": pipeline.get("canonical_event_count"),
            "material_event_count": pipeline.get("material_event_count"),
            "potential_lead_count": pipeline.get("potential_lead_count"),
            "event": ev,
            "geopolitical_exposure_summary": pipeline.get("geopolitical_exposure_summary"),
            "duration_summary": pipeline.get("duration_summary"),
            "relevance_counts": pipeline.get("relevance_counts"),
            "economic_transmission_summary": pipeline.get("economic_transmission_summary"),
            "entities_injected_for_asml": False,
            "products_supplied_from_official_rule": rule_products,
        },
        "asml_product_scope_test": {
            "asml_products_from_cached_context": asml_products,
            "asml_geography_sales_from_cached_context": ctx.get("geography_sales"),
            "asml_geography_production_from_cached_context": ctx.get("geography_production"),
            "exact_product_name_overlap_with_rule": matched_exact,
            "pipeline_matched_products": (ev.get("geopolitical_applicability") or {}).get("matched_products"),
            "assessment": (
                "ASML's cached products are lithography systems and services (EXE, NXE, Arf Immersion/Dry, Krf, Iline, "
                "metrology/inspection, new/used systems, service & field options). None is a large-scale helium "
                "refrigeration system, Cryo-ECAD software, ultra-stable resonator cavity, or BSPD software/technology. "
                "The shared word 'systems' (e.g. ASML 'New Systems' vs 'helium refrigeration systems') is not a product "
                "match and the pipeline correctly returns matched_products=[]."
            ),
            "classification": {
                "rule_event_occurred": "established (effective restriction, verified_primary)",
                "direct_legal_applicability_to_asml": "not established / no direct scope match (geographic_exposure_without_direct_scope_match)",
                "production_materiality": ev.get("materiality_classification"),
                "investor_use": "relevant_but_immaterial contextual lead only; monitor — do NOT book as a verified material ASML revenue/valuation event.",
            },
        },
        "contrast_in_scope_category": (
            "Contrast: a firm actually selling Cryo-ECAD design software, BSPD software/technology, large-scale helium "
            "refrigeration systems for quantum computers, or ultra-stable resonator cavities subject to the listed ECCNs "
            "would face a worldwide US licence requirement from Dec 15, 2026 (case-by-case RS review; only GOV/STA-A:5 "
            "exceptions) — i.e. direct_legal_applicability_likely for that product/destination, subject to ECCN thresholds "
            "and deemed-export rules in the full text. That is the category ASML lithography does not fall into on cached evidence."
        ),
        "tsmc_nvidia_context": {
            "established": (
                "Nothing in the cached rule excerpt or cached ASML context establishes that TSMC or NVIDIA sells/uses "
                "the four controlled categories as covered items, nor names them. ASML cached segment lines reference "
                "logic/memory customer groupings but the extracted context does not name TSMC/NVIDIA as customers for "
                "these categories. No direct product coverage is asserted for either company."
            ),
            "unresolved_indirect_exposure": (
                "Second-order channels remain unresolved: (i) customers' quantum/BSPD programmes could face licence "
                "friction affecting fab/equipment demand; (ii) US-origin content/EAR reach into non-US supply chains is a "
                "legal question not answered by the excerpt; (iii) STA A:5 eligibility vs case-by-case outcomes by destination. "
                "These are monitoring questions, not quantified exposures."
            ),
            "evidence_gaps": [
                "No cached TSMC/NVIDIA company analysis or product filing excerpt in the evidence set for this case.",
                "No evidence mapping any ASML named customer to Cryo-ECAD/BSPD/helium-refrigeration procurement.",
                "Full ECCN threshold text beyond the excerpt not relied upon for company-level conclusions.",
            ],
        },
        "quantification_decision": {
            "decision": "justified refusal to quantify",
            "reason": (
                "No supported affected revenue share, licence-denial probability, destination mix for controlled items, "
                "or ASML product overlap exists. Applying a generic semiconductor multiple or assuming China/other revenue "
                "at risk would fabricate materiality. Production pipeline likewise applied zero quantitative relationships, "
                "and valuation is correctly unchanged."
            ),
            "break_even_question_preserved": "What disclosed revenue (if any) involves US-subject Cryo-ECAD/BSPD/helium/refrigerator items, and what licence outcomes by destination? Until answered, exposure_scope remains unknown (pipeline: missing specific_affected_business_or_dependency, exposure_scope_or_explicit_unknown, reason_magnitude_could_matter).",
        },
        "duration": {
            "production_result": "duration_available=False; applicability=open_ended; median=None; basis=open_ended_or_no_explicit_expiration",
            "interpretation": "The IFR states no expiration. It remains in force unless amended/repealed after comment (comments due 2027-02-16). No 18-month or other generic duration is assigned. Observable indicators: final-rule revisions, licence grant/denial patterns, STA scope changes, customer disclosures.",
        },
        "monitoring_points": [
            "BIS final rule after Feb 16, 2027 comment close; any scope/threshold changes to ECCNs 3A004/3D007/3D008/3E005/6A004/6A005/6C004.",
            "ASML/peer disclosures naming quantum/BSPD-related product lines or US licence requirements (only then revisit direct applicability).",
            "Licence-exception STA A:5 destination practice and case-by-case RS outcomes for the four categories.",
            "Any Dutch/EU counterpart controls (none established in this cached evidence set — do not infer).",
        ],
        "limitations": [
            "Pipeline 'affected_business_or_dependency' tokens are noisy word fragments (see production_bugs_found); the structured applicability/matched_products fields, not those tokens, carry the conclusion.",
            "Jurisdiction overlap ['US'] reflects ASML's US sales geography in cached context; EAR worldwide licensing can reach non-US parties for US-subject items, but that legal reach to ASML specifically is unresolved, not established.",
            "Cached news items mentioning a pending semiconductor bill were deliberately not used: an enacted effective rule and a legislative proposal are different event kinds.",
        ],
    }
    register["EV_FEDREG_2026_25447_d5d3a53c"]["key_facts"] = [
        "BIS interim final rule effective 2026-12-15; worldwide RS licensing (case-by-case) for helium refrigeration systems, Cryo-ECAD, ultra-stable resonator cavities, BSPD software/technology.",
        "Four new ECCNs added, four revised; exceptions limited to GOV 740.11(b) and STA 740.20(c)(1) for Country Group A:5; comments due 2027-02-16.",
    ]
    register["EV_FEDREG_2026_25447_d5d3a53c"]["quotes"] = case["rule_established"]["quotes"]
    return case


# ---------------------------------------------------------------- Case C
def build_case_c(register: dict) -> dict:
    exhibit = _body_text(E_ADBE)
    frozen = _load_result(ROOT / "docs" / "audit" / "m7_3_6_1_regression_ADBE.json")

    mg = frozen.get("management_guidance") or {}
    rev_commit = next(c for c in (mg.get("commitments") or []) if c.get("metric") == "revenue" and c.get("period") == "FY2027")
    fixture_growth = ((frozen.get("forecast") or {}).get("assumptions_fixture") or {}).get("assumptions", {}).get("revenue_growth") or []
    odf = (frozen.get("forecast") or {}).get("operating_driver_forecast") or {}
    oda = (frozen.get("forecast") or {}).get("operating_driver_application") or {}
    fy26_rev_m = float((frozen.get("profile") or {}).get("actuals", {}).get("revenue"))
    guide_mid_m = float(rev_commit["midpoint"])
    guide_low_m, guide_high_m = float(rev_commit["low"]), float(rev_commit["high"])
    mg_growth = guide_mid_m / fy26_rev_m - 1.0
    independent_growth = float(fixture_growth[0]) if fixture_growth else None
    extra_week_m = 520.0
    extra_week_pct_of_fy26 = extra_week_m / fy26_rev_m
    underlying_growth_mid = (guide_mid_m - extra_week_m) / fy26_rev_m - 1.0
    underlying_range = [
        (guide_low_m - extra_week_m) / fy26_rev_m - 1.0,
        (guide_high_m - extra_week_m) / fy26_rev_m - 1.0,
    ]

    def _has(needle: str) -> bool:
        return needle.lower() in exhibit.lower()

    assert _has("$26.64 billion") and _has("$27.90 billion to $28.10 billion") and _has("approximately $520 million")
    assert _has("$28.10 billion") and _has("9.5%") and _has("over $450 million")
    assert _has("34.2 million shares") and _has("approximately $11 billion in operating cash flow")

    # Production event pipeline on the exhibit (offline, quick, no scenarios supplied).
    excerpt = exhibit[:6000]
    item = {
        "item_id": register["EV_ADBE_EX99_53dc0cdf"]["cache_key"],
        "source_id": "sec_edgar",
        "title": "Adobe Q4 FY2026 and FY2026 results; FY2027 targets (Ex-99.1)",
        "summary": excerpt,
        "text": excerpt,
        "url": register["EV_ADBE_EX99_53dc0cdf"]["url"],
        "document_id": "0000796343-26-000177",
        "published_at": "2026-12-09",
        "discovered_at": "2026-12-09",
        "publisher": "SEC EDGAR (Adobe Ex-99.1)",
        "accessible": True,
        "entities": ["ADBE"],
        "jurisdiction": ["US"],
        "products": [],
        "event_category": "earnings",
        "lifecycle_status": "reported",
        "discovery_only": False,
    }
    doc2 = dict(frozen)
    doc2["ticker"] = "ADBE"
    doc2["as_of"] = AS_OF
    pipeline = summarize_company_event_intelligence(
        doc2,
        depth="quick",
        online=False,
        event_bundle={"as_of": AS_OF, "documents": [item]},
        event_cache_dir=str(EVENTS_CACHE),
    )
    ev = (pipeline.get("events") or [{}])[0]

    prior_thesis = {
        "issuer_id": "ADBE",
        "origin": "user",
        "thesis": "Adobe can sustain roughly 11.3% FY2027 revenue growth as AI-first monetisation offsets competition and creativity maturity.",
    }
    thesis_reassessment = assess_event_thesis_change(
        ev,
        thesis=prior_thesis,
        company_assessment={
            "company_id": "ADBE",
            "thesis_impact": "weakens",
            "direction": "negative",
            "affected_assumption": "FY2027 revenue growth approximately 11.3% (history-anchored fixture fallback)",
            "evidence": ["EV_ADBE_EX99_53dc0cdf", "EARN_0000796343-26-000177"],
            "evidence_ids": ["EV_ADBE_EX99_53dc0cdf", "EARN_0000796343-26-000177"],
            "mechanism": (
                "Primary FY2027 guidance midpoint $28.00b implies ~5.10% reported revenue growth including ~$520m (~1.95%) "
                "from the 53rd week, or ~3.15% underlying; ending ARR is guided to ~3% growth (from +9.5% in FY26) and "
                "creativity subscription revenue is guided relatively flat. AI-first revenue (> $450m, ~1.7% of FY26 revenue) "
                "is too small to bridge the ~$1.65b year-one gap to an 11.3% path absent unbounded acceleration."
            ),
            "reason": (
                "Management's primary FY27 targets support materially lower growth than the prior 11.3% thesis assumption; "
                "the evidence weakens that assumption without proving the long-term decline case or an automatic model revision."
            ),
            "fundamentals_change": None,
            "quantitative_impact": {
                "management_implied_growth_y1": mg_growth,
                "prior_assumed_growth_y1": independent_growth,
                "year1_revenue_gap_at_guidance_midpoint_usd_m": round((1.0 + independent_growth) * fy26_rev_m - guide_mid_m, 1),
            },
            "quantitative_supported": True,
            "confidence": "moderate",
            "remaining_uncertainty": [
                "Management delivery vs conservative guidance",
                "AI-first revenue conversion to ARR and creativity seat retention",
                "Absence of peer/customer evidence in cached set",
            ],
            "next_event": "Q1 FY2027 actuals ex-53rd-week and ending-ARR net additions",
            "uncertainty_resolved": False,
        },
    )
    assert thesis_reassessment["classification"] == "weakens_thesis", thesis_reassessment
    assert thesis_reassessment["original_thesis_unchanged"] is True

    case = {
        "case_id": "C_adobe_forecast_disagreement",
        "title": "Case C — Adobe (ADBE): management ~5.1% vs independent ~11.3% FY2027 revenue growth",
        "primary_document_established": {
            "document": "Adobe Ex-99.1 earnings release (adbeex991q426.htm), Dec 9, 2026; FY2026 ended Nov 27, 2026",
            "url": register["EV_ADBE_EX99_53dc0cdf"]["url"],
            "evidence_ids": ["EV_ADBE_EX99_53dc0cdf"],
            "q4_fy26_revenue_usd_b": 6.87,
            "q4_total_revenue_growth_yoy": "11% reported (10% constant currency) — exhibit text. (Q4 subscription revenue $6.65b grew 12%; FY26 total revenue grew 12% reported / 11% cc. The +12% belongs to those lines, not Q4 total revenue.)",
            "fy26_revenue_usd_b": 26.64,
            "fy26_revenue_growth_yoy": "12% reported (11% constant currency)",
            "fy26_ai_first_revenue": "more than triples y/y to over $450m (subscription/credit-plan/enterprise-licence revenue from AI-native offerings)",
            "total_arr_exiting_fy26_usd_b": 28.10,
            "arr_growth_yoy_fy26": "9.5%",
            "rpo_usd_b": 23.36,
            "crpo_share": "66%",
            "fy26_operating_cash_flow_usd_b": 10.45,
            "buybacks": "8.2m shares in Q4; ~34.2m shares in FY26 (no dividend amount is stated in the extracted exhibit text; none is asserted)",
            "fy27_targets": {
                "revenue_usd_b_range": [27.90, 28.10],
                "revenue_midpoint_usd_b": 28.00,
                "non_gaap_operating_margin_assumption": "~45.0% FY27 (~46.5% Q1)",
                "diluted_share_count_assumption_m": "~365m FY27 (~380m Q1)",
                "ending_arr_growth": "~3%",
                "creativity_subscription_revenue": "relatively flat y/y",
                "productivity_subscription_revenue": "high single digits y/y",
                "cxo_subscription_revenue": "low double digits y/y",
                "operating_cash_flow_target_usd_b": "~11",
                "extra_week": "FY27 is a 53-week year; additional week in Q1 contributes ~$520m to Q1 and full-year revenue vs a typical 52-week year",
            },
            "quotes": [
                _snippet(exhibit, "$6.87 billion in its fourth quarter"),
                _snippet(exhibit, "revenue of $26.64 billion in FY2026"),
                _snippet(exhibit, "additional week to contribute approximately $520 million"),
                _snippet(exhibit, "expect ending ARR to grow approximately 3%"),
                _snippet(exhibit, "more than triples year over year to over $450 million"),
            ],
        },
        "forecast_disagreement_in_frozen_model": {
            "frozen_document": register["EV_ANALYSIS_ADBE_FROZEN"]["path"],
            "independent_history_anchored_growth_y1": independent_growth,
            "independent_basis": "assumptions_fixture revenue_growth[0] anchored to 2y reported CAGR 11.30% (revenue_cagr field). Milestone text rounds this debate as ~11.26%; the frozen file's exact value is 11.3047% and is used here.",
            "management_implied_growth_y1": mg_growth,
            "management_basis": f"FY27 guidance midpoint ${guide_mid_m:,.0f}m / FY26 actual ${fy26_rev_m:,.0f}m - 1 (commitment revenue:FY2027, published 2026-12-09, evidence EARN_0000796343-26-000177)",
            "guidance_range_growth": [guide_low_m / fy26_rev_m - 1.0, guide_high_m / fy26_rev_m - 1.0],
            "applied_model_path": {
                "operating_driver_application_prior_values": oda.get("prior_values"),
                "operating_driver_application_new_values": oda.get("new_values"),
                "applied_metric": oda.get("metric"),
                "basis_kind": oda.get("basis_kind"),
                "evidence_ids": oda.get("evidence_ids"),
                "note": "The frozen production model already replaced year-1 revenue growth with the structured-guidance value (5.0972%) via operating-driver guidance application. Both numbers coexist in the frozen doc (fixture fallback 11.3047% vs applied guidance 5.0972%) — the disagreement is preserved, not erased.",
            },
            "operating_driver_forecast_year1_growth": (odf.get("revenue_growth") or [None])[0],
        },
        "numerical_mechanism": {
            "extra_week_usd_m": extra_week_m,
            "extra_week_pct_of_fy26_revenue": extra_week_pct_of_fy26,
            "underlying_52week_growth_at_guidance_midpoint": underlying_growth_mid,
            "underlying_52week_growth_range": underlying_range,
            "arr_vs_revenue": "Exiting ARR $28.10b (+9.5% y/y) already exceeds FY26 revenue $26.64b, yet management guides ending-ARR growth to ~3% in FY27 — the forward recurring-revenue stock decelerates far below both the 12% FY26 revenue print and the 11.30% history anchor.",
            "mix_mechanism": "Creativity (largest subscription pool; Q4 $3.01b, +6% y/y in Q4) guided relatively flat in FY27, while Productivity (high-single) and CXO (low-double) grow faster from smaller bases — mix alone cannot reproduce 11%+ total growth without creativity re-acceleration. AI-first revenue (>$450m, ~1.7% of FY26 revenue at the disclosed floor) is growing >3x but off a small base; it does not arithmetically bridge a ~$1.6b gap between guidance-midpoint growth and an 11.3% path in year 1.",
            "gap_usd_m_midpoint_vs_independent_path": (1.0 + independent_growth) * fy26_rev_m - guide_mid_m,
            "interpretation": (
                "Primary evidence supports management's ~5.1% (reported, incl. 53rd week) / ~3.1% underlying expectation "
                "and makes the independent 11.30% extrapolation look stretched for FY27 unless creativity/AI monetisation "
                "re-accelerates sharply. This is an evidence weighting, not proof management will hit guidance."
            ),
        },
        "event_layer_pipeline_run": {
            "depth": "quick",
            "online": False,
            "ai_calls": pipeline.get("ai_calls"),
            "canonical_event_count": pipeline.get("canonical_event_count"),
            "material_event_count": pipeline.get("material_event_count"),
            "event": ev,
            "duration": (ev.get("duration") or {}),
            "event_scenarios_applied": pipeline.get("event_scenarios"),
            "what_it_did": "Verified the exhibit as a substantive reported financial result (verified_primary, reported_financial_result, material) with timing Dec 9, 2026; duration correctly not_applicable_for_disclosed_result.",
            "what_it_did_not_do": (
                "No forecast or valuation revision was performed by the event layer in this run: no event_scenarios were "
                "supplied, event_scenarios=[], and no financial-impact relationship was applied. The FY27 growth used in the "
                "frozen model came from structured management-guidance extraction/operating-driver application in the base "
                "analysis — NOT from this event-pipeline run. Claiming the event layer revised the forecast would be false."
            ),
        },
        "investment_thesis_reassessment": {
            "note": "Evaluative research-thesis reassessment from primary evidence; the frozen production forecast/disagreement was not overwritten (see event_layer_pipeline_run and forecast_disagreement_in_frozen_model).",
            "production_function": "invest.analysis.event_transmission.assess_event_thesis_change",
            "assessment": thesis_reassessment,
        },
        "what_would_resolve_uncertainty": [
            "Q1 FY27 print (53-week quarter): reported growth ex-$520m extra week; ending ARR net additions vs ~3% guide path.",
            "Creativity subscription revenue/churn and pricing (utilisation of AI credits add-on, enterprise renewals) — flat guide is the key swing factor.",
            "AI-first revenue conversion to ARR (>$450m floor disclosed; need recognised ARR run-rate, retention, cannibalisation of legacy creativity seats).",
            "Productivity (high-single) and CXO (low-double) delivery vs guide; any guidance raise/maintain at Q1/Q2.",
            "Counter-evidence to seek: competitor AI-tool adoption/pricing, customer seat contraction, FX/macro drag cited in targets.",
        ],
        "separation_of_effects": {
            "temporary_reporting_effect": "53rd week ~$520m (~1.95% of FY26 revenue) inflates reported FY27 growth; underlying ~3.1% at midpoint.",
            "company_specific_slowdown": "Guided ARR deceleration 9.5% -> ~3% and flat creativity subscription point to company-specific maturity/competition pressure, not yet proven structural decline.",
            "industry_wide_weakness": "Not established by this single exhibit; macro conditions are factored into targets per management, but no peer evidence is in this case's cached set.",
            "business_model_transition": "AI-first >3x growth and renamed Creativity/Productivity/CXO reporting support a transition narrative, but base share (~1.7% floor) is too small to offset guided deceleration in FY27.",
            "unresolved": "Whether ~3% ending-ARR growth is conservative guidance (beat-and-raise history) or a true run-rate; frozen model track-record evaluation count is 0 for this commitment (pending), so credibility is unproven in-model.",
        },
        "limitations": [
            "Single primary document (earnings exhibit). No call transcript, investor presentation, peer or customer evidence in the cached set for this case; competitive claims are therefore unresolved, not asserted.",
            "FY27 targets are forward-looking management statements (company itself flags macro/forward-looking uncertainty), not realised results.",
            "Independent 11.3047% is a history-CAGR fallback anchor in the frozen fixture, not a live analyst forecast; the applied forecast path already uses guidance for year 1 (see above).",
            "Pipeline materiality tokens (affected_business_or_dependency) are noisy fragments; classification fields are used instead (see production_bugs_found).",
        ],
    }
    register["EV_ADBE_EX99_53dc0cdf"]["key_facts"] = [
        "Q4 FY26 revenue $6.87b (+11% y/y total; subscription $6.65b +12%); FY26 revenue $26.64b (+12%); ARR exiting $28.10b (+9.5%); AI-first revenue >$450m (>3x).",
        "FY27 guides: revenue $27.90-28.10b incl. ~$520m 53rd week; ending ARR ~+3%; creativity subscription relatively flat; OCF ~$11b; buybacks 34.2m shares FY26.",
    ]
    register["EV_ADBE_EX99_53dc0cdf"]["quotes"] = case["primary_document_established"]["quotes"]
    return case


# ---------------------------------------------------------------- Case D
def build_case_d(register: dict) -> dict:
    rhein = _body_text(E_RHEINMETALL)
    leon = _body_text(E_LEONARDO)
    eu = _body_text(E_EU)
    bae_body = _body_text(E_BAE)
    assert "one billion euros" in rhein.lower() and "20 June 2024" in rhein
    assert "sixth" in leon.lower() and "23.8 billion" in leon
    assert "61 175 000" in eu and "11.22 billion" in eu
    assert "Request unsuccessful" in bae_body

    event = {
        "canonical_event_id": "EVT_EU_DEFENSE_2026_12",
        "title": "European defence procurement: direct orders (Rheinmetall, Leonardo/Intermarine) vs EU grant programme (EDIP)",
        "summary": "Signed call-off/addendum orders contrasted with a milestone-based EU grant allocation expected to leverage common procurement.",
        "event_category": "procurement",
    }
    candidates = [
        {
            "company_id": "Rheinmetall",
            "why_it_could_benefit": "Direct contracted supplier: Bundeswehr call-off under framework agreement for 155mm artillery ammunition worth over EUR1 billion, delivery by end of 2029, plants at full capacity.",
            "evidence": ["EV_RHEINMETALL_b611986d"],
            "available_capacity": "Plants Unterluss and Aschau operating at full capacity under this order; artillery ammunition production set to increase to up to 1.1 million rounds/year by 2030.",
            "timing": "Delivery scheduled by end of 2029 (press release 17 Dec 2026).",
            "margin_impact": "Not disclosed in press release — margin impact unknown.",
            "execution_risks": ["Annual delivery/phasing not disclosed", "Capacity ramp to 2030 execution", "Stockpile-replenishment purpose may not repeat at same scale"],
            "counterarguments": ["Order value is aggregate 'over EUR1b' with no unit price, annual split or cash timing"],
            "evidence_required": ["Annual revenue phasing 2027-2029", "Margin/price per round", "Order backlog recognition policy"],
        },
        {
            "company_id": "Leonardo (with Intermarine)",
            "why_it_could_benefit": "Co-contractor (RTI with Intermarine) signing NAVARM addendum for sixth next-generation coastal minehunter under July 2024 programme; backlog context EUR46.6b at end-2025.",
            "evidence": ["EV_LEONARDO_608b667a"],
            "differentiated_capability": "RTI co-contractor for CNG-C programme (first five vessels plus options for three further units; sixth now launched) including logistics support and essential equipment.",
            "timing": "Not disclosed in press release (signed 23 Dec 2026).",
            "margin_impact": "Not disclosed — contract value undisclosed.",
            "execution_risks": ["Leonardo revenue share within RTI undisclosed", "Delivery schedule undisclosed"],
            "counterarguments": ["Single vessel addendum within EUR46.6b backlog may be quantitatively minor"],
            "evidence_required": ["Contract value and Leonardo share", "Delivery/revenue schedule", "Margin"],
        },
        {
            "company_id": "BAE Systems",
            "why_it_could_benefit": "CV90 context referenced in blocked press-release URL cannot be verified from cached body.",
            "evidence": [],
            "evidence_required": ["Accessible substantive primary document"],
        },
    ]
    beneficiary = assess_beneficiary_candidates(event, candidates)

    case = {
        "case_id": "D_european_defense_contractors",
        "title": "Case D — European defence spending & contractors: Rheinmetall, Leonardo, BAE/EU (international, non-US-SEC workflow)",
        "evidence": {
            "rheinmetall": {
                "document": "Rheinmetall press release, 17/12/2026 (issuer primary source)",
                "url": register["EV_RHEINMETALL_b611986d"]["url"],
                "evidence_ids": ["EV_RHEINMETALL_b611986d"],
                "facts": [
                    "Bundeswehr call-off under framework agreement signed 20 June 2024: additional DM141 and DM151 projectiles and MTLS DM92 modular propellant charge systems.",
                    "Contract worth over EUR1 billion; delivery scheduled by end of 2029.",
                    "Order keeps Unterluss and Aschau plants operating at full capacity; primary purpose replenishing Bundeswehr/allied stockpiles.",
                    "By 2030 annual artillery ammunition production set to increase to up to 1.1 million rounds.",
                ],
                "quotes": [
                    _snippet(rhein, "worth over one billion euros"),
                    _snippet(rhein, "full capacity"),
                    _snippet(rhein, "1.1 million rounds"),
                ],
                "classification": "signed_order (call-off under framework) — direct beneficiary evidence for Rheinmetall",
            },
            "leonardo": {
                "document": "Leonardo/Intermarine joint press release, 23 December 2026 (issuer primary source)",
                "url": register["EV_LEONARDO_608b667a"]["url"],
                "evidence_ids": ["EV_LEONARDO_608b667a"],
                "facts": [
                    "RTI (Intermarine/IMMSI + Leonardo) signed Addendum with NAVARM for supply of the sixth Next-Generation Coastal Minehunter (CNG-C) for the Italian Navy.",
                    "Launched under July 2024 agreement: first five CNG-C vessels plus options for a further three units (5+3); sixth covers vessel, logistics support and essential equipment for full operational capability.",
                    "Contract value: undisclosed in the release (explicit gap).",
                    "2025 context figures stated in release boilerplate: new orders EUR23.8b, order backlog EUR46.6b, consolidated revenues EUR19.5b (book-to-bill ~1.22x; backlog ~2.39x 2025 revenue — arithmetic on issuer-stated figures, context only).",
                ],
                "quotes": [
                    _snippet(leon, "signing of the Addendum"),
                    _snippet(leon, "options for the procurement of a further three units"),
                    _snippet(leon, "new orders worth"),
                ],
                "classification": "signed_addendum/order (sixth vessel) — direct beneficiary evidence for RTI, Leonardo share/value unresolved",
            },
            "eu_commission": {
                "document": "European Commission news article, 21 December 2026 (DG Defence Industry and Space)",
                "url": register["EV_EU_EDIP_ca1feb50"]["url"],
                "evidence_ids": ["EV_EU_EDIP_ca1feb50"],
                "facts": [
                    "EUR61.2m (EUR61,175,000) grants allocated to first five EDIP Common Procurement Action projects; selected proposals submitted by 16 Member States and Norway plus OCCAR; first call closed 13 Oct 2026.",
                    "81% supports procurement of ammunition, missiles and other explosive weapons; remainder counter-drone systems.",
                    "Projects expected to leverage at least EUR11.22b in common procurement (missiles, counter-drone systems, torpedoes, naval mines) — expected procurement, not EU spend and not named-company revenue.",
                    "Support is grants based on financing not linked to costs, paid after predefined milestones. Second EDIP CPA call (EUR150m) open until 16 Feb 2027.",
                ],
                "quotes": [
                    _snippet(eu, "allocates €61.2 million"),
                    _snippet(eu, "leverage at least €11.22 billion"),
                    _snippet(eu, "financing not linked to costs"),
                ],
                "classification": "funding programme / grant allocation — NO direct contractor revenue established; beneficiaries unnamed in excerpt",
            },
            "bae_systems": {
                "document": "BAE Systems press-release URL fetch (cached body 924 bytes)",
                "url": register["EV_BAE_BLOCKED_4001ded6"]["url"],
                "evidence_ids": ["EV_BAE_BLOCKED_4001ded6"],
                "facts": [
                    "Cached body contains only 'Request unsuccessful. Incapsula incident ID...' — acquisition blocked/insufficient. No substantive BAE content is used or inferred (including any CV90/contract-value interpretation of the URL slug).",
                ],
                "classification": "insufficient evidence — unverified lead only; excluded from beneficiary support",
            },
        },
        "distinction_signed_vs_promised": {
            "political_promises_or_targets": "None of the three primary documents is a mere spending promise: Rheinmetall (framework call-off) and Leonardo (addendum) are signed contractual events; the EU item is an enacted grant allocation under EDIP CPA.",
            "approved_budgets_programmes": "EU EDIP CPA: EUR61.175m grants allocated; EUR11.22b is expected leveraged common procurement by states, not an EU budget line and not contractor revenue.",
            "signed_contracts_orders_backlog": "Rheinmetall >EUR1b call-off (delivery by end-2029); Leonardo sixth-vessel addendum (value undisclosed) within stated EUR46.6b backlog context.",
            "capacity_delivery_revenue_cash": [
                "Rheinmetall: capacity evidence strong (full-capacity plants; 1.1m rounds/year by 2030) but no annual revenue/cash phasing or margin disclosed.",
                "Leonardo: delivery schedule, RTI split and margin undisclosed; revenue recognition timing unknown.",
                "EU: milestone-based grant payments to project consortia/states; downstream contractor revenue/cash timing entirely undisclosed in excerpt.",
            ],
        },
        "production_beneficiary_assessment": beneficiary,
        "valuation_decision": {
            "decision": "justified refusal to quantify valuation/revenue uplift from these documents alone",
            "reasons": [
                "Rheinmetall: 'over EUR1b' aggregate to end-2029 with no annual split, unit economics, margin, working-capital or cash timing. Spreading EUR1b evenly (e.g. ~EUR333m/yr over 2027-29) would be an invented phasing — shown only to be rejected as a forecast.",
                "Leonardo: contract value undisclosed and Leonardo's RTI share undisclosed — any revenue estimate would be fabrication.",
                "EU: EUR61.2m grants and EUR11.22b expected leveraged procurement name no contractor, share, price or timing; converting programme totals into company revenue is expressly not done.",
                "BAE: blocked acquisition — no usable evidence.",
                "No cached frozen valuation/forecast/claims for Rheinmetall or Leonardo exist in the evidence set, so the engine revaluation path used in Case A cannot be run honestly for these issuers in this case.",
            ],
            "what_quantification_would_require": [
                "Contract values and company shares; annual delivery/revenue-recognition schedules; gross-margin or cost-to-complete; payment milestones/working capital; backlog burn vs new-order replacement; share count/net debt/claims in valuation currency for any DCF.",
            ],
        },
        "monitoring_indicators": [
            "Rheinmetall: 2027-2029 deliveries vs end-2029 deadline; order intake/backlog updates; Unterluss/Aschau utilisation and progress to 1.1m rounds/year by 2030; Bundeswehr budget/framework call-off cadence.",
            "Leonardo: order-backlog trajectory from EUR46.6b (2025), new orders vs EUR23.8b (2025), CNG-C programme milestones for units 6-8, any disclosed addendum value/share.",
            "EDIP CPA: second call outcome (closes 16 Feb 2027, EUR150m); conversion of EUR11.22b expected common procurement into signed state contracts and named suppliers.",
            "BAE/CV90: re-acquire an accessible primary source before any beneficiary claim; do not rely on blocked fetch or URL slug.",
            "Cross-cutting: national defence budgets actually appropriated vs announced; production capacity constraints (energetics, propellants) binding delivery.",
        ],
        "limitations": [
            "Issuer press releases establish the stated contractual facts but are promotional in framing; quantities are taken at face value as issuer disclosures, not independently audited here.",
            "Leonardo 2025 orders/backlog/revenue are boilerplate context in the release, not audited segment financials for the minehunter programme.",
            "EUR/USD conversion is deliberately not performed (no FX rate in evidence set for a valuation claim; all defence values stay in EUR).",
        ],
    }
    register["EV_RHEINMETALL_b611986d"]["key_facts"] = case["evidence"]["rheinmetall"]["facts"]
    register["EV_LEONARDO_608b667a"]["key_facts"] = case["evidence"]["leonardo"]["facts"]
    register["EV_EU_EDIP_ca1feb50"]["key_facts"] = case["evidence"]["eu_commission"]["facts"]
    for key, evkey in (("EV_RHEINMETALL_b611986d", "rheinmetall"), ("EV_LEONARDO_608b667a", "leonardo"), ("EV_EU_EDIP_ca1feb50", "eu_commission")):
        register[key]["quotes"] = case["evidence"][evkey]["quotes"]
    return case


# ---------------------------------------------------------------- assembly
def build() -> dict:
    register = build_evidence_register()
    case_a = build_case_a(register)
    case_b = build_case_b(register)
    case_c = build_case_c(register)
    case_d = build_case_d(register)

    bugs = [
        {
            "id": "BUG-1-materiality-tokens",
            "finding": "Production pipeline materiality.affected_business_or_dependency returns noisy word fragments instead of a structured affected business/dependency (ASML: "
            + str(case_b["production_pipeline_run"]["event"].get("materiality", {}).get("affected_business_or_dependency"))
            + "; ADBE: "
            + str(case_c["event_layer_pipeline_run"]["event"].get("materiality", {}).get("affected_business_or_dependency"))
            + "). Structured applicability/matched_products/classification fields are correct and were used instead. Fix belongs in event_understanding token extraction (production code; not edited here).",
        },
        {
            "id": "BUG-2-version-change-noise",
            "finding": "First-version events report recent_material_changes containing every creation field (effective_date, entities, products, summary, title, ...) in both Case B and Case C pipeline outputs, conflating initial ingestion with a material change. Downstream consumers could mistake creation for amendment.",
        },
        {
            "id": "BUG-3-asml-customer-factor-id",
            "finding": "company_context() for cached ASML analysis lists customers=[semiconductor_capex_cycle.capex_change.global.standard.percent...] — a dependency factor id classified as a customer. This can only degrade indirect-customer matching for ASML-like contexts.",
        },
        {
            "id": "BUG-4-xom-edge-quarterly-confusion-risk",
            "finding": "Cached XOM Brent dependency edge stores uncertainty.base=175.0 (700/4 quarterly conversion) alongside the disclosed annual 700 sensitivity. activate_company_dependencies correctly prefers the disclosed row and suppresses the overlapping edge in this case, but other consumers reading edge base as annual would understate by 4x. Unit/period labelling on that edge is fragile (factor_unit is null; unit inferred from cause_id).",
        },
        {
            "id": "BUG-5-duration-noise-on-results",
            "finding": "Duration stage emits generic upcoming_decisions ('formal adoption/implementation/appeal milestone') even for reported_financial_result events whose duration is correctly not_applicable. Harmless here (duration_available=False, median null) but noisy for report rendering.",
        },
        {
            "id": "EVIDENCE-CORRECTIONS-vs-task-brief",
            "finding": "Where the assignment brief and primary evidence differ, primary evidence was followed: (1) ADBE Q4 total revenue growth is +11% y/y in the exhibit (+12% is Q4 subscription and FY26 total); (2) frozen independent ADBE growth anchor is 11.3047% (2y CAGR), milestone '~11.26%' is approximate; (3) no dividend amount appears in the extracted Adobe exhibit text (buyback only: 34.2m FY26 shares) — no dividend figure is asserted. (4) BAE CV90 contents remain unverified (blocked fetch).",
        },
    ]

    doc = {
        "schema": "m7_5_4b_1_case_studies_v1",
        "milestone": "7.5.4B.1",
        "work_packages": ["WP11 Cases A-D", "WP16 demonstrations (four case studies; shared event with opposing impacts; engine valuation; justified refusals; beneficiary investigation)"],
        "generated_by": "docs/audit/m7_5_4b_1_build_case_studies.py",
        "as_of": AS_OF,
        "method": {
            "network_calls": 0,
            "ai_calls": 0,
            "ai_cost_eur": 0.0,
            "sources": "cached primary/ind bodies in .cache/invest/events/ + cached quick analyses (.cache/invest/dev/m736_groupA/) + frozen ADBE regression doc; production APIs run offline (online=False / INVEST_OFFLINE=1)",
            "production_code_edited": False,
            "tests_edited": False,
            "private_portfolio_data_used": False,
            "rounding": "Money in USDm unless stated; per-share USD. Engine outputs reproduced exactly from production functions; derived arithmetic labelled as such.",
        },
        "evidence_register": register,
        "cases": {"A": case_a, "B": case_b, "C": case_c, "D": case_d},
        "cross_case_demonstrations": {
            "one_shared_event_multiple_businesses": "Case A: EIA-documented disruption -> Brent scenarios -> XOM gain / DAL loss.",
            "opposing_company_impacts": "Case A engine tables (+ vs - per share for same delta).",
            "quantitative_transmission_verified_sensitivities": "Case A (XOM disclosed 700; DAL gallon edge + empirical translation).",
            "valuation_recomputed_through_engine": "Case A revalue_event_scenario_via_engine, terminal held frozen.",
            "justified_quantitative_refusals": "Case B (ASML scope refusal), Case D (valuation refusal), Case A DAL-without-translation guard.",
            "beneficiary_investigation": "Case D production assess_beneficiary_candidates (Rheinmetall/Leonardo supported on evidence; BAE rejected).",
            "investment_thesis_reassessment": "Case C: production assess_event_thesis_change reassesses a prior ~11.3% FY27 growth thesis as weakens_thesis from primary guidance (~5.1% reported / ~3.1% underlying), preserving the original thesis and the frozen model disagreement.",
            "thesis_reassessment_preserved_disagreement": "Case C: management vs independent growth preserved; event layer verified disclosure without itself revising forecast.",
            "international_non_us_workflow": "Case D (German issuer, Italian issuer/EU Commission primary sources, EUR).",
        },
        "production_bugs_found": bugs,
        "global_limitations": [
            "All evidence is point-in-time cached as retrieved (see sidecar retrieved_at/status per item); later amendments/revisions are out of scope and would require re-acquisition.",
            "Scenario deltas in Case A are analyst-chosen conditionals with no probabilities; EIA forecast path is reported separately and not used as a scenario probability.",
            "No live AI investigation was performed in this offline build (AI calls = 0); WP6 live-AI demonstrations, if required, must be evidenced separately with recorded usage — nothing here claims otherwise.",
            "Company baselines are frozen cached quick analyses (as_of 2026-12-20) and the frozen ADBE regression doc; they are not refreshed analyses.",
        ],
    }
    return doc


def _scenario_table_md(rows: list) -> str:
    lines = [
        "| Scenario | Brent Δ (USD/bbl) | Duration | Annual effect (USDm) | Δ intrinsic/share (USD) | Δ % | EV Δ (USDm) |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        act = r.get("activation") or {}
        change = r.get("intrinsic_value_change") or {}
        lines.append(
            f"| {r['scenario_name']} | {r['brent_delta_usd_per_bbl']:+.0f} | {r['duration_months'] if r['duration_months'] is not None else 'full horizon'} | "
            f"{_fmt(act.get('annual_effect_m'))} | {_fmt(change.get('value_per_share'))} | {_fmt((change.get('percentage_of_original_intrinsic_value') or 0) * 100 if change.get('percentage_of_original_intrinsic_value') is not None else None)}% | {_fmt(change.get('enterprise_value'))} |"
        )
    return "\n".join(lines)


def render_markdown(doc: dict) -> str:
    a, b, c, d = doc["cases"]["A"], doc["cases"]["B"], doc["cases"]["C"], doc["cases"]["D"]
    reg = doc["evidence_register"]
    xom_rows = a["companies"]["XOM"]["scenarios"]
    dal_rows = a["companies"]["DAL"]["scenarios"]
    xom_base = a["companies"]["XOM"]["baseline"]
    dal_base = a["companies"]["DAL"]["baseline"]
    ev_b = b["production_pipeline_run"]["event"]
    ev_c = c["event_layer_pipeline_run"]["event"]
    bene = d["production_beneficiary_assessment"]["candidates"]
    bene_md = "\n".join(
        f"- **{row['company_id']}** — production status `{row['status']}` (capture_supported={row['can_capture_opportunity']}); evidence: {row['evidence_ids'] or 'none'}"
        + (f"; rejection: {row['rejection_reasons']}" if row.get("rejection_reasons") else "")
        for row in bene
    )
    bugs_md = "\n".join(f"- **{x['id']}**: {x['finding']}" for x in doc["production_bugs_found"])
    evd_md = "\n".join(
        f"| `{k}` | {v.get('url') or v.get('path') or ''} | {v.get('retrieved_at') or (str(v.get('bytes')) + ' bytes') if v.get('bytes') else v.get('retrieved_at') or ''} | {v.get('status') if v.get('status') is not None else 'cached file'} |"
        for k, v in reg.items()
    )
    return f"""# Milestone 7.5.4B.1 — WP11 Case Studies A–D (evidence-grounded, offline)

Generated by `docs/audit/m7_5_4b_1_build_case_studies.py` from cached evidence only (network calls 0, AI calls 0, EUR 0). Production code and tests were not edited. All conditional price deltas are labelled analyst-chosen scenarios; EIA/FRED/company disclosures are evidence. Full structured outputs (activations, engine revaluations, pipeline events, quotes) are in `m7_5_4b_1_case_studies.json`.

## Case A — Oil-supply disruption: ExxonMobil vs Delta (shared Brent factor, opposing effects)

**What is established.** EIA Short-Term Energy Outlook (release **Dec 8, 2026**, forecast completed Dec 3, 2026; `EV_EIA_STEO_05b20f3b`, https://www.eia.gov/outlooks/steo/report/global_oil.php) documents a supply-side disruption: Middle East crude **production shut-ins averaged 3.2 mb/d in November 2026** (1.8 mb/d in October; 10.9 mb/d peak in May), attacks on oil infrastructure and **constrained Strait of Hormuz flows** (tanker limits, ship-to-ship transfers, bypasses) persisted into December. Brent averaged $96/bbl in November. EIA's *forecast* path (~$95/bbl Dec, <$90 in 2Q27, ~$77 avg 4Q27 as inventories rebuild +1.2 mb/d in 4Q26) is reported for context — it is **not** the scenario input and carries no probability here.

**What is only an observation.** FRED `DCOILBRENTEU` (`EV_FRED_BRENT_a31e904a` / `EV_FRED_BRENT_ad58848e`) is a daily price series. Latest cached print: **2026-12-22 Brent = 93.05 USD/bbl** (both pulls agree; recent-pull peak 2026-10-02 = {_fmt(a["event_vs_observation_vs_scenario"]["commodity_price_observation"]["peak_value_usd_per_bbl_in_recent_pull"])}). A price print establishes the level, not the cause; no causal claim linking the Dec 22 print to the disruption is made.

**Verified company channels.**
- **XOM**: cached 10-K disclosure — *“a $1 per barrel change in the Brent price would have an approximately $700 million annual after-tax effect on Upstream consolidated plus equity company earnings, excluding derivatives”* (2026; `DISCLOSED_SENS_xom_0`). Scope is upstream only, approximate.
- **DAL**: cached edge `effective_fuel_price_expense` = **1,067.25 USDm per USD/gallon per quarter** (4,269m gal/yr ÷ 4). Brent→jet-fuel translation is the production M5.1 empirical model `brent_to_jet_price` (evidence `RES_FRED_DCOILBRENTEU_c41271d7`, `RES_FRED_DJFUELUSGULF_c9b5d232`, `RES_SEC_DAL_10K_2026-02-11_0_c3081f3c`): **high-regime slope 0.040271 $/gal per $/bbl (=1.691 jet $/bbl)**, low-regime 0.025892 $/gal, threshold Brent 67.862. Baseline Brent 93.05 > threshold, so the high regime applies. Brent beta ≠ jet-fuel beta; without this translation the production function correctly refuses (missing bridge) — demonstrated in JSON.

**Conditional scenarios (analyst-chosen, delta on 93.05 baseline; terminal held at frozen base).** Baselines (frozen quick analyses, as_of 2026-12-20): XOM {_fmt(xom_base["base_value_per_share_usd"])} USD/share ({xom_base["currency"]}, {xom_base["unit"]}, WACC {_fmt(xom_base["wacc"], 4)}); DAL {_fmt(dal_base["base_value_per_share_usd"])} USD/share (WACC {_fmt(dal_base["wacc"], 4)}). Both baselines are conditional on unresolved claims (see JSON).

XOM (after-tax income line; no second tax; no D&A/capex/WC modelled — explicit bridge assumption):

{_scenario_table_md(xom_rows)}

DAL (pre-tax operating-expense line via high-regime jet translation; +$5 ⇒ +0.2014 $/gal ⇒ +859.59 USDm/yr cost):

{_scenario_table_md(dal_rows)}

**Reading.** The same +$5 Brent delta lifts XOM intrinsic value and lowers DAL's — one shared event, opposing consequences, recomputed through `revalue_event_scenario_via_engine` (frozen base reproduced; temporary shocks do not touch terminal value). -$10 normalization reverses both. Limitations: XOM scope excludes derivatives/non-upstream; DAL has no pass-through/hedging/refinery-offset/demand response; lag is immediate; overlap with anything already in the frozen baselines is unresolved — do not aggregate blindly.

**Independent reconstruction.** Recomputed every scenario annual effect from the constants only (XOM: ΔBrent × $700m; DAL: ΔBrent × high-regime β 0.0402713 $/gal per $/bbl × 4,269m gal/yr); max absolute difference versus production activation = {a["independent_financial_impact_reconstruction"]["max_absolute_difference_usd_m"]:.9f} USDm (all {len(a["independent_financial_impact_reconstruction"]["checks"])} scenarios match < $0.000001m).

## Case B — Semiconductor export restrictions: ASML vs FR 2026-25447 (justified refusal)

**Rule established.** BIS interim final rule, Federal Register 91 No. 239, FR Doc. **2026-25447**, **effective Dec 15, 2026** (`EV_FEDREG_2026_25447_d5d3a53c`, worldwide RS licensing, case-by-case; exceptions only GOV 740.11(b) and STA for Country Group A:5; comments due Feb 16, 2027 without suspending effectiveness). Exact scope: **large-scale helium refrigeration systems; Cryo-ECAD software; ultra-stable resonator cavities; BSPD software/technology** (ECCNs 3A004, 3D007, 3D008, 3E005, 6A004.a.5, 6A005.d.7/.e.4, 6C004.g, 6E001, inter alia). This is an enacted rule — not to be confused with any pending-bill news item in cached feeds.

**Production pipeline (offline, entities=[] — no ASML entity injected; rule products supplied verbatim):** event `{ev_b.get("event_id")}` classified `effective_restriction`, `verified_primary`, relevance `contextual`, materiality **`{ev_b.get("materiality_classification")}`**, applicability **`{ev_b.get("geopolitical_applicability", {}).get("status")}`**, matched_products `[]`, duration unavailable/open-ended, **0 quantitative relationships**. Material events 0, leads 0.

**ASML scope test.** Cached ASML products are lithography/services (EXE, NXE, Arf Immersion/Dry, Krf, Iline, metrology, new/used systems) — **no overlap** with the four controlled categories (the word “systems” is not a match). Geography overlap (US sales) does not create legal applicability. Classification is therefore contextual/relevant-but-immaterial — a monitoring lead, not a verified material event. Contrast: a seller of Cryo-ECAD/BSPD software or helium refrigeration systems *would* face direct worldwide licensing from Dec 15, 2026.

**TSMC/NVIDIA.** No cached evidence establishes direct coverage of either company or names them for these categories; indirect customer/programme exposure is unresolved. **Quantification refused**: no affected revenue share, licence outcome or product overlap exists to model — assuming semiconductor-sector materiality would fabricate the conclusion the milestone exists to prevent.

## Case C — Adobe: management ~5.1% vs independent ~11.3% FY2027 growth (disagreement preserved)

**Primary document.** Adobe Ex-99.1 (`EV_ADBE_EX99_53dc0cdf`, Dec 9, 2026; FY26 ended Nov 27, 2026): Q4 revenue **$6.87b (+11% y/y total**; subscription $6.65b +12%), FY26 revenue **$26.64b (+12%)**, exiting ARR **$28.10b (+9.5%)**, AI-first revenue **>$450m (>3× y/y)**, RPO $23.36b (cRPO 66%), FY26 OCF $10.45b, buybacks 34.2m shares FY26 (no dividend amount in exhibit text). **FY27 targets**: revenue **$27.90–28.10b**, ending ARR **~+3%**, creativity subscription **relatively flat**, productivity high-single, CXO low-double, OCF ~$11b, incl. **~$520m from the 53rd week**.

**Mechanism (computed).** Guidance midpoint $28.00b / FY26 $26.642b = **+{_fmt(c["forecast_disagreement_in_frozen_model"]["management_implied_growth_y1"] * 100)}% reported**; extra week = {_fmt(c["numerical_mechanism"]["extra_week_pct_of_fy26_revenue"] * 100)}% of FY26 revenue ⇒ **underlying 52-week growth ~{_fmt(c["numerical_mechanism"]["underlying_52week_growth_at_guidance_midpoint"] * 100)}%**. Frozen independent fallback is **{_fmt(c["forecast_disagreement_in_frozen_model"]["independent_history_anchored_growth_y1"] * 100)}%** (2y CAGR anchor; milestone “~11.26%” is approximate). ARR deceleration (9.5% → ~3% guided), flat creativity, and AI-first at only ~1.7% of revenue (disclosed floor) cannot arithmetically bridge the ~${_fmt(c["numerical_mechanism"]["gap_usd_m_midpoint_vs_independent_path"], 0)}m year-1 gap to an 11.3% path. Primary evidence thus supports management's expectation and stresses the extrapolation — without proving delivery.

**What the event layer did/didn't do.** Offline pipeline verified the exhibit (`{ev_c.get("event_id")}`, `reported_financial_result`, verified_primary, duration not-applicable) but applied **no scenarios and no forecast revision** (`event_scenarios=[]`). The frozen model's year-1 growth (5.0972%) came from structured-guidance operating-driver application in the base analysis (prior 10% → guidance), coexisting with the 11.3047% fixture fallback — disagreement preserved. Resolution requires Q1 FY27 ex-week actuals, ARR net adds, creativity churn/pricing, and AI-first ARR conversion (see JSON).

**Investment thesis reassessment.** Applying production `assess_event_thesis_change` to a stated prior thesis (~11.3% FY2027 revenue growth) yields **`{c["investment_thesis_reassessment"]["assessment"]["classification"]}`** (original thesis preserved unchanged; no trade/order triggered): primary guidance midpoint $28.00b implies ~5.10% reported growth incl. ~$520m 53rd week (~3.15% underlying) and ending-ARR growth ~3%, with an arithmetic ~${_fmt(c["investment_thesis_reassessment"]["assessment"]["quantitative_impact"]["year1_revenue_gap_at_guidance_midpoint_usd_m"], 0)}m year-one revenue gap to the prior 11.3% assumption. This is an evidence-based thesis reassessment, not an automatic overwrite of the frozen forecast/disagreement.

## Case D — European defence: signed orders vs programmes (Rheinmetall / Leonardo / EU / BAE)

- **Rheinmetall** (`EV_RHEINMETALL_b611986d`, issuer release **17 Dec 2026**): Bundeswehr **call-off >EUR1b** artillery ammunition (DM141/DM151, MTLS DM92) under **20 Jun 2024 framework**, **delivery by end-2029**, Unterlüss/Aschau at **full capacity**, capacity to **1.1m rounds/year by 2030**. → *Signed order; direct beneficiary.* Annual phasing/margin/cash undisclosed.
- **Leonardo** (`EV_LEONARDO_608b667a`, **23 Dec 2026**): Intermarine/Leonardo RTI **addendum with NAVARM for sixth CNG-C minehunter** under July 2024 programme (**first five + three options**). **Contract value undisclosed.** Boilerplate context: 2025 new orders EUR23.8b / backlog EUR46.6b / revenues EUR19.5b. → *Signed addendum; share/value unresolved.*
- **EU Commission** (`EV_EU_EDIP_ca1feb50`, **21 Dec 2026**): **EUR61.2m grants** to 5 EDIP-CPA projects (16 states + Norway + OCCAR; 81% ammo/missiles), *expected to leverage ≥EUR11.22b* common procurement, milestone-based grants. → *Funding programme, not company revenue; no beneficiary named.*
- **BAE**: cached body is 924 bytes of Incapsula block page — **contents not used**; unverified lead only.

Production beneficiary assessment (`assess_beneficiary_candidates`):

{bene_md}

**Valuation refused (justified).** Aggregate “over EUR1b” with no phasing/margin (Rheinmetall), undisclosed value/share (Leonardo), unnamed beneficiaries (EU), blocked source (BAE), and no frozen valuations for these issuers in the evidence set make any DCF uplift fabrication. Monitoring: deliveries to end-2029, capacity ramp, backlog/orders trajectory, EDIP second call (closes Feb 16, 2027), accessible BAE primary source. EUR values are not converted (no FX evidence in set).

## Evidence register

| Evidence ID | URL / path | Retrieved / size | HTTP status |
|---|---|---|---|
{evd_md}

## Production bugs / evidence corrections found (not edited)

{bugs_md}

## Global limitations

- Point-in-time cached evidence only; amendments after retrieval require re-acquisition. Scenario deltas carry no probabilities.
- No live AI investigation in this build (AI calls 0); WP6 live demonstrations must be evidenced separately.
- Frozen baselines are cached quick analyses (2026-12-20) / frozen ADBE doc — not refreshed research. No private portfolio data used.
"""


def main() -> None:
    doc = build()
    OUT_JSON.write_text(json.dumps(doc, indent=2, default=str) + "\n", encoding="utf-8")
    OUT_MD.write_text(render_markdown(doc), encoding="utf-8")
    # Validate JSON round-trip and headline numbers.
    loaded = json.loads(OUT_JSON.read_text(encoding="utf-8"))
    a = loaded["cases"]["A"]
    assert a["event_vs_observation_vs_scenario"]["commodity_price_observation"]["latest_value_usd_per_bbl"] == 93.05
    assert loaded["cases"]["B"]["production_pipeline_run"]["event"]["materiality_classification"] == "relevant_but_immaterial"
    print(f"wrote {OUT_JSON} ({OUT_JSON.stat().st_size} bytes)")
    print(f"wrote {OUT_MD} ({OUT_MD.stat().st_size} bytes)")
    for ticker in ("XOM", "DAL"):
        for row in a["companies"][ticker]["scenarios"]:
            ch = row.get("intrinsic_value_change") or {}
            print(f"{ticker} {row['scenario_name']}: annual={(row.get('activation') or {}).get('annual_effect_m')} delta_ps={ch.get('value_per_share')} status={row.get('valuation_status')}")
    print("network_calls=0 ai_calls=0 (offline build)")


if __name__ == "__main__":
    main()
