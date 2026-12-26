"""Milestone 7.5.4B.1 WP14 — real private portfolio event briefing (offline, local-only).

Reads the stored frozen portfolio and cached public event evidence, maps each
researched event to actual direct holdings and to the partial (top-holdings only)
fund look-through produced by ``compute_portfolio(include_lookthrough=True)``, and
writes:

- a thorough PRIVATE report under ``.cache/audit/`` (gitignored), and
- SANITIZED tracked summaries under ``docs/audit/`` containing only counts,
  percentages and methodological findings.

No network calls, no AI calls, and no private portfolio values are printed to the
console or written to tracked files. Portfolio association/aggregation is local
and deterministic, reusing production functions where possible:
``compute_portfolio``, ``resolve_event_portfolio_positions`` (via
``aggregate_portfolio_event_exposure``), ``render_event_portfolio_briefing``,
``summarize_company_event_intelligence`` (offline/quick) and
``activate_company_dependencies`` for the labelled oil-price scenario.
"""

from __future__ import annotations

# ruff: noqa: E501, ISC004, RUF001
import copy
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("INVEST_OFFLINE", "1")

from invest.analysis.event_financial_integration import (  # noqa: E402
    activate_company_dependencies,
    revalue_event_scenario_via_engine,
)
from invest.analysis.event_pipeline import summarize_company_event_intelligence  # noqa: E402
from invest.analysis.event_portfolio import (  # noqa: E402
    aggregate_portfolio_event_exposure,
    render_event_portfolio_briefing,
)
from invest.portfolio.accounting import compute_portfolio  # noqa: E402
from invest.portfolio.risk_market import inject_market_fx  # noqa: E402

FROZEN_PORTFOLIO = ROOT / ".cache/rebuild/portfolio/m7_4_frozen_portfolio.json"
ANALYSES_DIR = ROOT / ".cache/rebuild/portfolio/m7_5_1/analyses"
EVENT_CACHE_DIR = ROOT / ".cache/invest/events"
PRIVATE_DIR = ROOT / ".cache/audit"
PRIVATE_MD = PRIVATE_DIR / "m7_5_4b_1_private_portfolio_briefing.md"
PRIVATE_JSON = PRIVATE_DIR / "m7_5_4b_1_private_portfolio_briefing.json"
SANITIZED_MD = ROOT / "docs/audit/m7_5_4b_1_portfolio_sanitized.md"
SANITIZED_JSON = ROOT / "docs/audit/m7_5_4b_1_portfolio_sanitized.json"

# Public researched events (cached evidence). ``candidate`` tickers/names are
# public research subjects only; the script intersects them with the stored
# portfolio and never assumes a holding exists.
EVENTS: list[dict] = [
    {
        "event_id": "EIA_STEO_MIDDLE_EAST_OIL_SUPPLY_DISRUPTION",
        "generic_label": "documented Middle East oil supply disruption",
        "category": "commodity_supply_disruption",
        "kind_distinction": (
            "Genuine underlying supply event: EIA estimates Middle East production shut-ins averaging "
            "3.2m b/d in November (up from 1.8m b/d in October; below a 10.9m b/d May peak), with attacks on "
            "oil infrastructure and constrained Strait of Hormuz tanker flows. A Brent price level alone "
            "(November average $96/bbl, with early-December prices back above that average) is only a market "
            "observation and is NOT treated here as evidence of cause."
        ),
        "status": "ongoing/volatile at the EIA publication; duration unknown (EIA expects inventory builds but warns disruption risk and longer shipping routes limit the near-term price impact)",
        "verification_status": "verified_primary",
        "evidence_prefixes": ["05b20f3b"],
        "mechanism_shared": (
            "Crude price channel: a sustained crude-price increase benefits upstream crude producers and raises effective jet-fuel costs for airlines after crack-spread/hedging translation."
        ),
        "what_would_change": [
            "EIA/FRED evidence that shut-ins and Hormuz constraints have normalised (duration reversal),",
            "a verified Brent-to-jet-fuel empirical translation for the airline channel,",
            "verified disclosed crude/jet-fuel sensitivities in the issuer's own stored analysis document.",
        ],
        "not_established": [
            "that any particular Brent move was caused solely by this disruption (alternative explanations: inventory builds, China/Middle East consumption reductions noted by EIA),",
            "the size/Duration of any price impact — the +$5/bbl path used for activation is an explicitly labelled illustrative assumption, not an observed price change or forecast.",
        ],
        "candidates": [
            {
                "keys": {"XOM"},
                "names": ["EXXON"],
                "role": "upstream crude producer (direct crude-price channel)",
                "direction": "beneficial",
                "baseline_relevance": "material",
                "applicability": "direct operating exposure IF held (crude-price sensitivity channel)",
                "mechanism": "Higher crude price under the labelled +$5/bbl scenario lifts upstream earnings where a verified Brent sensitivity exists in the issuer's stored dependency document.",
            },
            {
                "keys": {"DAL"},
                "names": ["DELTA AIR"],
                "role": "airline (jet-fuel cost channel)",
                "direction": "adverse",
                "baseline_relevance": "material",
                "applicability": "direct operating exposure IF held, mediated by jet-fuel translation",
                "mechanism": "Higher effective aircraft fuel price raises operating expense; a Brent shock "
                "cannot be assumed to translate one-for-one into jet fuel without a verified empirical bridge.",
            },
        ],
    },
    {
        "event_id": "BIS_RULE_2026_25447_QUANTUM_SEMICONDUCTOR_CONTROLS",
        "generic_label": "US semiconductor/quantum export-control interim final rule",
        "category": "regulatory_restriction",
        "kind_distinction": (
            "Genuine enacted regulation (interim final rule), not a proposal and not commentary: worldwide "
            "licensing requirement for large-scale helium refrigeration systems, cryogenic ECAD software, "
            "ultra-stable resonator cavities and backside power delivery technologies. It is effective "
            "15 December 2026 with comments due 16 February 2027 and limited licence exceptions."
        ),
        "status": "effective 2026-12-15 (interim final rule; comment period open to 2027-02-16); open-ended unless amended — no generic duration assigned",
        "verification_status": "verified_primary",
        "evidence_prefixes": ["d5d3a53c"],
        "mechanism_shared": (
            "Export-licensing channel for the four named technology buckets only. Sector membership alone does not establish applicability; product-level scope matching is required."
        ),
        "what_would_change": [
            "ECCN/product-level mapping showing a held issuer sells controlled items to controlled destinations/end-users, or licence-exception eligibility for its specific items,",
            "issuer disclosure quantifying revenue in controlled categories/destinations,",
            "comments/amendments that narrow or expand scope after 2026-02-16.",
        ],
        "not_established": [
            "direct applicability to lithography equipment (no such product category in the rule summary),",
            "that China-related or advanced-computing revenue of any issuer is lost or licensed under this rule,",
            "any quantified revenue/earnings effect — quantification is refused on current evidence.",
        ],
        "candidates": [
            {
                "keys": {"ASML"},
                "names": ["ASML"],
                "role": "semiconductor lithography equipment",
                "direction": "neutral",
                "baseline_relevance": "none",
                "applicability": "no_supported_applicability on current evidence (justified refusal): the four controlled technology buckets named in the rule do not include lithography systems",
                "mechanism": "Contextual sector relevance only; no supported transmission mechanism to this issuer's products was established from the rule text.",
            },
            {
                "keys": {"NVDA"},
                "names": ["NVIDIA"],
                "role": "advanced computing / accelerator design",
                "direction": "neutral",
                "baseline_relevance": "contextual",
                "applicability": "unresolved_applicability (indirect/contextual): advanced-computing and "
                "backside-power-delivery scope could touch the supply chain, but no product-level match established",
                "mechanism": "Potential indirect supply-chain exposure via controlled technologies; sign and magnitude unresolved without product/destination mapping.",
            },
            {
                "keys": {"MU"},
                "names": ["MICRON"],
                "role": "memory semiconductors",
                "direction": "neutral",
                "baseline_relevance": "contextual",
                "applicability": "unresolved_applicability (contextual only on current evidence)",
                "mechanism": "No product-level match to the four named buckets established; contextual relevance only.",
            },
            {
                "keys": {"AVGO"},
                "names": ["BROADCOM"],
                "role": "semiconductor / infrastructure software",
                "direction": "neutral",
                "baseline_relevance": "contextual",
                "applicability": "unresolved_applicability (contextual only on current evidence)",
                "mechanism": "No product-level match to the four named buckets established; contextual relevance only.",
            },
            {
                "keys": {"TSM", "TSMC"},
                "names": ["TAIWAN SEMICONDUCTOR", "TSMC"],
                "role": "semiconductor foundry",
                "direction": "neutral",
                "baseline_relevance": "contextual",
                "applicability": "unresolved_applicability (indirect customer/process exposure possible, not established)",
                "mechanism": "Potential indirect exposure through customers/process technologies; unresolved without mapping.",
            },
        ],
    },
    {
        "event_id": "ADOBE_Q4_FY26_RESULTS_AND_FY27_GUIDANCE",
        "generic_label": "software issuer quarterly results and guidance issuance",
        "category": "reported_results_and_guidance",
        "kind_distinction": (
            "Reported actual financial result plus guidance issuance (Exhibit 99.1): Q4 FY26 revenue $6.87bn "
            "(+11% YoY), ARR exiting the quarter $28.10bn, FY27 revenue target $27.90–28.10bn and Q1 FY27 "
            "target $7.30–7.35bn (including an estimated ~$520m benefit from the additional fiscal week "
            "versus a typical 52-week year). Issuance of these targets is NOT labelled a guidance revision "
            "here, because no prior-guidance comparison is established in the exhibit."
        ),
        "status": "reported result and issued targets; no revision established; calendar/53rd-week effect must be separated from underlying growth",
        "verification_status": "verified_primary",
        "evidence_prefixes": ["53dc0cdf"],
        "mechanism_shared": (
            "Company-specific demand/ARR and guidance-credibility channel. The pre-existing analytic "
            "disagreement (independent ~11.26% versus management-implied ~5.10% revenue expectation noted in "
            "the milestone) is preserved unresolved; this exhibit alone does not resolve it."
        ),
        "what_would_change": [
            "a like-for-like comparison of the FY27 targets with prior guidance (revision evidence),",
            "segment/ARR detail showing whether growth is subscription-demand, pricing, AI monetisation or competitive-share driven, with counterevidence on churn/competition,",
            "the 53rd-week contribution stripped out of underlying growth rates.",
        ],
        "not_established": [
            "that guidance was revised up or down versus the prior vintage,",
            "that the independent-versus-management expectation gap is explained by this release,",
            "any quantified forecast/valuation change from this event alone.",
        ],
        "candidates": [
            {
                "keys": {"ADBE"},
                "names": ["ADOBE"],
                "role": "creative/productivity software issuer",
                "direction": "neutral",
                "baseline_relevance": "material",
                "applicability": "direct issuer-specific exposure IF held (own results/guidance)",
                "mechanism": "Own reported growth, ARR trajectory and issued targets bear directly on the "
                "existing thesis disagreement; direction versus that thesis is unresolved without a revision baseline.",
            },
        ],
    },
    {
        "event_id": "RHEINMETALL_ARTILLERY_AMMUNITION_CALLOFF",
        "generic_label": "European defence contract call-off (artillery ammunition)",
        "category": "signed_contract_calloff",
        "kind_distinction": (
            "Genuine signed contract call-off, not a political spending promise: under a framework agreement "
            "signed 20 June 2024 the German Armed Forces ordered additional DM141/DM151 projectiles and MTLS "
            "DM92 modular propellant charge systems, worth over €1 billion, with delivery scheduled by end-2029 "
            "and the Unterlüß/Aschau plants kept at full capacity."
        ),
        "status": "contract/call-off placed (issuer press release 2026-12-17); deliveries to end-2029; revenue recognition/cash timing not established by the announcement",
        "verification_status": "verified_primary",
        "evidence_prefixes": ["b611986d"],
        "mechanism_shared": (
            "Order-intake → backlog → production-capacity utilisation → recognised revenue/cash over the "
            "delivery schedule. The government-spending-to-company-revenue conversion is bypassed: the "
            "contract itself is the evidence."
        ),
        "what_would_change": [
            "issuer backlog/revenue disclosure showing the call-off's recognised portion and margins,",
            "capacity/delivery evidence (or slippage) at the named plants,",
            "follow-on call-offs under the same framework versus one-off orders.",
        ],
        "not_established": [
            "profitability/cash conversion of the order, or its size relative to issuer revenue (no issuer denominator assessed here),",
            "benefit to any other defence issuer — no spillover is assumed.",
        ],
        "candidates": [
            {
                "keys": {"RHM", "RHME", "RDEF"},
                "names": ["RHEINMETALL"],
                "role": "defence contractor (ammunition beneficiary)",
                "direction": "beneficial",
                "baseline_relevance": "material",
                "applicability": "direct beneficiary exposure IF held directly; indirect only via partial fund look-through top-holdings if held that way",
                "mechanism": "Signed call-off over €1bn with delivery by end-2029 supports order intake/backlog and plant utilisation for the named issuer.",
            },
        ],
    },
    {
        "event_id": "LEONARDO_MINEHUNTER_ADDENDUM",
        "generic_label": "European defence procurement addendum (naval minehunters)",
        "category": "signed_procurement_addendum",
        "kind_distinction": (
            "Signed procurement addendum (issuer release 2026-12-23): Intermarine (IMMSI Group) and Leonardo "
            "signed an addendum with NAVARM for procurement of the sixth next-generation coastal minehunter "
            "for the Italian Navy. This is a procurement action, distinct from a spending target or promise."
        ),
        "status": "addendum signed 2026-12-23; contract value, workshare and schedule not extracted/established",
        "verification_status": "verified_primary",
        "evidence_prefixes": ["608b667a"],
        "mechanism_shared": ("Procurement-addendum → programme backlog channel for the named contractors; value and workshare must be established before any magnitude is claimed."),
        "what_would_change": [
            "disclosed addendum value/workshare for Leonardo versus Intermarine,",
            "delivery schedule and revenue-recognition profile,",
            "evidence on whether this is incremental to previously recognised programme expectations.",
        ],
        "not_established": [
            "the economic magnitude for Leonardo (no value extracted from the release),",
            "benefit to any other defence issuer.",
        ],
        "candidates": [
            {
                "keys": {"LDO"},
                "names": ["LEONARDO"],
                "role": "defence/aerospace contractor (programme participant)",
                "direction": "beneficial",
                "baseline_relevance": "material",
                "applicability": "direct beneficiary exposure IF held directly (magnitude unknown); indirect only via partial fund look-through if held that way",
                "mechanism": "Named participant in signed addendum for the sixth minehunter; direction beneficial, magnitude unquantified.",
            },
        ],
    },
    {
        "event_id": "EU_EDIP_COMMON_PROCUREMENT_ALLOCATION",
        "generic_label": "European common-procurement programme allocation announcement",
        "category": "programme_allocation_announcement",
        "kind_distinction": (
            "Programme allocation announcement, not a company contract: the European Commission allocates "
            "€61.2 million to the first five projects under the Common Procurement Action pillar of the "
            "European Defence Industry Programme (21 December 2026). No project beneficiary company is "
            "established from the cached announcement text used here."
        ),
        "status": "allocation announced 2026-12-21; beneficiary-level contracts not established",
        "verification_status": "verified_primary",
        "evidence_prefixes": ["ca1feb50"],
        "mechanism_shared": (
            "Potential future procurement-demand channel only. A programme allocation is not converted into any specific issuer's revenue without named beneficiaries, contracts and workshares."
        ),
        "what_would_change": [
            "publication of the five projects with named beneficiary companies and amounts,",
            "signed consortium contracts flowing from the allocation.",
        ],
        "not_established": [
            "any specific portfolio issuer benefit, magnitude, or timing.",
        ],
        "candidates": [],
    },
]

OIL_SCENARIO = {
    "commodity": "brent_crude",
    "factor_unit": "USD_per_bbl",
    "factor_delta": 5.0,
    "delta_usd_per_bbl": 5.0,
    "horizon_years": 5,
    "scenario_name": "illustrative_brent_plus_5_for_12_months_labelled_assumption",
    "duration_months": 12,
    "label": "ILLUSTRATIVE ASSUMPTION ONLY (+$5/bbl Brent for 12 months); not an observed price change, "
    "not an EIA forecast, and not a probability-weighted expectation. EIA duration evidence is unknown.",
}


def _norm_ticker(value: object) -> str:
    text = str(value or "").strip().upper()
    if "." in text:
        text = text.split(".", 1)[0]
    return re.sub(r"[^A-Z0-9]", "", text)


def _pct(part: float, whole: float) -> float:
    return round(100.0 * part / whole, 2) if whole else 0.0


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _evidence_refs(prefixes: list[str]) -> list[dict]:
    refs = []
    for prefix in prefixes:
        metas = sorted(EVENT_CACHE_DIR.glob(f"{prefix}*.json"))
        bodies = sorted(EVENT_CACHE_DIR.glob(f"{prefix}*.body"))
        if not metas:
            refs.append({"prefix": prefix, "found": False})
            continue
        meta = json.loads(metas[0].read_text(encoding="utf-8"))
        refs.append(
            {
                "prefix": prefix,
                "found": True,
                "url": meta.get("url"),
                "provider": meta.get("provider"),
                "retrieved_at": meta.get("retrieved_at"),
                "sha256": meta.get("sha256"),
                "body_present": bool(bodies),
                "body_sha256": _sha256_file(bodies[0]) if bodies else None,
            }
        )
    return refs


def _load_analysis_docs() -> dict[str, dict]:
    docs: dict[str, dict] = {}
    if ANALYSES_DIR.is_dir():
        for path in sorted(ANALYSES_DIR.glob("*.json")):
            doc = json.loads(path.read_text(encoding="utf-8"))
            ticker = _norm_ticker(doc.get("ticker") or (doc.get("identity") or {}).get("ticker"))
            if ticker:
                docs[ticker] = doc
            company_id = _norm_ticker((doc.get("identity") or {}).get("company_id"))
            if company_id:
                docs.setdefault(company_id, doc)
    return docs


def _library_lookup(ticker: str) -> dict | None:
    """Best-effort lookup in the stored analysis library (local cache only)."""
    try:
        from invest.redflags.portfolio_service import _AnalysisLibrary

        library = _AnalysisLibrary(ROOT / ".cache/reports/research", cache_root=ROOT / ".cache/invest/analyze")
        for row in (
            {"analysis_ticker": ticker, "ticker": ticker, "issuer_id": ticker},
            {"ticker": ticker},
            {"symbol": ticker},
        ):
            found = library.lookup(row)
            doc = found.get("analysis") if isinstance(found, dict) else None
            if isinstance(doc, dict) and doc:
                return doc
    except Exception:  # pylint: disable=broad-except
        return None
    return None


def main() -> int:
    started = time.perf_counter()
    # Privacy guard: private outputs must stay inside gitignored .cache/audit.
    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    if ".cache/" not in gitignore:
        raise SystemExit("Refusing to run: .cache/ is not listed in .gitignore")
    for target in (PRIVATE_MD, PRIVATE_JSON):
        if ROOT / ".cache" not in target.parents:
            raise SystemExit("Refusing to run: private output is outside .cache/audit")

    portfolio_raw = json.loads(FROZEN_PORTFOLIO.read_text(encoding="utf-8"))
    analysis_docs = _load_analysis_docs()
    analysis_results: dict[str, dict] = {}
    for key, doc in analysis_docs.items():
        analysis_results[key] = doc
        analysis_results[key.upper()] = doc

    # The frozen portfolio file carries no FX rates, and production accounting
    # excludes non-base-currency lots from base-currency totals without one
    # (in this stored file every USD lot). Production injects cached market FX
    # before computing (``inject_market_fx``); offline, the only verified
    # USD/EUR observation located in stored analyses is the FRED DEXUSEU
    # translation carried by a stored company analysis. Derive EUR-per-USD
    # from it dynamically rather than hard-coding a rate.
    fx_injection: dict = {"injected": False, "reason": "no_verified_usd_fx_observation_in_stored_analyses"}
    portfolio_for_compute = copy.deepcopy(portfolio_raw)
    fx_candidates = []
    for doc in {id(d): d for d in analysis_docs.values()}.values():
        fx_doc = doc.get("fx_translation") or {}
        rate = fx_doc.get("rate")
        if str(fx_doc.get("series_id") or "").upper() == "DEXUSEU" and isinstance(rate, (int, float)) and rate > 0:
            fx_candidates.append((str(fx_doc.get("observation_date") or ""), float(rate)))
    if fx_candidates:
        fx_candidates.sort()
        obs_date, usd_per_eur = fx_candidates[-1]
        eur_per_usd = 1.0 / usd_per_eur
        portfolio_for_compute = inject_market_fx(
            portfolio_for_compute,
            {"fx": {"USD": [{"date": obs_date, "rate": eur_per_usd, "source": "FRED DEXUSEU inverted; stored analysis fx_translation"}]}},
        )
        fx_injection = {
            "injected": True,
            "currency": "USD",
            "eur_per_usd_rate": eur_per_usd,
            "usd_per_eur_observed": usd_per_eur,
            "observation_date": obs_date,
            "source": "FRED DEXUSEU via stored analysis fx_translation (production inject_market_fx)",
        }

    computed = compute_portfolio(portfolio_for_compute, include_lookthrough=True, analysis_results=analysis_results)
    positions = computed.get("positions") or []
    totals = computed.get("totals") or {}
    total_nav = float(totals.get("total_net_assets") or 0.0) or None
    lookthrough = computed.get("lookthrough_exposure") or {}
    fund_lookthrough = lookthrough.get("fund_lookthrough") or {}
    lt_coverage = fund_lookthrough.get("coverage") or {}
    issuer_exposure = fund_lookthrough.get("issuer_exposure") or []

    # Resolver look-through rows: stored computed coverage is fact-sheet TOP
    # HOLDINGS only for a minority of funds, i.e. partial and NOT a verified
    # complete holdings file. Mark verified=False honestly; the aggregator will
    # downgrade any fund_lookthrough_verified claim to unmapped.
    lt_rows_for_resolver = []
    for row in issuer_exposure:
        if not isinstance(row, dict):
            continue
        funds = row.get("funds") or []
        fund_labels = []
        for fund in funds if isinstance(funds, list) else []:
            if isinstance(fund, dict):
                fund_labels.append(str(fund.get("ticker") or fund.get("fund_ticker") or ""))
            else:
                fund_labels.append(str(fund))
        lt_rows_for_resolver.append(
            {
                "underlying_issuer": _norm_ticker(row.get("ticker")),
                "underlying_ticker": _norm_ticker(row.get("ticker")),
                "name": row.get("name") or row.get("ticker"),
                "exposure_value_base": row.get("value_base"),
                "verified": False,
                "mapping_status": "partial_top_holdings_only_unverified_complete_lookthrough",
                "via_fund": ",".join(label for label in fund_labels if label),
            }
        )

    adapted = {
        "positions": positions,
        "totals": totals,
        "lookthrough_holdings": lt_rows_for_resolver,
        "as_of": computed.get("as_of"),
    }

    # Direct index by normalised ticker and by name substring.
    direct_by_key: dict[str, dict] = {}
    for pos in positions:
        key = _norm_ticker(pos.get("symbol") or pos.get("ticker") or pos.get("issuer_id"))
        if key:
            direct_by_key.setdefault(key, pos)
    indirect_by_key: dict[str, dict] = {}
    for row in issuer_exposure:
        if isinstance(row, dict):
            key = _norm_ticker(row.get("ticker"))
            if key:
                indirect_by_key[key] = row

    def _find_direct(candidate: dict) -> dict | None:
        for key in candidate["keys"]:
            if key in direct_by_key:
                return direct_by_key[key]
        for pos in positions:
            name = str(pos.get("name") or pos.get("issuer_name") or "").upper()
            if any(token in name for token in candidate["names"]):
                return pos
        return None

    def _find_indirect(candidate: dict) -> dict | None:
        for key in candidate["keys"]:
            if key in indirect_by_key:
                return indirect_by_key[key]
        for row in issuer_exposure:
            if not isinstance(row, dict):
                continue
            name = str(row.get("name") or "").upper()
            if any(token in name for token in candidate["names"]):
                return row
        return None

    # Resolve direct NAV weights via the production resolver logic (weights only;
    # amounts stay in the private report).
    from invest.analysis.event_portfolio import resolve_event_portfolio_positions

    resolved = resolve_event_portfolio_positions(adapted)
    resolved_by_key: dict[str, dict] = {}
    for row in resolved.get("positions") or []:
        for key in {_norm_ticker(row.get("ticker")), _norm_ticker(row.get("issuer_id"))}:
            if key:
                resolved_by_key.setdefault(key, row)

    assessments: list[dict] = []
    event_rows: list[dict] = []
    matched_direct_keys: set[str] = set()
    activation_results: dict[str, dict] = {}
    revalue_results: dict[str, dict] = {}

    for event in EVENTS:
        event_assessments = []
        candidate_rows = []
        for candidate in event["candidates"]:
            direct_pos = _find_direct(candidate)
            indirect_row = _find_indirect(candidate)
            direct_key = _norm_ticker((direct_pos or {}).get("symbol")) if direct_pos else None
            indirect_key = _norm_ticker((indirect_row or {}).get("ticker")) if indirect_row else None
            # The production resolver keys issuers by the raw (upper-cased) listing
            # symbol, which may carry an exchange suffix; assessments must use that
            # raw key or coverage/NAV aggregation silently misses the issuer.
            resolved_row = (resolved_by_key.get(direct_key) if direct_key else None) or (resolved_by_key.get(indirect_key) if indirect_key else None)
            nav_weight_pct = float((resolved_row or {}).get("nav_weight_pct") or 0.0) if resolved_row else 0.0
            indirect_value = float(indirect_row.get("value_base") or 0.0) if indirect_row else 0.0
            indirect_nav_pct = _pct(indirect_value, total_nav or 0.0)
            association = []
            if direct_pos:
                association.append("direct")
                matched_direct_keys.add(direct_key or "")
            if indirect_row:
                association.append("indirect_partial_top_holdings_lookthrough")
            if not association:
                association.append("not_held_directly_or_in_partial_lookthrough")
            row_info = {
                "candidate_keys": sorted(candidate["keys"]),
                "role": candidate["role"],
                "applicability": candidate["applicability"],
                "direction": candidate["direction"],
                "association": association,
                "direct_ticker": (direct_pos or {}).get("symbol"),
                "direct_name": (direct_pos or {}).get("name") or (direct_pos or {}).get("issuer_name"),
                "direct_nav_weight_pct": nav_weight_pct,
                "indirect_ticker": (indirect_row or {}).get("ticker"),
                "indirect_name": (indirect_row or {}).get("name"),
                "indirect_exposure_pct_of_nav": indirect_nav_pct,
                "indirect_via_funds_count": len((indirect_row or {}).get("funds") or []) if indirect_row else 0,
            }
            candidate_rows.append(row_info)
            if not direct_pos and not indirect_row:
                continue

            is_oil = event["event_id"].startswith("EIA_STEO")
            if direct_pos and indirect_row:
                exposure_kind = "direct"
            elif direct_pos:
                exposure_kind = "scenario_only" if is_oil else "direct"
            else:
                # Downgraded by the aggregator to unmapped (verified=False).
                exposure_kind = "fund_lookthrough_verified"
            assessment = {
                "issuer_id": (resolved_row or {}).get("issuer_id") or direct_key or indirect_key,
                "ticker": direct_key or _norm_ticker((indirect_row or {}).get("ticker")),
                "event_id": event["event_id"],
                "event_category": event["category"],
                "exposure_kind": exposure_kind,
                "verified": True,
                "lookthrough_verified": bool(direct_pos),
                "verification_status": event["verification_status"],
                "direction": candidate["direction"],
                "relevance": {"level": candidate["baseline_relevance"]},
                "mechanism": candidate["mechanism"] + " | Shared channel: " + event["mechanism_shared"],
                "factor": "brent_crude" if is_oil else event["category"],
                "assumption_based": bool(is_oil),
                "quantified_effect": None,
                "intrinsic_value_change": None,
                "immediate_market_price_estimate": None,
                "unresolved_inputs": (
                    [
                        "explicitly labelled illustrative Brent scenario (+$5/bbl, 12 months); verified company sensitivity bridge required for any magnitude",
                        "event duration unknown; persistence/reversal conditions unresolved",
                    ]
                    if is_oil
                    else [candidate["applicability"]]
                ),
                "next_investigation": "Product/exposure-level mapping and verified sensitivity bridge; " + event["what_would_change"][0],
                "_private_candidate": row_info,
            }
            assessments.append(assessment)
            event_assessments.append(assessment)

            # Labelled oil scenario activation for directly held oil candidates.
            if is_oil and direct_pos and direct_key:
                doc = analysis_docs.get(direct_key)
                doc_source = "m7_5_1_analysis" if doc else None
                if doc is None:
                    doc = _library_lookup(direct_key)
                    doc_source = "analysis_library" if doc else "none_found"
                event_dict = {
                    "canonical_event_id": event["event_id"],
                    "title": "Brent crude oil supply disruption (Middle East shut-ins)",
                    "event_category": event["category"],
                }
                activation = activate_company_dependencies(event_dict, doc or {}, shock=dict(OIL_SCENARIO))
                activation_results[f"{direct_key}|{event['event_id']}"] = {
                    "document_source": doc_source,
                    "scenario_label": OIL_SCENARIO["label"],
                    "activations_count": len(activation.get("activations") or []),
                    "annual_effects_m": [act.get("annual_effect_m") for act in activation.get("activations") or []],
                    "missing_bridges": activation.get("missing_bridges") or [],
                    "refused": activation.get("refused") or [],
                    "adjustments_by_line_present": bool(activation.get("adjustments_by_line")),
                    "full_activation": activation,
                }
                if doc and activation.get("adjustments_by_line"):
                    revalue = revalue_event_scenario_via_engine(
                        doc,
                        event_id=event["event_id"],
                        scenario_name=OIL_SCENARIO["scenario_name"],
                        adjustments_by_line=activation["adjustments_by_line"],
                    )
                    revalue_results[f"{direct_key}|{event['event_id']}"] = {
                        "status": revalue.get("status"),
                        "reasons": revalue.get("reasons"),
                        "intrinsic_pct_change": (revalue.get("intrinsic_value_change") or {}).get("percentage_of_original_intrinsic_value")
                        if isinstance(revalue.get("intrinsic_value_change"), dict)
                        else None,
                        "full_revalue": revalue,
                    }

        event_rows.append(
            {
                "event": event,
                "evidence_refs": _evidence_refs(event["evidence_prefixes"]),
                "candidates": candidate_rows,
                "assessment_count": len(event_assessments),
            }
        )

    aggregate = aggregate_portfolio_event_exposure(
        adapted,
        [{k: v for k, v in row.items() if not k.startswith("_")} for row in assessments],
        events=[{"canonical_event_id": e["event_id"], "event_category": e["category"]} for e in EVENTS],
        include_private_amounts=True,
    )
    rendered = render_event_portfolio_briefing(aggregate)

    # Offline production company-event summaries for directly matched issuers
    # with a stored analysis document (cross-check counts only).
    company_summaries: dict[str, dict] = {}
    for key in sorted(matched_direct_keys):
        doc = analysis_docs.get(key)
        if doc is None:
            continue
        try:
            summary = summarize_company_event_intelligence(copy.deepcopy(doc), depth="quick", online=False, event_cache_dir=str(EVENT_CACHE_DIR))
            company_summaries[key] = {
                "available": summary.get("available"),
                "canonical_event_count": summary.get("canonical_event_count"),
                "material_event_count": summary.get("material_event_count"),
                "potential_lead_count": summary.get("potential_lead_count"),
                "ai_calls": summary.get("ai_calls"),
                "limitations": summary.get("limitations"),
            }
        except Exception as exc:  # pylint: disable=broad-except
            company_summaries[key] = {"error_type": type(exc).__name__}

    coverage = aggregate.get("coverage") or {}
    restricted = computed.get("restricted_assets") or {}
    private_payload = {
        "schema": "m7_5_4b_1_private_portfolio_briefing_v1",
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "runtime_seconds": round(time.perf_counter() - started, 2),
        "privacy": {
            "local_only": True,
            "ai_calls": 0,
            "http_calls": 0,
            "private_data_transmitted": False,
            "gitignored": True,
        },
        "inputs": {
            "frozen_portfolio_path": str(FROZEN_PORTFOLIO),
            "frozen_portfolio_sha256": _sha256_file(FROZEN_PORTFOLIO),
            "computed_as_of": computed.get("as_of"),
            "analysis_documents_loaded": len({id(doc) for doc in analysis_docs.values()}),
            "fx_injection": fx_injection,
            "lots_without_base_value_count": sum(1 for p in positions if p.get("market_value_base") is None),
            "positions_lots": len(positions),
            "resolved_issuer_count": resolved.get("issuer_count"),
            "total_nav_base_currency": total_nav,  # PRIVATE: .cache only
            "base_currency": computed.get("base_currency"),
        },
        "lookthrough": {
            "fund_count": lt_coverage.get("fund_count"),
            "funds_with_holdings_count": lt_coverage.get("funds_with_holdings"),
            "funds_without_holdings_count": len(lt_coverage.get("funds_without_holdings") or []),
            "looked_through_weight_pct_of_fund_nav": lt_coverage.get("looked_through_weight_pct_of_fund_nav"),
            "underlying_issuer_exposure_count": len(issuer_exposure),
            "classification": "partial_top_holdings_only_from_fund_factsheets; NOT a verified complete look-through",
            "frozen_portfolio_lookthrough_holdings_count": len(portfolio_raw.get("lookthrough_holdings") or []),
            "curated_fund_holdings_file_entries": 0,
        },
        "restricted": {
            "declarations_count": len(restricted.get("declarations") or []),
            "restricted_positions_count": len(restricted.get("restricted_positions") or []),
            "restricted_share_of_accounting_nav_pct": (
                round(float(restricted.get("restricted_share_of_accounting_nav") or 0.0) * 100.0, 2)
                if isinstance(restricted.get("restricted_share_of_accounting_nav"), (int, float))
                else restricted.get("restricted_share_of_accounting_nav")
            ),
            "nontradable_positions_count": sum(1 for p in positions if p.get("nontradable") or p.get("restricted") or p.get("locked")),
        },
        "events": event_rows,
        "assessments_private": assessments,
        "oil_scenario_activations": activation_results,
        "oil_scenario_revaluations": revalue_results,
        "company_event_summaries_offline_counts": company_summaries,
        "aggregate": aggregate,
        "production_rendered_briefing": rendered,
    }

    # ---- Private markdown (thorough; derived from private_payload data) ----
    lines: list[str] = []
    lines.append("# Private portfolio event briefing — Milestone 7.5.4B.1 WP14 (LOCAL ONLY, GITIGNORED)")
    lines.append("")
    lines.append(
        "- Sources: stored frozen portfolio computed offline (production `compute_portfolio`, "
        "`include_lookthrough=True`), cached public event evidence, stored company analyses. "
        "AI calls: 0. HTTP calls: 0. No private portfolio data was transmitted anywhere."
    )
    lines.append(f"- Positions (lots): {len(positions)}; resolved economic issuers: {resolved.get('issuer_count')}; analysis documents loaded: {len({id(doc) for doc in analysis_docs.values()})}.")
    lines.append(
        "- Fund look-through classification: the computed look-through is PARTIAL — fact-sheet top holdings "
        "for a minority of funds, with the remaining funds having no holdings file and the curated "
        "fund-holdings cache empty. Indirect matches below are therefore labelled "
        "`indirect_partial_top_holdings_lookthrough`, never verified complete look-through."
    )
    lines.append("")
    lines.append("## Answers to the nine WP14 questions")
    cov_count = coverage.get("by_issuer_count") or {}
    cov_pct = coverage.get("by_nav_weight_pct") or {}
    lines.append(
        f"1. **Most important verified developments affecting holdings:** {aggregate.get('exposure_summary', {}).get('nav_pct_potentially_exposed')}% "
        f"of NAV is associated with potentially exposed (material/contextual) assessed issuers. See per-event sections; "
        "the oil disruption (direct crude/fuel channels), the effective semiconductor/quantum export-control rule "
        "(applicability mostly unresolved/refused — see below), the software issuer's own results/guidance, and signed "
        "European defence contract evidence are the assessed developments. A Brent price observation alone was never used as cause."
    )
    lines.append("2. **Which businesses are potentially affected:** see per-event candidate tables (direct vs indirect vs not held).")
    lines.append(
        "3. **Common economic dependencies:** Brent crude price (energy producer vs airline fuel cost — opposing signs), "
        "export-control licensing scope (semiconductor/quantum technologies), subscription/ARR demand, and defence order intake."
    )
    opposing = aggregate.get("opposing_exposures") or []
    if opposing:
        opp_text = "; ".join(f"{row['event_id']}: adverse {', '.join(row.get('adverse_issuers') or [])}, beneficial {', '.join(row.get('beneficial_issuers') or [])}" for row in opposing)
    else:
        opp_text = "no same-event opposing direct exposures were established among held issuers (see per-event tables)"
    lines.append(f"4. **Opposing effects:** {opp_text}.")
    lines.append(
        "5. **Threats to an existing thesis:** airline fuel-cost channel IF an airline is held (oil event); unresolved "
        "export-control applicability for semiconductor issuers other than the equipment issuer with no direct match. "
        "No thesis threat is asserted for an issuer without a supported mechanism."
    )
    lines.append(
        "6. **Opportunities:** upstream crude channel IF a crude producer is held (labelled scenario only); signed defence "
        "contract/call-off beneficiaries named in the per-event tables (magnitude for the naval addendum unknown)."
    )
    lines.append(
        "7. **Assumptions deserving immediate investigation:** (a) Brent→jet-fuel translation for any held airline; "
        "(b) product-level ECCN mapping for held semiconductor issuers; (c) guidance-revision baseline for the software issuer; "
        "(d) defence addendum value/workshare; (e) duration/persistence of the oil disruption."
    )
    lines.append(
        "8. **Upcoming decisions/publications to monitor:** BIS comments due 2027-02-16 and any amendment; next EIA STEO "
        "for Middle East shut-ins/flows and FRED Brent observations; issuer backlog/recognition disclosures for signed "
        "defence orders (deliveries to end-2029 for the ammunition call-off); EU CPA project beneficiary publication."
    )
    lines.append(
        f"9. **Unassessed exposures:** {cov_count.get('unprocessed', 0)} of {coverage.get('denominators', {}).get('all_position_issuer_count', 0)} "
        f"resolved issuers remain unprocessed by these six researched events ({cov_pct.get('unprocessed')}% of NAV), plus "
        f"{cov_count.get('unavailable', 0)} unavailable. Absence of acquired news is not evidence of absence of risk. "
        "Unprocessed issuer list is in the private JSON (`aggregate.coverage.unprocessed_issuers`)."
    )
    lines.append("")
    lines.append("## Coverage (explicit denominators)")
    lines.append(
        f"- Processed: {cov_count.get('processed')} issuers ({cov_pct.get('processed')}% NAV); "
        f"unprocessed: {cov_count.get('unprocessed')} ({cov_pct.get('unprocessed')}%); "
        f"unavailable: {cov_count.get('unavailable')} ({cov_pct.get('unavailable')}%); "
        f"genuinely unaffected (processed, no material/contextual relevance): {cov_count.get('genuinely_unaffected')} ({cov_pct.get('genuinely_unaffected')}%)."
    )
    lines.append(
        f"- FX handling: {fx_injection}; lots without base-currency value after injection: "
        f"{sum(1 for p in positions if p.get('market_value_base') is None)} of {len(positions)}. "
        "Without injected USD FX, production accounting excludes USD lots from base-currency totals, which would badly distort NAV weights."
    )
    lines.append(
        "- Exposure (% of NAV associated with exposed companies) is NOT an estimated loss: exposed NAV is the weight of "
        "companies with a supported/contextual channel, not the amount at risk. Intrinsic-value changes (where revalued) "
        "are not immediate market-price moves."
    )
    lines.append("")
    lines.append("## Per-material-event assessment")
    for event_row in event_rows:
        event = event_row["event"]
        lines.append("")
        lines.append(f"### {event['event_id']}")
        lines.append(f"- What happened / event-vs-observation distinction: {event['kind_distinction']}")
        lines.append(f"- Status and effective date: {event['status']}")
        for ref in event_row["evidence_refs"]:
            if ref.get("found"):
                lines.append(f"- Source: {ref.get('provider')} — {ref.get('url')} (retrieved {ref.get('retrieved_at')}, evidence prefix {ref['prefix']}, body present: {ref.get('body_present')})")
            else:
                lines.append(f"- Source: evidence prefix {ref['prefix']} NOT FOUND in cache (recorded honestly)")
        lines.append(f"- Shared economic mechanism: {event['mechanism_shared']}")
        for cand in event_row["candidates"]:
            assoc = ", ".join(cand["association"])
            lines.append(
                f"- Candidate {', '.join(cand['candidate_keys'])} ({cand['role']}): association = {assoc}; "
                f"applicability = {cand['applicability']}; direction = {cand['direction']}; "
                f"direct NAV weight = {cand['direct_nav_weight_pct']}%; indirect exposure = {cand['indirect_exposure_pct_of_nav']}% of NAV "
                f"(partial look-through, via {cand['indirect_via_funds_count']} fund(s) where applicable)."
            )
        lines.append(f"- What would change this assessment: {'; '.join(event['what_would_change'])}")
        lines.append(f"- What is NOT established: {'; '.join(event['not_established'])}")
        lines.append("- Confidence/uncertainty: see applicability labels above; unresolved items are carried in the private JSON assessments.")
    lines.append("")
    lines.append("## Labelled oil-price scenario (+$5/bbl Brent, 12 months — ASSUMPTION ONLY)")
    lines.append(f"- {OIL_SCENARIO['label']}")
    if activation_results:
        for key, result in activation_results.items():
            lines.append(
                f"- {key}: document source = {result['document_source']}; activations = {result['activations_count']}; "
                f"annual company effects (USD m, where activated) = {result['annual_effects_m']}; "
                f"missing bridges = {len(result['missing_bridges'])}; refused = {len(result['refused'])}; "
                f"revaluation = {(revalue_results.get(key) or {}).get('status', 'not_attempted_or_no_adjustments')}"
            )
    else:
        lines.append("- No directly held oil-candidate issuer was matched, so no activation was applicable. No magnitude is claimed.")
    lines.append(
        "- A verified company sensitivity (where activated) sizes the ILLUSTRATIVE shock only; it does not establish "
        "the size or cause of any actual price move, and company-level annual effects are not summed into a portfolio loss."
    )
    lines.append("")
    lines.append("## Direct / indirect / restricted / unprocessed separation")
    lines.append(f"- Direct matched issuers (assessed above): {len(matched_direct_keys)} distinct normalised tickers in this run (identities in private JSON).")
    lines.append(
        f"- Indirect: partial top-holdings look-through only ({lt_coverage.get('funds_with_holdings')} of {lt_coverage.get('fund_count')} funds with holdings; "
        f"looked-through weight {lt_coverage.get('looked_through_weight_pct_of_fund_nav')}% of fund NAV; {len(issuer_exposure)} underlying exposure rows). "
        "Unverified for completeness — downgraded by the aggregator, reported separately, never added to NAV."
    )
    lines.append(
        f"- Restricted/unavailable: restricted positions = {len(restricted.get('restricted_positions') or [])}, "
        f"nontradable/locked/restricted lots = {sum(1 for p in positions if p.get('nontradable') or p.get('restricted') or p.get('locked'))}; "
        f"unavailable issuers in coverage = {cov_count.get('unavailable')}."
    )
    lines.append(
        f"- Unprocessed: {cov_count.get('unprocessed')} issuers ({cov_pct.get('unprocessed')}% NAV) — full resolutions in private JSON. "
        "These were not assessed against these six events; no exposure is claimed or denied for them."
    )
    lines.append("")
    lines.append("## Production renderer output (verbatim)")
    lines.append("")
    lines.append(rendered.rstrip())
    lines.append("")
    lines.append("## Limitations")
    lines.append("- Aggregation is only as complete as the six researched events and the candidate mappings above.")
    lines.append("- Partial top-holdings look-through cannot support complete indirect exposure claims.")
    lines.append("- Quantified magnitudes exist only where a stored verified sensitivity bridge activated the labelled scenario; otherwise direction/mechanism only.")
    lines.append("- Durations are unknown unless an explicit effective/contractual date exists (export rule, defence delivery schedule). No generic durations were assigned.")
    private_md = "\n".join(lines) + "\n"

    PRIVATE_DIR.mkdir(parents=True, exist_ok=True)
    PRIVATE_MD.write_text(private_md, encoding="utf-8")
    PRIVATE_JSON.write_text(json.dumps(private_payload, indent=2, default=str) + "\n", encoding="utf-8")

    # ---- Sanitized tracked outputs: counts / percentages / method findings ONLY ----
    def _event_sanitized(event_row: dict) -> dict:
        cands = event_row["candidates"]
        direct_nav = round(sum(c["direct_nav_weight_pct"] for c in cands if "direct" in c["association"]), 2)
        indirect_pct = round(sum(c["indirect_exposure_pct_of_nav"] for c in cands if "indirect_partial_top_holdings_lookthrough" in c["association"]), 2)
        return {
            "event_class": event_row["event"]["generic_label"],
            "candidate_issuers_considered_count": len(cands),
            "direct_matched_issuer_count": sum(1 for c in cands if "direct" in c["association"]),
            "indirect_only_matched_issuer_count": sum(1 for c in cands if "indirect_partial_top_holdings_lookthrough" in c["association"] and "direct" not in c["association"]),
            "not_held_directly_or_in_partial_lookthrough_count": sum(1 for c in cands if "not_held_directly_or_in_partial_lookthrough" in c["association"]),
            "direct_nav_weight_pct": direct_nav,
            "indirect_exposure_pct_of_nav_partial_lookthrough": indirect_pct,
        }

    sanitized_events = [_event_sanitized(row) for row in event_rows]
    summary = aggregate.get("exposure_summary") or {}
    sanitized = {
        "schema": "m7_5_4b_1_portfolio_sanitized_v1",
        "milestone": "7.5.4B.1 WP14",
        "mode": "offline deterministic local mapping of researched public events to a stored private portfolio; no network/AI calls; no broker refresh; read-only",
        "ai_calls": 0,
        "http_calls": 0,
        "denominators": {
            "resolved_issuer_count_including_lookthrough_only": resolved.get("issuer_count"),
            "direct_resolved_issuer_count": sum(1 for row in resolved.get("positions") or [] if row.get("direct_holding")),
            "position_lots_count": len(positions),
            "lots_without_base_value_count": sum(1 for p in positions if p.get("market_value_base") is None),
            "lots_without_base_value_pct": _pct(sum(1 for p in positions if p.get("market_value_base") is None), len(positions)),
            "usd_fx_injected_from_stored_verified_observation": bool(fx_injection.get("injected")),
            "analysis_documents_loaded_count": len({id(doc) for doc in analysis_docs.values()}),
        },
        "coverage": {
            "by_issuer_count": cov_count,
            "by_nav_weight_pct": cov_pct,
            "note": "processed = assessed against the researched events; unprocessed issuers remain for future event research; absence of acquired news is not evidence of absence of risk",
        },
        "exposure": {
            "nav_pct_potentially_exposed": summary.get("nav_pct_potentially_exposed"),
            "opposing_same_event_exposure_count": len(opposing),
            "qualitative_exposure_count": summary.get("qualitative_exposures"),
            "unmapped_exposure_count": summary.get("unmapped_exposures"),
            "direct_holding_exposure_count": summary.get("direct_holding_exposures"),
            "verified_complete_lookthrough_exposure_count": 0,
            "note": "exposed NAV % is association weight, never an amount at risk; intrinsic-value effects are not market losses",
        },
        "lookthrough": {
            "fund_count": lt_coverage.get("fund_count"),
            "funds_with_partial_top_holdings_count": lt_coverage.get("funds_with_holdings"),
            "funds_without_holdings_count": len(lt_coverage.get("funds_without_holdings") or []),
            "looked_through_weight_pct_of_fund_nav": lt_coverage.get("looked_through_weight_pct_of_fund_nav"),
            "underlying_exposure_row_count": len(issuer_exposure),
            "classification": "partial top-holdings only; not a verified complete look-through; exposure-only, never added to NAV",
        },
        "restricted": {
            "restricted_positions_count": len(restricted.get("restricted_positions") or []),
            "declarations_count": len(restricted.get("declarations") or []),
        },
        "per_event_class": sanitized_events,
        "scenario_activation": {
            "oil_candidates_directly_matched_count": sanitized_events[0]["direct_matched_issuer_count"] if sanitized_events else 0,
            "activations_with_company_annual_effect_count": sum(1 for r in activation_results.values() if r["activations_count"] > 0),
            "revaluations_completed_count": sum(1 for r in revalue_results.values() if r.get("status") == "completed"),
            "note": "the only scenario size used is an explicitly labelled illustrative Brent +$5/bbl for 12 months; "
            "company effects are reported only where a stored verified sensitivity bridge activated, and are never "
            "summed into a portfolio loss figure",
        },
        "method_findings": [
            "A commodity price observation was kept distinct from an underlying supply event: causal attribution required documented production shut-ins/flow constraints, not a price level.",
            "An effective export-control rule for four named technology categories was not mapped onto sector neighbours by keyword: one equipment issuer had no direct product match (refused), and others remained unresolved/contextual without product-level mapping.",
            "A quarterly earnings exhibit was classified as reported results plus guidance issuance, not as a guidance revision, absent a prior-vintage comparison; the pre-existing expectation disagreement was preserved unresolved.",
            "Defence benefit was credited only on signed contract/call-off and signed procurement-addendum evidence; a programme allocation announcement without a named beneficiary was left unresolved and produced no issuer exposure.",
            "Funds look-through in stored computed coverage is partial fact-sheet top-holdings for a minority of funds; indirect matches were downgraded from verified status and separated from direct exposure.",
            "No generic event durations were assigned: explicit effective dates and contractual delivery schedules were used where present, otherwise duration was recorded as unknown.",
            "Opposing signs on a shared commodity factor were preserved per issuer (producer-beneficial versus fuel-cost-adverse channel) rather than netted at portfolio level.",
        ],
        "limitations": [
            "Only six researched public events were mapped; most resolved issuers remain unprocessed for event risk (see coverage).",
            "Partial top-holdings look-through cannot support complete indirect exposure claims; funds without holdings files contribute no underlying mapping.",
            "Where no stored verified sensitivity bridge existed, only direction/mechanism are reported; magnitudes are refused rather than invented.",
            "Company analyses were available for only a subset of holdings, limiting offline production event-summary cross-checks to that subset.",
        ],
        "runtime_seconds": round(time.perf_counter() - started, 2),
    }
    SANITIZED_JSON.write_text(json.dumps(sanitized, indent=2) + "\n", encoding="utf-8")

    md_lines = [
        "# Milestone 7.5.4B.1 WP14 — sanitized portfolio briefing summary",
        "",
        "Offline, deterministic, local-only mapping of researched public events to the stored private portfolio "
        "(production `compute_portfolio` with look-through, production event-portfolio aggregation and rendering). "
        "AI calls: 0. HTTP calls: 0. No broker refresh, no orders, no cache deletion.",
        "",
        "This tracked document contains only percentages, issuer counts and methodological findings. "
        "It contains no holdings list, quantities, amounts, account details or weights by issuer. "
        "The thorough private report is gitignored under `.cache/audit/`.",
        "",
        "## Coverage (explicit denominators)",
        "",
        f"- Resolved issuers incl. look-through-only rows: {sanitized['denominators']['resolved_issuer_count_including_lookthrough_only']} "
        f"(direct resolved issuers: {sanitized['denominators']['direct_resolved_issuer_count']}; position lots: {sanitized['denominators']['position_lots_count']}).",
        f"- Lots without a base-currency value after FX handling: {sanitized['denominators']['lots_without_base_value_count']} "
        f"({sanitized['denominators']['lots_without_base_value_pct']}%). USD FX was injected from a stored verified FRED EUR/USD observation via the production FX-injection path; without any USD rate, production accounting excludes USD lots from base-currency totals entirely.",
        f"- Processed: {cov_count.get('processed')} issuers ({cov_pct.get('processed')}% of NAV); "
        f"unprocessed: {cov_count.get('unprocessed')} ({cov_pct.get('unprocessed')}%); "
        f"unavailable: {cov_count.get('unavailable')} ({cov_pct.get('unavailable')}%); "
        f"genuinely unaffected among processed: {cov_count.get('genuinely_unaffected')} ({cov_pct.get('genuinely_unaffected')}%).",
        f"- NAV potentially exposed (material/contextual assessed issuers): {summary.get('nav_pct_potentially_exposed')}% — association weight only, never an amount at risk.",
        f"- Same-event opposing exposures established: {len(opposing)}.",
        "",
        "## Per-event-class association (counts and NAV percentages only)",
        "",
        "| Event class | Candidates considered | Direct matched | Indirect-only (partial look-through) | Not held either way | Direct NAV % | Indirect % of NAV |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for row in sanitized_events:
        md_lines.append(
            f"| {row['event_class']} | {row['candidate_issuers_considered_count']} | {row['direct_matched_issuer_count']} | "
            f"{row['indirect_only_matched_issuer_count']} | {row['not_held_directly_or_in_partial_lookthrough_count']} | "
            f"{row['direct_nav_weight_pct']}% | {row['indirect_exposure_pct_of_nav_partial_lookthrough']}% |"
        )
    md_lines += [
        "",
        "## Fund look-through honesty",
        "",
        f"- Funds in computed coverage: {lt_coverage.get('fund_count')}; with partial top-holdings: {lt_coverage.get('funds_with_holdings')}; "
        f"without holdings: {len(lt_coverage.get('funds_without_holdings') or [])}. "
        f"Looked-through weight: {lt_coverage.get('looked_through_weight_pct_of_fund_nav')}% of fund NAV; underlying exposure rows: {len(issuer_exposure)}.",
        "- Classification: partial fact-sheet top-holdings only — NOT a verified complete look-through. "
        "Indirect matches were downgraded from verified status, separated from direct exposure, and never added to NAV.",
        "",
        "## Methodological findings",
        "",
    ]
    md_lines += [f"- {finding}" for finding in sanitized["method_findings"]]
    md_lines += ["", "## Limitations", ""]
    md_lines += [f"- {item}" for item in sanitized["limitations"]]
    md_lines += [
        "",
        "## Scenario discipline",
        "",
        "- The only scenario size used is an explicitly labelled illustrative Brent +$5/bbl path for 12 months. "
        "Company-level annual effects are reported privately only where a stored verified sensitivity bridge activated; "
        f"in this run: activations with an annual effect = {sanitized['scenario_activation']['activations_with_company_annual_effect_count']}, "
        f"engine revaluations completed = {sanitized['scenario_activation']['revaluations_completed_count']}. "
        "No portfolio loss figure is formed from scenario sensitivities, and no intrinsic-value change is presented as a market-price move.",
        "",
    ]
    SANITIZED_MD.write_text("\n".join(md_lines), encoding="utf-8")

    # Console: sanitized summary only (no tickers, amounts or account data).
    print(
        json.dumps(
            {
                "coverage_by_issuer_count": cov_count,
                "coverage_by_nav_weight_pct": cov_pct,
                "nav_pct_potentially_exposed": summary.get("nav_pct_potentially_exposed"),
                "opposing_exposures_count": len(opposing),
                "per_event_class": sanitized_events,
                "lookthrough_fund_count": lt_coverage.get("fund_count"),
                "lookthrough_funds_with_partial_holdings": lt_coverage.get("funds_with_holdings"),
                "lookthrough_weight_pct_of_fund_nav": lt_coverage.get("looked_through_weight_pct_of_fund_nav"),
                "activations_with_annual_effect": sanitized["scenario_activation"]["activations_with_company_annual_effect_count"],
                "revaluations_completed": sanitized["scenario_activation"]["revaluations_completed_count"],
                "ai_calls": 0,
                "http_calls": 0,
                "files_written": [PRIVATE_MD.name, PRIVATE_JSON.name, SANITIZED_MD.name, SANITIZED_JSON.name],
                "runtime_seconds": sanitized["runtime_seconds"],
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
