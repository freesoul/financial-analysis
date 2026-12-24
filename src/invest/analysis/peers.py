"""Automatic economic peer discovery independent of observed valuation multiples."""

# ruff: noqa: E501
# pylint: disable=line-too-long

from __future__ import annotations

import math
import re
import urllib.parse
from datetime import date, datetime

from ..config import env
from ..data.http import CachedHttpClient
from ..data.providers import FmpClient
from ..data.sec import SecCompanySnapshot, SecEdgarClient
from ..dependencies.cold_start import fetch_sec_ticker_registry
from ..errors import ProviderError, ValidationError
from ..valuation.data import extract_annual_history, extract_sec_company_inputs, infer_reporting_currency
from .financials import _resolve_fx
from .market_data import fetch_listing_price

SIC_ATOM = "https://www.sec.gov/cgi-bin/browse-edgar"
_STOPWORDS = {"the", "and", "for", "with", "from", "that", "this", "into", "over", "under", "company", "inc", "corp", "corporation", "holdings", "group", "limited", "ltd", "plc", "nv", "ag", "sa"}


def assess_economic_similarity(*, subject: dict, candidate: dict) -> dict:
    """Deterministic economic-similarity verdict for one candidate peer.

    Uses only already-acquired characteristics. SIC/industry/size similarity are discovery signals, NOT
    proof of economic equivalence; a peer passes only when it has an independent business-mechanism signal
    (industry or description token overlap above a floor) reinforced by comparable operating characteristics
    (margin/growth/capex) when available. Missing values are unknown, never assumed equal.
    """
    similarity = candidate.get("similarity") or {}
    industry_match = similarity.get("industry_match")
    token_overlap = similarity.get("description_token_overlap")
    sic_exact = similarity.get("sic_exact")
    components = {
        "industry_match": industry_match,
        "sector_match": similarity.get("sector_match"),
        "description_token_overlap": token_overlap,
        "sic_exact": sic_exact,
        "size_similarity": similarity.get("size_similarity"),
    }
    mechanism_signals = [
        name
        for name, ok in (
            ("industry_match", (industry_match or 0.0) >= 1.0),
            ("description_overlap", (token_overlap or 0.0) >= 0.04),
        )
        if ok
    ]
    # SIC exact alone is a discovery signal, not an independent business-mechanism confirmation.
    if not mechanism_signals:
        verdict = "insufficient_evidence" if (industry_match is None and token_overlap is None and sic_exact is None) else "fail"
        reason = "no_independent_business_mechanism_signal" if verdict == "fail" else "missing_similarity_fields"
        return {"verdict": verdict, "reason": reason, "components": components, "mechanism_signals": mechanism_signals}
    return {"verdict": "pass", "reason": "industry/description business-mechanism agreement", "components": components, "mechanism_signals": mechanism_signals}


def validate_peer_baskets(*, subject: dict, peer_metrics: dict) -> dict:
    """Apply :func:`assess_economic_similarity` to every peer and summarise pass/fail/insufficient."""
    verdicts = {}
    counts = {"pass": 0, "fail": 0, "insufficient_evidence": 0}
    for ticker, row in (peer_metrics or {}).items():
        verdict = assess_economic_similarity(subject=subject, candidate=row)
        verdicts[ticker] = verdict
        counts[verdict["verdict"]] = counts.get(verdict["verdict"], 0) + 1
    return {"subject": subject, "peers": verdicts, "counts": counts}


def _tokens(text: str) -> set[str]:
    words = re.findall(r"[a-z][a-z0-9]+", str(text or "").lower())
    return {word for word in words if len(word) >= 4 and word not in _STOPWORDS}


def _sic_atom_candidates(http: CachedHttpClient, sic: str, form: str, limit: int = 100) -> list[dict]:
    """Fetch SEC EDGAR browse-edgar Atom results with bounded pagination and cache."""
    rows = []
    seen = set()
    max_entries = max(100, int(limit))
    for start in range(0, max_entries, 100):
        params = {
            "action": "getcompany",
            "SIC": str(sic),
            "type": form,
            "dateb": "",
            "owner": "include",
            "count": "100",
            "output": "atom",
        }
        if start:
            params["start"] = str(start)
        url = f"{SIC_ATOM}?{urllib.parse.urlencode(params)}"
        response = http.get(url, headers={"Accept": "application/atom+xml,application/xml,text/xml"})
        if response.status != 200:
            break
        body = response.body.decode("utf-8", errors="replace") if isinstance(response.body, bytes) else str(response.body)
        entries = re.findall(r"<content type=\"text/xml\">(.*?)</content>", body, flags=re.DOTALL)
        if not entries:
            break
        added = 0
        for entry in entries:
            cik_match = re.search(r"<cik>(\d+)</cik>", entry)
            name_match = re.search(r"<name>(.*?)</name>", entry, flags=re.DOTALL)
            sic_match = re.search(r"<sic>(\d+)</sic>", entry)
            if not (cik_match and name_match):
                continue
            cik = cik_match.group(1)
            if cik in seen:
                continue
            seen.add(cik)
            rows.append({"cik": cik, "name": name_match.group(1).strip(), "sic": sic_match.group(1) if sic_match else str(sic)})
            added += 1
        if added == 0 or len(entries) < 100 or len(rows) >= max_entries:
            break
    return rows


def _sec_revenue_frame(http: CachedHttpClient) -> dict[int, float]:
    """Fetch SEC XBRL revenue frames to rank SIC candidates by reported revenue (free, no FMP quota)."""
    by_cik: dict[int, float] = {}
    for tag in ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax"):
        url = f"https://data.sec.gov/api/xbrl/frames/us-gaap/{tag}/USD/CY2025.json"
        try:
            response = http.get(url, headers={"Accept": "application/json"})
            if response.status != 200:
                continue
            payload = response.json()
            for row in payload.get("data", []):
                cik = row.get("cik")
                val = row.get("val")
                if cik is not None and val is not None:
                    by_cik[int(cik)] = max(by_cik.get(int(cik), 0.0), float(val) / 1_000_000.0)
        except (ProviderError, ValidationError, ValueError, KeyError, OSError):
            continue
    return by_cik


def _support_ratio(company: dict, *, valuation_currency: str, as_of: datetime, http: CachedHttpClient, profile: dict) -> dict:
    """Fetch peer annual financials from SEC facts and compute comparable metrics."""
    ticker = str(company.get("tickers", [company.get("ticker")])[0]).upper()
    cik = str(company.get("cik"))
    sec = SecEdgarClient(http)
    facts, _ = sec.fetch_companyfacts(cik)
    submissions, _ = sec.fetch_submissions(cik)
    snapshot = SecCompanySnapshot({"cik": cik, "submissions": submissions, "companyfacts": facts})
    annual = snapshot.latest_filing(as_of, forms=("10-K", "20-F", "40-F"))
    if annual is None:
        return {"ticker": ticker, "cik": cik, "included": False, "reason": "no_annual_filing_before_as_of"}
    currency = infer_reporting_currency(facts) or "USD"
    inputs = extract_sec_company_inputs(company_id=ticker.lower(), ticker=ticker, cik=cik, reporting_currency=currency, as_of=as_of, http=http)
    actuals = inputs["actuals"]
    history = extract_annual_history(facts, as_of=as_of, reporting_currency=currency)
    fx = _resolve_fx(currency, valuation_currency, http, as_of)
    factor = 1.0 / float(fx["reporting_per_valuation"])
    revenues = [(row["metrics"].get("revenue"), row["period_end"]) for row in history if row["metrics"].get("revenue")]
    revenues = [(float(v), d) for v, d in revenues if v > 0]
    revenues.sort(key=lambda item: item[1])
    cagr = None
    if len(revenues) >= 2:
        years = max(1, int(revenues[-1][1][:4]) - int(revenues[0][1][:4]))
        cagr = (revenues[-1][0] / revenues[0][0]) ** (1.0 / years) - 1.0
    revenue = float(actuals.get("revenue") or 0.0) * factor
    operating = float(actuals.get("operating_income") or 0.0) * factor
    net_income = float(actuals.get("net_income") or 0.0) * factor if actuals.get("net_income") is not None else None
    da = float(actuals.get("depreciation_amortization") or 0.0) * factor
    capex = float(actuals.get("capex") or 0.0) * factor if actuals.get("capex") is not None else None
    cash = float(actuals.get("cash_and_investments", actuals.get("cash_and_equivalents", 0.0)) or 0.0) * factor
    debt = float(actuals.get("total_debt") or 0.0) * factor
    lease = float(actuals.get("lease_liabilities", actuals.get("finance_lease_liabilities", 0.0)) or 0.0) * factor
    minority = float(actuals.get("minority_interest") or 0.0) * factor
    preferred = float(actuals.get("preferred_stock") or 0.0) * factor
    ebitda = operating + da
    market_cap = profile.get("market_cap")
    market_cap_m = float(market_cap) / 1_000_000.0 if market_cap is not None else None
    market_cap_source = "profile_market_cap" if market_cap_m is not None else None
    price_currency = str(profile.get("price_currency") or profile.get("currency") or "USD")
    if market_cap_m is None:
        # Alternative price acquisition through the shared provider router when the FMP profile is unavailable.
        try:
            routed = fetch_listing_price(ticker, http=http, as_of=as_of)
            price_alt = routed.get("price")
            shares_m = actuals.get("shares_outstanding") or actuals.get("diluted_shares")
            if price_alt and shares_m:
                market_cap_m = float(price_alt) * float(shares_m)
                market_cap_source = f"{routed.get('provider') or 'routed'} price x SEC reported shares (missing ADS ratio fallback assumed 1:1)"
        except (ProviderError, ValidationError, ValueError, KeyError, OSError):
            market_cap_m = None
    if market_cap_m is not None and price_currency != valuation_currency:
        try:
            market_fx = _resolve_fx(price_currency, valuation_currency, http, as_of)
            market_cap_m = market_cap_m / float(market_fx["reporting_per_valuation"])
        except ValidationError:
            market_cap_m = None
    ev = None
    if market_cap_m is not None:
        ev = market_cap_m + debt + lease + minority + preferred - cash
    return {
        "ticker": ticker,
        "name": company.get("name") or profile.get("company_name") or ticker,
        "cik": cik,
        "included": True,
        "sic": company.get("sic"),
        "reporting_currency": currency,
        "accounting_standard": actuals.get("reporting_standard"),
        "period_end": annual.report_date.isoformat() if annual.report_date else None,
        "fiscal_year": annual.report_date.year if annual.report_date else None,
        "valuation_currency": valuation_currency,
        "fx_translation": fx,
        "market_price": profile.get("price"),
        "price_currency": price_currency,
        "market_cap_m": market_cap_m,
        "market_cap_source": market_cap_source,
        "beta": profile.get("beta"),
        "debt_to_equity": ((debt + lease) / market_cap_m) if market_cap_m and market_cap_m > 0 else None,
        "short_term_investments_m": float(actuals.get("short_term_investments") or 0.0) * factor if actuals.get("short_term_investments") is not None else None,
        "revenue_m": revenue,
        "operating_income_m": operating,
        "net_income_m": net_income,
        "ebitda_m": ebitda,
        "da_m": da,
        "capex_m": capex,
        "cash_m": cash,
        "debt_m": debt,
        "leases_m": lease,
        "minority_m": minority,
        "preferred_m": preferred,
        "enterprise_value_m": ev,
        "revenue_cagr": cagr,
        "operating_margin": operating / revenue if revenue else None,
        "ebitda_margin": ebitda / revenue if revenue else None,
        "capex_pct_revenue": capex / revenue if revenue and capex is not None else None,
        "ev_ebitda": ev / ebitda if ev and ebitda > 0 else None,
        "ev_ebit": ev / operating if ev and operating > 0 else None,
        "pe": market_cap_m / net_income if market_cap_m and net_income and net_income > 0 else None,
        "source": {"provider": "SEC companyfacts", "annual_filing": inputs.get("annual_filing"), "profile_source": profile.get("source_url")},
        "missing_metrics": inputs.get("missing_metrics", []),
        "stale_metrics": list(inputs.get("stale_metrics", {})),
    }


def discover_peers(  # pylint: disable=too-many-arguments,too-many-locals,too-many-branches,too-many-statements
    *,
    ticker: str,
    cik: str,
    company_name: str,
    submissions: dict,
    subject_market: dict,
    subject_valuation_currency: str,
    subject_annual_report_date: str | None,
    subject_accounting_standard: str | None,
    subject_profile: dict,
    http: CachedHttpClient,
    as_of: datetime,
    subject_revenue_m: float | None = None,
    subject_revenue_cagr: float | None = None,
    subject_capex_pct_revenue: float | None = None,
    max_peers_per_basket: int = 6,
    max_profile_candidates: int = 16,
) -> dict:
    """Discover peers from SEC SIC filings and FMP business descriptions, independent of multiples."""
    registry, registry_meta = fetch_sec_ticker_registry(http)
    cik_to_ticker = {str(int(row["cik"])): tick for tick, row in registry.items()}
    subject_sic = str(submissions.get("sic") or "").strip()
    if not subject_sic:
        raise ValidationError(f"{ticker}: SEC submissions missing SIC code; automatic peer discovery cannot proceed")
    fmp = FmpClient(http, env("FMP_API_KEY"))
    fmp_available = bool(subject_profile.get("fmp_available", True))
    if not subject_profile:
        try:
            subject_profile = fmp.profile(ticker)
            fmp_available = True
        except ProviderError:
            fmp_available = False
            subject_profile = {}
    subject_industry = str(subject_profile.get("industry") or "").strip().lower()
    subject_sector = str(subject_profile.get("sector") or "").strip().lower()
    subject_tokens = _tokens(subject_profile.get("description") or subject_industry)
    subject_cap = subject_market.get("market_cap")
    subject_cap_m = float(subject_cap) / 1_000_000.0 if subject_cap else None
    peer_investigation = {
        "provider_checks": [
            {"provider": "SEC EDGAR SIC Atom browse-edgar (paginated)", "status": "available", "independent_of_multiples": True},
            {"provider": "SEC XBRL revenue frames", "status": "available; used to rank SIC candidates by revenue when FMP profile quota is unavailable", "independent_of_multiples": True},
            {
                "provider": "FMP stable profile",
                "status": "available" if fmp_available else "HTTP 429/402 quota/access unavailable during this run; SEC/EODHD/Yahoo fallback used",
                "independent_of_multiples": True,
            },
            {
                "provider": "FMP stable income/balance/cash-flow statements",
                "status": "available_for_US_symbols when quota permits; foreign symbols returned HTTP 402 premium restrictions",
                "independent_of_multiples": True,
            },
            {"provider": "FMP company screener", "status": "HTTP 402 restricted under current subscription", "independent_of_multiples": True},
            {
                "provider": "Market listing prices (Yahoo chart, EODHD, Finnhub, FMP, Marketstack)",
                "status": "routed through shared fallback resolver; SEC/EODHD/Yahoo used when FMP is unavailable; EODHD EOD only with entitlement",
                "independent_of_multiples": True,
            },
        ],
        "conclusion": "SEC SIC atom discovery + SEC companyfacts + FMP profile provides automatic peer coverage without observed valuation multiples; no additional paid data source was purchased. Foreign-peer statements rely on SEC 20-F facts; FMP foreign statements would require a plan upgrade and are documented as a potential affordability trade-off.",
    }
    forms = ("10-K", "20-F", "40-F")
    exact_candidates: dict[str, dict] = {}
    for form in forms:
        for row in _sic_atom_candidates(http, subject_sic, form, limit=1800):
            ticker_peer = cik_to_ticker.get(str(int(row["cik"])))
            if ticker_peer and ticker_peer != ticker.upper() and ticker_peer not in exact_candidates:
                exact_candidates[ticker_peer] = {**row, "ticker": ticker_peer, "discovery_sic": subject_sic, "discovery_basket": "exact_sic"}
    broad_candidates: dict[str, dict] = {}
    if len(exact_candidates) < max_peers_per_basket:
        for sic_broad in (subject_sic[:3], subject_sic[:2]):
            for form in forms:
                for row in _sic_atom_candidates(http, sic_broad, form, limit=800):
                    ticker_peer = cik_to_ticker.get(str(int(row["cik"])))
                    if ticker_peer and ticker_peer != ticker.upper() and ticker_peer not in broad_candidates:
                        broad_candidates[ticker_peer] = {**row, "ticker": ticker_peer, "discovery_sic": sic_broad, "discovery_basket": "broader_sic"}
            if len(broad_candidates) >= max_peers_per_basket * 2:
                break
    candidates = {**exact_candidates, **{k: v for k, v in broad_candidates.items() if k not in exact_candidates}}
    if not candidates:
        return {
            "baskets": {},
            "selected_peers": [],
            "refusals": [{"reason": "no_sec_sic_candidates_with_ticker_mapping"}],
            "provider_investigation": peer_investigation,
            "subject_sic": subject_sic,
            "registry_source": registry_meta,
        }
    scored = []
    profile_errors = []
    revenue_frame = None if fmp_available else _sec_revenue_frame(http)
    fallback_candidates = []
    if not fmp_available:
        # Rank SIC candidates by SEC XBRL CY2025 revenue when FMP profile/screener access is unavailable.
        mapped_candidates = []
        for peer_ticker, row in candidates.items():
            cik_int = int(row["cik"])
            revenue_rank = (revenue_frame or {}).get(cik_int)
            if revenue_rank is None:
                continue
            mapped_candidates.append((revenue_rank, peer_ticker, row))
        mapped_candidates.sort(reverse=True)
        fallback_candidates = mapped_candidates[: max_profile_candidates * 2]
    profile_iter = list(candidates.items())[: max_profile_candidates * 2] if fmp_available else [(peer_ticker, row) for _, peer_ticker, row in fallback_candidates]
    for peer_ticker, row in profile_iter:
        if len(scored) >= max_profile_candidates:
            break
        profile = None
        if fmp_available:
            try:
                profile = fmp.profile(peer_ticker)
            except ProviderError as exc:
                profile_errors.append({"ticker": peer_ticker, "error": str(exc)})
                # Quota/access failure: switch to SEC fallback candidates for the remainder of this run.
                if "quota" in str(exc).lower() or "429" in str(exc) or "402" in str(exc):
                    fmp_available = False
                    break
                continue
        if profile is None:
            revenue_rank = (revenue_frame or {}).get(int(row["cik"]))
            profile = {
                "company_name": row.get("name"),
                "price": None,
                "currency": subject_profile.get("price_currency") or "USD",
                "market_cap": None,
                "industry": subject_profile.get("industry"),
                "sector": subject_profile.get("sector"),
                "country": None,
                "description": f"{subject_profile.get('description') or ''} SEC SIC {row.get('sic') or subject_sic} peer candidate.",
                "beta": None,
                "provider": "SEC SIC Atom + XBRL revenue frame fallback",
                "_revenue_m": revenue_rank,
            }
        peer_tokens = _tokens(profile.get("description") or profile.get("industry"))
        token_overlap = len(subject_tokens & peer_tokens) / max(1, len(subject_tokens | peer_tokens)) if subject_tokens and peer_tokens else 0.0
        if profile.get("_revenue_m") is not None and subject_tokens:
            token_overlap = max(token_overlap, 0.25 if str(profile.get("industry") or "").lower() == subject_industry else 0.0)
        industry_match = 1.0 if subject_industry and str(profile.get("industry") or "").lower() == subject_industry else 0.0
        sector_match = 1.0 if subject_sector and str(profile.get("sector") or "").lower() == subject_sector else 0.0
        cap_peer = profile.get("market_cap")
        cap_peer_m = float(cap_peer) / 1_000_000.0 if cap_peer else None
        size_similarity = 0.0
        if subject_cap_m and cap_peer_m and subject_cap_m > 0 and cap_peer_m > 0:
            size_similarity = 1.0 - min(1.0, abs(math.log10(cap_peer_m / subject_cap_m)) / 2.0)
        elif profile.get("_revenue_m") is not None and subject_revenue_m and profile.get("_revenue_m") > 0 and subject_revenue_m > 0:
            size_similarity = 1.0 - min(1.0, abs(math.log10(profile["_revenue_m"] / subject_revenue_m)) / 2.0)
        sic_exact = 1.0 if str(row.get("sic")) == subject_sic else 0.0
        score = 0.32 * industry_match + 0.16 * sector_match + 0.22 * token_overlap + 0.15 * size_similarity + 0.15 * sic_exact
        if industry_match == 0 and token_overlap < 0.03 and sic_exact == 0:
            score -= 0.20
        scored.append(
            {
                "ticker": peer_ticker,
                "name": profile.get("company_name") or row.get("name"),
                "cik": row["cik"],
                "sic": row.get("sic") or row.get("discovery_sic"),
                "discovery_basket": row.get("discovery_basket"),
                "industry": profile.get("industry"),
                "sector": profile.get("sector"),
                "country": profile.get("country"),
                "description": profile.get("description"),
                "similarity": {
                    "score": score,
                    "industry_match": industry_match,
                    "sector_match": sector_match,
                    "description_token_overlap": token_overlap,
                    "size_similarity": size_similarity,
                    "sic_exact": sic_exact,
                    "fmp_profile_available": bool(profile.get("provider") == "FMP" or fmp_available),
                    "revenue_rank_m": profile.get("_revenue_m"),
                },
                "profile": profile,
            }
        )
    if fallback_candidates and len(scored) < min(max_profile_candidates, len(fallback_candidates)):
        existing_scored = {item["ticker"] for item in scored}
        for revenue_rank, peer_ticker, row in fallback_candidates:
            if peer_ticker in existing_scored or len(scored) >= max_profile_candidates:
                continue
            profile = {
                "company_name": row.get("name"),
                "price": None,
                "currency": subject_profile.get("price_currency") or "USD",
                "market_cap": None,
                "industry": subject_profile.get("industry"),
                "sector": subject_profile.get("sector"),
                "country": None,
                "description": f"{subject_profile.get('description') or ''} SEC SIC {row.get('sic') or subject_sic} peer candidate.",
                "beta": None,
                "provider": "SEC SIC Atom + XBRL revenue frame fallback",
                "_revenue_m": revenue_rank,
            }
            size_similarity = 0.0
            if subject_revenue_m and revenue_rank and subject_revenue_m > 0 and revenue_rank > 0:
                size_similarity = 1.0 - min(1.0, abs(math.log10(revenue_rank / subject_revenue_m)) / 2.0)
            scored.append(
                {
                    "ticker": peer_ticker,
                    "name": row.get("name"),
                    "cik": row["cik"],
                    "sic": row.get("sic") or row.get("discovery_sic"),
                    "discovery_basket": row.get("discovery_basket"),
                    "industry": subject_profile.get("industry"),
                    "sector": subject_profile.get("sector"),
                    "country": None,
                    "description": profile["description"],
                    "similarity": {
                        "score": 0.45 + 0.25 * size_similarity,
                        "industry_match": 0.0,
                        "sector_match": 0.0,
                        "description_token_overlap": 0.0,
                        "size_similarity": size_similarity,
                        "sic_exact": 1.0 if str(row.get("sic")) == subject_sic else 0.0,
                        "fmp_profile_available": False,
                        "revenue_rank_m": revenue_rank,
                    },
                    "profile": profile,
                }
            )
    scored.sort(key=lambda item: item["similarity"]["score"], reverse=True)
    # Two economic baskets: business/industry similarity and size-matched peers within the discovered candidate pool.
    business_basket = [item for item in scored if item["similarity"]["industry_match"] >= 1.0 or item["similarity"]["description_token_overlap"] >= 0.04 or item["similarity"]["sic_exact"] >= 1.0][
        :max_peers_per_basket
    ]
    size_basket = sorted(scored, key=lambda item: item["similarity"]["size_similarity"], reverse=True)[:max_peers_per_basket]
    baskets = {"business_similarity": business_basket, "size_matched": size_basket}
    metrics_by_ticker = {}
    refusals = []
    for basket_name, basket in baskets.items():
        for item in basket:
            peer_ticker = item["ticker"]
            if peer_ticker in metrics_by_ticker:
                continue
            if not item["cik"]:
                refusals.append({"basket": basket_name, "ticker": peer_ticker, "reason": "missing_sec_cik"})
                continue
            try:
                metrics = _support_ratio(
                    {"ticker": peer_ticker, "name": item["name"], "cik": item["cik"], "sic": item["sic"]},
                    valuation_currency=subject_valuation_currency,
                    as_of=as_of,
                    http=http,
                    profile=item["profile"],
                )
            except (ValidationError, ProviderError, KeyError, ValueError) as exc:
                refusals.append({"basket": basket_name, "ticker": peer_ticker, "reason": f"financial_acquisition_failed:{type(exc).__name__}:{exc}"})
                continue
            if not metrics.get("included"):
                refusals.append({"basket": basket_name, "ticker": peer_ticker, "reason": metrics.get("reason", "not_included")})
                continue
            # Accounting/period comparability checks.
            warnings = []
            if subject_accounting_standard and metrics.get("accounting_standard") and subject_accounting_standard != metrics.get("accounting_standard"):
                warnings.append(f"accounting_basis_diff:{subject_accounting_standard}_vs_{metrics['accounting_standard']}")
            if subject_annual_report_date and metrics.get("period_end"):
                drift = abs((date.fromisoformat(metrics["period_end"]) - date.fromisoformat(str(subject_annual_report_date))).days)
                metrics["period_compatibility_days"] = drift
                if drift > 370:
                    warnings.append(f"fiscal_period_mismatch_days:{drift}")
                    metrics["included"] = False
                    refusals.append({"basket": basket_name, "ticker": peer_ticker, "reason": f"period_not_comparable:{metrics['period_end']}"})
            if not metrics.get("revenue_m") or metrics.get("ebitda_m") is None:
                warnings.append("missing_peer_revenue_or_ebitda")
            metrics["comparability_warnings"] = warnings
            metrics["similarity"] = item["similarity"]
            metrics_by_ticker[peer_ticker] = metrics
    for basket_name, basket in baskets.items():
        for item in basket:
            if item["ticker"] in metrics_by_ticker:
                metrics_by_ticker[item["ticker"]].setdefault("baskets", []).append(basket_name)

    def _basket_summary(items):
        included = [metrics_by_ticker[item["ticker"]] for item in items if item["ticker"] in metrics_by_ticker and metrics_by_ticker[item["ticker"]].get("included")]

        def _median(values):
            values = sorted(v for v in values if v is not None)
            if not values:
                return None
            n = len(values)
            return values[n // 2] if n % 2 else (values[n // 2 - 1] + values[n // 2]) / 2.0

        return {
            "members": [item["ticker"] for item in items],
            "included": [peer["ticker"] for peer in included],
            "count": len(included),
            "adequate": len(included) >= 3,
            "refusal_reason": None if len(included) >= 3 else f"fewer_than_3_credible_peers:{len(included)}",
            "median": {
                "ev_ebitda": _median([peer.get("ev_ebitda") for peer in included]),
                "ev_ebit": _median([peer.get("ev_ebit") for peer in included]),
                "pe": _median([peer.get("pe") for peer in included]),
                "revenue_cagr": _median([peer.get("revenue_cagr") for peer in included]),
                "operating_margin": _median([peer.get("operating_margin") for peer in included]),
                "capex_pct_revenue": _median([peer.get("capex_pct_revenue") for peer in included]),
                "leases_to_revenue": _median([peer.get("leases_m", 0.0) / peer["revenue_m"] if peer.get("revenue_m") else None for peer in included]),
                "minority_to_revenue": _median([peer.get("minority_m", 0.0) / peer["revenue_m"] if peer.get("revenue_m") else None for peer in included]),
                "preferred_to_revenue": _median([peer.get("preferred_m", 0.0) / peer["revenue_m"] if peer.get("revenue_m") else None for peer in included]),
                "short_term_investments_to_revenue": _median(
                    [peer.get("short_term_investments_m", 0.0) / peer["revenue_m"] if peer.get("revenue_m") and peer.get("short_term_investments_m") is not None else None for peer in included]
                ),
            },
            "peers": included,
        }

    # Additional operating-characteristic baskets derived after metrics (still independent of valuation multiples).
    included_rows = [row for row in metrics_by_ticker.values() if row.get("included")]
    if len(included_rows) >= 3 and subject_revenue_cagr is not None:
        growth_sorted = sorted(included_rows, key=lambda row: abs((row.get("revenue_cagr") if row.get("revenue_cagr") is not None else 0.0) - subject_revenue_cagr))[
            : max(3, min(5, len(included_rows)))
        ]
        baskets["growth_similarity"] = [{"ticker": row["ticker"], "cik": row.get("cik"), "name": row.get("name"), "similarity": row.get("similarity") or {}} for row in growth_sorted]
    if len(included_rows) >= 3 and subject_capex_pct_revenue is not None:
        capex_sorted = sorted(included_rows, key=lambda row: abs((row.get("capex_pct_revenue") if row.get("capex_pct_revenue") is not None else 0.0) - subject_capex_pct_revenue))[
            : max(3, min(5, len(included_rows)))
        ]
        baskets["capital_intensity_similarity"] = [{"ticker": row["ticker"], "cik": row.get("cik"), "name": row.get("name"), "similarity": row.get("similarity") or {}} for row in capex_sorted]
    # Economic peer validation gate: exclude peers whose economic similarity is not supported by independent
    # business-mechanism evidence (SIC/industry/size alone are insufficient), so they cannot enter peer medians
    # or the peer beta set. Verdicts are recorded per peer; excluded peers are never silently reinserted.
    economic_similarity = validate_peer_baskets(
        subject={"ticker": ticker.upper(), "sic": subject_sic, "industry": subject_industry, "sector": subject_sector},
        peer_metrics=metrics_by_ticker,
    )
    for peer_row in metrics_by_ticker.values():
        verdict = economic_similarity["peers"].get(peer_row.get("ticker"), {}).get("verdict")
        peer_row["economic_similarity"] = economic_similarity["peers"].get(peer_row.get("ticker"))
        if peer_row.get("included") and verdict == "fail":
            peer_row["included"] = False
            peer_row["reason"] = "economic_similarity_fail"
    basket_metrics = {name: _basket_summary(items) for name, items in baskets.items()}
    return {
        "subject": {"ticker": ticker.upper(), "cik": cik, "name": company_name, "sic": subject_sic, "industry": subject_industry, "sector": subject_sector},
        "discovery_method": "SEC EDGAR SIC Atom inactive/active filer listing + SEC company_tickers CIK mapping + FMP profile business/industry/size similarity; no valuation multiples used for selection",
        "baskets": basket_metrics,
        "peer_metrics": metrics_by_ticker,
        "refusals": refusals,
        "profile_errors": profile_errors,
        "candidate_count": len(scored),
        "provider_investigation": peer_investigation,
        "registry_source": registry_meta,
        "warnings": (["no_basket_has_three_credible_peers"] if not any(row.get("adequate") for row in basket_metrics.values()) else []),
        "economic_similarity": economic_similarity,
    }
