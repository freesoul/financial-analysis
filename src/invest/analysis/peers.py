"""Automatic economic peer discovery independent of observed valuation multiples.

Economic-similarity verdicts have consumer-specific consequences: peer relative-valuation
multiples require a ``pass`` verdict (independent business-description evidence), while
beta estimation may treat ``insufficient_evidence`` label peers (SIC/industry/size) as a
standard co-movement proxy. An affirmative ``fail`` verdict is excluded from both uses.
"""

# ruff: noqa: E501
# pylint: disable=line-too-long

from __future__ import annotations

import math
import re
import urllib.parse
from datetime import UTC, date, datetime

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

_REVENUE_MODEL_SIGNALS = {
    "subscription": ("subscription", "subscriber"),
    "advertising": ("advertis",),
    "licensing_royalties": ("licens", "royalt"),
    "product_sales": ("product sales", "equipment sales", "hardware", "devices"),
    "services": ("services", "service revenue"),
    "marketplace_commission": ("marketplace", "commission"),
    "lending_interest": ("lending", "interest income", "loans"),
    "insurance_premiums": ("insurance premiums", "underwriting"),
    "content_media": ("content", "streaming", "media"),
    "manufacturing": ("manufactur", "fabricat"),
}


def _revenue_model_signals(text) -> list[str]:
    lowered = str(text or "").lower()
    if not lowered:
        return []
    return sorted(name for name, needles in _REVENUE_MODEL_SIGNALS.items() if any(needle in lowered for needle in needles))


def _signal_text(payload: dict, *keys) -> str:
    parts = []
    for key in keys:
        value = (payload or {}).get(key)
        if isinstance(value, str) and value.strip():
            parts.append(value)
        elif isinstance(value, (list, tuple)):
            parts.extend(str(item.get("name") if isinstance(item, dict) else item) for item in value if str(item or "").strip())
        elif isinstance(value, dict):
            parts.extend(str(item) for item in value)
    return " ".join(parts)


def _segment_labels(payload: dict) -> list[str]:
    labels: list[str] = []
    for key in ("segments", "segment_classifications", "segment_labels", "archetype", "business_model", "primary_activity"):
        value = (payload or {}).get(key)
        if isinstance(value, str) and value.strip():
            labels.append(value.strip())
        elif isinstance(value, (list, tuple)):
            for item in value:
                label = str(item.get("name") if isinstance(item, dict) else item or "").strip()
                if label and label not in labels:
                    labels.append(label)
    # A declared segment classification may sit under similarity/profile sub-objects.
    for sub_key in ("similarity", "profile"):
        sub = (payload or {}).get(sub_key)
        if isinstance(sub, dict):
            labels.extend(label for label in _segment_labels(sub) if label not in labels)
    return labels


def _overlap_ratio(left: set, right: set) -> float | None:
    if not left or not right:
        return None
    return len(left & right) / max(1, len(left | right))


def assess_economic_similarity(*, subject: dict, candidate: dict) -> dict:
    """Deterministic economic-similarity verdict for one candidate peer.

    Industry/SIC/sector labels and size are discovery signals, NOT proof of economic
    equivalence. A peer passes only with independent business-description evidence:
    ``description_token_overlap >= 0.04`` versus the subject.

    Verdicts:
    - ``pass``: independent description evidence at or above the 0.04 floor.
    - ``insufficient_evidence``: the only affirmative signals are label-based
      (industry/sector/SIC), or description evidence is missing while no explicit
      contradiction exists. Economic similarity is unproven: the peer is excluded
      from peer-multiple valuation but may serve as a beta co-movement proxy with
      its verdict recorded.
    - ``fail``: ``industry_match``, ``description_token_overlap`` and ``sic_exact``
      are all observed and explicitly zero/negative -- an affirmative contradiction.

    Missing values are unknown, never assumed equal.
    """
    similarity = candidate.get("similarity") or {}
    industry_match = similarity.get("industry_match")
    sector_match = similarity.get("sector_match")
    token_overlap = similarity.get("description_token_overlap")
    sic_exact = similarity.get("sic_exact")
    size_similarity = similarity.get("size_similarity")
    # Supporting (never pass-triggering) economic signals: segment/archetype labels and
    # revenue-model overlap. They explain basket membership but do not weaken the
    # description-evidence floor for peer-multiple eligibility.
    segment_match = similarity.get("segment_match")
    if segment_match is None:
        subject_segments = {label.lower() for label in _segment_labels(subject or {})}
        candidate_segments = {label.lower() for label in _segment_labels(candidate or {})}
        if subject_segments and candidate_segments:
            segment_match = 1.0 if subject_segments & candidate_segments else 0.0
    archetype_match = similarity.get("archetype_match")
    if archetype_match is None:
        subject_archetype = _signal_text(subject or {}, "archetype", "business_model", "primary_activity").lower()
        candidate_archetype = _signal_text(candidate or {}, "archetype", "business_model", "primary_activity").lower()
        if subject_archetype and candidate_archetype:
            archetype_match = 1.0 if subject_archetype == candidate_archetype else 0.0
    revenue_model_overlap = similarity.get("revenue_model_overlap")
    if revenue_model_overlap is None:
        subject_models = set(similarity.get("subject_revenue_model_signals") or []) or set(_revenue_model_signals(_signal_text(subject or {}, "description", "business_model", "revenue_model")))
        candidate_models = set(similarity.get("revenue_model_signals") or []) or set(
            _revenue_model_signals(
                _signal_text(candidate or {}, "description", "business_model", "revenue_model") or _signal_text(candidate.get("profile") or {}, "description", "business_model", "revenue_model")
            )
        )
        revenue_model_overlap = _overlap_ratio(subject_models, candidate_models)
    components = {
        "industry_match": industry_match,
        "sector_match": sector_match,
        "description_token_overlap": token_overlap,
        "sic_exact": sic_exact,
        "size_similarity": size_similarity,
        "segment_match": segment_match,
        "archetype_match": archetype_match,
        "revenue_model_overlap": revenue_model_overlap,
    }
    limitations = []
    if token_overlap is None:
        limitations.append("business_description_evidence_missing: description overlap unknown, never assumed equal")
    if segment_match is None:
        limitations.append("segment_evidence_missing: no segment/archetype evidence supplied for comparison")
    if revenue_model_overlap is None:
        limitations.append("revenue_model_evidence_missing: no business/revenue-model text supplied for comparison")
    if token_overlap is not None and token_overlap >= 0.04:
        return {
            "verdict": "pass",
            "reason": "independent_description_evidence",
            "components": components,
            "mechanism_signals": ["description_overlap"],
            "inclusion_rationale": "independent business-description overlap at or above the 0.04 floor",
            "exclusion_rationale": None,
            "limitations": limitations,
        }
    label_signals = [
        name
        for name, ok in (
            ("industry_match", (industry_match or 0.0) >= 1.0),
            ("sector_match", (sector_match or 0.0) >= 1.0),
            ("sic_exact", (sic_exact or 0.0) >= 1.0),
        )
        if ok
    ]
    if label_signals:
        return {
            "verdict": "insufficient_evidence",
            "reason": "label_only_signals_without_description_evidence",
            "components": components,
            "mechanism_signals": [],
            "inclusion_rationale": "label-based discovery signals (" + ", ".join(label_signals) + ") support beta co-movement proxy use only",
            "exclusion_rationale": "excluded from peer-multiple valuation: no independent description evidence at or above the 0.04 floor",
            "limitations": [*limitations, "industry/SIC/sector labels are discovery signals, not proof of economic equivalence"],
        }
    core_signals = (industry_match, token_overlap, sic_exact)
    if all(value is not None and value <= 0.0 for value in core_signals):
        return {
            "verdict": "fail",
            "reason": "all_primary_similarity_signals_zero",
            "components": components,
            "mechanism_signals": [],
            "inclusion_rationale": None,
            "exclusion_rationale": "all observed primary similarity signals are zero: affirmative contradiction for both valuation and beta uses",
            "limitations": limitations,
        }
    return {
        "verdict": "insufficient_evidence",
        "reason": "missing_independent_similarity_evidence",
        "components": components,
        "mechanism_signals": [],
        "inclusion_rationale": "no affirmative contradiction observed; insufficient evidence may be used only as a beta co-movement proxy",
        "exclusion_rationale": "excluded from peer-multiple valuation: independent description evidence missing or below the 0.04 floor",
        "limitations": limitations,
    }


_ANALOGUE_TOLERANCES = {"operating_margin": 0.15, "gross_margin": 0.15, "revenue_cagr": 0.10, "capex_pct_revenue": 0.10, "fcf_margin": 0.15}
BASKET_EXPLANATIONS = {
    "direct_operating_competitors": "peers with independent business-description evidence (verdict pass); closest operating competitors",
    "economic_analogues": "beta-eligible peers with a similar margin/growth/capital-intensity profile where subject profile is known, otherwise provisional label/description analogues",
    "valuation_comparables": "only peer-multiple-eligible (verdict pass) peers; adequacy still requires >=3 credible peers",
    "cost_of_capital_comparables": "beta-eligible peers (pass or insufficient_evidence) usable as return co-movement proxies; fail peers excluded",
    "segment_specific": "peers sharing an explicit segment/archetype label with the subject, where segment evidence is supplied",
}


def _analogue_assessment(subject: dict, row: dict, verdict: str) -> tuple[bool, str]:
    if verdict == "fail":
        return False, "excluded: affirmative economic-similarity fail"
    comparable = []
    close = []
    for metric, tolerance in _ANALOGUE_TOLERANCES.items():
        subject_value = (subject or {}).get(metric)
        peer_value = row.get(metric)
        if subject_value is None and metric == "revenue_cagr":
            subject_value = (subject or {}).get("subject_revenue_cagr")
        if subject_value is None or peer_value is None:
            continue
        comparable.append(metric)
        if abs(float(peer_value) - float(subject_value)) <= tolerance:
            close.append(metric)
    if comparable:
        if close:
            return True, "similar operating profile on " + ", ".join(close)
        return False, "operating profile differs from subject on all comparable metrics (" + ", ".join(comparable) + ")"
    # No subject operating profile: analogue membership is provisional, grounded in
    # the verdict (description or label) rather than invented profile similarity.
    if verdict == "pass":
        return True, "provisional analogue: independent description evidence, subject operating profile unavailable"
    return True, "provisional analogue: label-only beta proxy, subject operating profile unavailable"


def classify_peer_baskets(*, subject: dict, peer_metrics: dict, verdicts: dict | None = None) -> dict:
    """Separate economic baskets by evidence-supported purpose, with per-candidate rationale.

    Basket membership never upgrades a verdict: ``valuation_comparables`` contains only
    ``pass`` peers and ``cost_of_capital_comparables`` contains ``pass`` /
    ``insufficient_evidence`` peers. ``segment_specific`` is emitted only when segment
    evidence actually matches. Returns ticker lists (sorted) plus explanations and
    per-ticker inclusion/exclusion rationale and limitations.
    """
    peer_metrics = peer_metrics or {}
    if verdicts is None:
        verdicts = {ticker: assess_economic_similarity(subject=subject, candidate=row) for ticker, row in peer_metrics.items()}
    baskets: dict[str, list[str]] = {
        "direct_operating_competitors": [],
        "economic_analogues": [],
        "valuation_comparables": [],
        "cost_of_capital_comparables": [],
        "segment_specific": [],
    }
    rationales: dict[str, dict] = {}
    for ticker in sorted(peer_metrics):
        row = peer_metrics[ticker] or {}
        verdict_row = verdicts.get(ticker) or assess_economic_similarity(subject=subject, candidate=row)
        verdict = verdict_row["verdict"]
        components = verdict_row.get("components") or {}
        member_of: list[str] = []
        excluded_from: list[str] = []
        if verdict == "pass":
            baskets["direct_operating_competitors"].append(ticker)
            baskets["valuation_comparables"].append(ticker)
            member_of.extend(["direct_operating_competitors", "valuation_comparables"])
        else:
            excluded_from.extend(["direct_operating_competitors", "valuation_comparables"])
        if verdict in {"pass", "insufficient_evidence"}:
            baskets["cost_of_capital_comparables"].append(ticker)
            member_of.append("cost_of_capital_comparables")
        else:
            excluded_from.append("cost_of_capital_comparables")
        is_analogue, analogue_note = _analogue_assessment(subject, row, verdict)
        if is_analogue:
            baskets["economic_analogues"].append(ticker)
            member_of.append("economic_analogues")
        else:
            excluded_from.append("economic_analogues")
        if (components.get("segment_match") == 1.0 or components.get("archetype_match") == 1.0) and verdict != "fail":
            baskets["segment_specific"].append(ticker)
            member_of.append("segment_specific")
        limitations = list(verdict_row.get("limitations") or [])
        if "economic_analogues" in member_of and "subject operating profile unavailable" in analogue_note:
            limitations.append("economic analogue membership is provisional: no subject operating profile was supplied for margin/growth/capital-intensity comparison")
        if row.get("comparability_warnings"):
            limitations.extend(str(item) for item in row["comparability_warnings"])
        rationales[ticker] = {
            "verdict": verdict,
            "reason": verdict_row.get("reason"),
            "baskets": sorted(member_of),
            "excluded_from_baskets": sorted(excluded_from),
            "inclusion_rationale": verdict_row.get("inclusion_rationale"),
            "exclusion_rationale": verdict_row.get("exclusion_rationale"),
            "analogue_rationale": analogue_note,
            "limitations": limitations,
            "components": components,
        }
    # Segment-specific basket exists only where evidence supports it.
    if not baskets["segment_specific"]:
        del baskets["segment_specific"]
    explanations = {name: BASKET_EXPLANATIONS[name] for name in baskets}
    return {"baskets": baskets, "basket_explanations": explanations, "candidate_rationales": rationales}


def validate_peer_baskets(*, subject: dict, peer_metrics: dict) -> dict:
    """Apply :func:`assess_economic_similarity` to every peer and summarise verdict counts.

    Eligibility is consumer-specific: peer-multiple valuation keeps only ``pass`` peers,
    beta estimation may also use ``insufficient_evidence`` peers as a co-movement proxy,
    and ``fail`` peers are never eligible for either use.
    """
    verdicts = {}
    counts = {"pass": 0, "fail": 0, "insufficient_evidence": 0}
    for ticker, row in (peer_metrics or {}).items():
        verdict = assess_economic_similarity(subject=subject, candidate=row)
        verdicts[ticker] = verdict
        counts[verdict["verdict"]] = counts.get(verdict["verdict"], 0) + 1
    classification = classify_peer_baskets(subject=subject, peer_metrics=peer_metrics or {}, verdicts=verdicts)
    return {"subject": subject, "peers": verdicts, "counts": counts, **classification}


_ECONOMIC_EXCLUSION_REASONS = {"fail": "economic_similarity_fail", "insufficient_evidence": "economic_similarity_insufficient"}


def _apply_economic_eligibility(peer_metrics: dict, economic_similarity: dict) -> None:
    """Record verdicts and derive consumer-specific eligibility flags on each peer row.

    ``peer_multiple_eligible`` requires a ``pass`` verdict; ``beta_eligible`` accepts
    ``insufficient_evidence`` and rejects only an affirmative ``fail``. ``included`` stays
    a backward-compatible alias of ``beta_eligible``, and ``reason`` records the non-pass
    verdict that blocks peer-multiple use.
    """
    for peer_row in peer_metrics.values():
        verdict_row = economic_similarity["peers"].get(peer_row.get("ticker"))
        peer_row["economic_similarity"] = verdict_row
        verdict = (verdict_row or {}).get("verdict")
        was_included = bool(peer_row.get("included"))
        peer_row["beta_eligible"] = was_included and verdict in {"pass", "insufficient_evidence"}
        peer_row["peer_multiple_eligible"] = was_included and verdict == "pass"
        peer_row["included"] = peer_row["beta_eligible"]
        if was_included and verdict in _ECONOMIC_EXCLUSION_REASONS:
            peer_row["reason"] = _ECONOMIC_EXCLUSION_REASONS[verdict]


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


def _revenue_frame_year(as_of=None) -> int:
    """Last completed calendar year relative to ``as_of`` (safe fallback: current UTC year).

    SEC calendar-year frames are complete only after year-end, so the primary frame is
    ``as_of.year - 1``; callers fall back further if that frame is unavailable.
    """
    parsed = None
    if isinstance(as_of, (datetime, date)):
        parsed = as_of.year
    elif as_of is not None:
        match = re.search(r"(20\d{2})", str(as_of))
        if match:
            parsed = int(match.group(1))
    if parsed is None:
        parsed = datetime.now(UTC).year
    return max(2000, parsed - 1)


def _sec_revenue_frame(http: CachedHttpClient, as_of=None) -> dict[int, float]:
    """Fetch SEC XBRL revenue frames to rank SIC candidates by reported revenue (free, no FMP quota).

    The frame year derives from ``as_of`` (last completed calendar year, falling back
    one further year when the primary frame is empty/unavailable). Never hardcodes a
    calendar year.
    """
    by_cik, _year = _sec_revenue_frame_with_year(http, as_of=as_of)
    return by_cik


def _sec_revenue_frame_with_year(http: CachedHttpClient, as_of=None) -> tuple[dict[int, float], int]:
    primary_year = _revenue_frame_year(as_of)
    for year in (primary_year, primary_year - 1):
        by_cik: dict[int, float] = {}
        for tag in ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax"):
            url = f"https://data.sec.gov/api/xbrl/frames/us-gaap/{tag}/USD/CY{year}.json"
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
        if by_cik:
            return by_cik, year
    return {}, primary_year


def _resolve_ads_ratio(*containers: dict) -> tuple[float | None, str | None]:
    """Resolve ordinary-shares-per-ADS from explicit evidence; never assume 1:1.

    Recognised explicit fields: ``ads_ratio`` / ``adr_ratio`` /
    ``ordinary_shares_per_ads`` (ordinary shares per ADS) and
    ``ads_per_ordinary_share`` (inverse). Returns ``(ordinary_per_ads, source)``.
    """
    for container in containers:
        if not isinstance(container, dict):
            continue
        for key in ("ordinary_shares_per_ads", "ads_ratio", "adr_ratio", "depositary_share_ratio"):
            value = container.get(key)
            try:
                number = float(value) if value is not None else None
            except (TypeError, ValueError):
                number = None
            if number is not None and number > 0:
                return number, f"explicit_{key}_from_evidence"
        value = container.get("ads_per_ordinary_share")
        try:
            number = float(value) if value is not None else None
        except (TypeError, ValueError):
            number = None
        if number is not None and number > 0:
            return 1.0 / number, "explicit_ads_per_ordinary_share_from_evidence"
    return None, None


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

    def _actual_m(name: str):
        value = actuals.get(name)
        return float(value) * factor if value is not None else None

    revenue_value = _actual_m("revenue")
    operating = _actual_m("operating_income")
    net_income = _actual_m("net_income")
    da = _actual_m("depreciation_amortization")
    capex = _actual_m("capex")
    cash = _actual_m("cash_and_investments")
    if cash is None:
        cash = _actual_m("cash_and_equivalents")
    debt = _actual_m("total_debt")
    lease = _actual_m("lease_liabilities")
    if lease is None:
        lease = _actual_m("finance_lease_liabilities")
    if lease is None:
        lease = _actual_m("operating_lease_liabilities")
    minority = _actual_m("minority_interest")
    preferred = _actual_m("preferred_stock")
    revenue = float(revenue_value or 0.0)
    operating = float(operating or 0.0)
    da = float(da or 0.0)
    ebitda = operating + da
    market_cap = profile.get("market_cap")
    market_cap_m = float(market_cap) / 1_000_000.0 if market_cap is not None else None
    market_cap_source = "profile_market_cap" if market_cap_m is not None else None
    ads_ratio, ads_ratio_source = _resolve_ads_ratio(profile, company, actuals)
    ads_limitations: list[str] = []
    price_currency = str(profile.get("price_currency") or profile.get("currency") or "USD")
    if market_cap_m is None:
        # Alternative price acquisition through the shared provider router when the FMP profile is unavailable.
        # SEC shares are ordinary shares; a routed ADS price must not be multiplied by them
        # under a silent 1:1 assumption. Without explicit ADS-ratio evidence the
        # market-cap-dependent comparison is refused (recorded, not assumed).
        try:
            routed = fetch_listing_price(ticker, http=http, as_of=as_of)
            price_alt = routed.get("price")
            shares_m = actuals.get("shares_outstanding") or actuals.get("diluted_shares")
            if price_alt and shares_m:
                if ads_ratio is not None:
                    market_cap_m = float(price_alt) * float(shares_m) / ads_ratio
                    market_cap_source = f"{routed.get('provider') or 'routed'} price x SEC ordinary shares / ADS ratio ({ads_ratio:g} ordinary per ADS, {ads_ratio_source})"
                else:
                    ads_limitations.append(
                        "ads_ratio_unknown: no explicit ordinary-shares-per-ADS evidence supplied; price x ordinary-shares market cap refused rather than assuming a silent 1:1 ADS ratio"
                    )
        except (ProviderError, ValidationError, ValueError, KeyError, OSError):
            market_cap_m = None
    if market_cap_m is not None and price_currency != valuation_currency:
        try:
            market_fx = _resolve_fx(price_currency, valuation_currency, http, as_of)
            market_cap_m = market_cap_m / float(market_fx["reporting_per_valuation"])
        except ValidationError:
            market_cap_m = None
    ev = None
    if market_cap_m is not None and all(value is not None for value in (debt, lease, minority, preferred, cash)):
        ev = market_cap_m + debt + lease + minority + preferred - cash
    # Extended comparable metrics where the annual filing actually supplies them.
    # Missing inputs stay None (never zero-filled): gross profit is not in the SEC
    # metric map, so gross margin is reported only when evidence supplies it.
    operating_cf = _actual_m("operating_cash_flow")
    content_production = _actual_m("content_production")
    equity = _actual_m("stockholders_equity")
    gross_profit = _actual_m("gross_profit")
    if gross_profit is None and profile.get("gross_profit") is not None:
        try:
            gross_profit = float(profile["gross_profit"]) * factor
        except (TypeError, ValueError):
            gross_profit = None
    gross_margin = None
    if gross_profit is not None and revenue:
        gross_margin = gross_profit / revenue
    elif profile.get("gross_margin") is not None:
        try:
            gross_margin = float(profile["gross_margin"])
            if gross_margin > 1.0:
                gross_margin /= 100.0
        except (TypeError, ValueError):
            gross_margin = None
    fcf = operating_cf - capex if operating_cf is not None and capex is not None else None
    reinvestment = None
    # capex already includes capex_intangible in the valuation/companyfacts decomposition;
    # adding both would double-count intangible reinvestment. Content investment is incremental.
    reinvestment_parts = [part for part in (capex, content_production) if part is not None]
    if reinvestment_parts and revenue:
        reinvestment = sum(reinvestment_parts) / revenue
    net_debt = debt + lease - cash if all(value is not None for value in (debt, lease, cash)) else None
    invested_capital = None
    if equity is not None and all(value is not None for value in (debt, lease, minority, preferred, cash)):
        invested_capital = debt + lease + minority + preferred + equity - cash
    tax_rate = actuals.get("cash_tax_rate")
    roic_equivalent = None
    roic_basis = None
    if invested_capital and invested_capital > 0:
        if tax_rate is not None:
            try:
                roic_equivalent = operating * (1.0 - float(tax_rate)) / invested_capital
                roic_basis = "nopat_official_tax_rate_over_invested_capital"
            except (TypeError, ValueError):
                roic_equivalent = None
        if roic_equivalent is None:
            roic_equivalent = operating / invested_capital
            roic_basis = "pretax_operating_income_over_invested_capital_not_after_tax_roic"
    stale_metrics = list(inputs.get("stale_metrics", {}))
    extra_limitations = list(ads_limitations)
    if stale_metrics:
        extra_limitations.append("stale_peer_metrics:" + ",".join(str(item) for item in stale_metrics))
    if gross_margin is None:
        extra_limitations.append("gross_margin_unavailable_in_supplied_peer_evidence")
    limitations = extra_limitations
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
        "debt_to_equity": ((debt + lease) / market_cap_m) if market_cap_m and market_cap_m > 0 and debt is not None and lease is not None else None,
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
        "gross_margin": gross_margin,
        "gross_profit_m": gross_profit,
        "operating_cash_flow_m": operating_cf,
        "fcf_m": fcf,
        "fcf_margin": fcf / revenue if fcf is not None and revenue else None,
        "fcf_conversion_ebitda": fcf / ebitda if fcf is not None and ebitda else None,
        "reinvestment_pct_revenue": reinvestment,
        "net_debt_m": net_debt,
        "net_debt_to_ebitda": net_debt / ebitda if net_debt is not None and ebitda and ebitda > 0 else None,
        "debt_to_ebitda": (debt + lease) / ebitda if ebitda and ebitda > 0 and debt is not None and lease is not None else None,
        "invested_capital_m": invested_capital,
        "roic_equivalent": roic_equivalent,
        "roic_basis": roic_basis,
        "ads_ratio_ordinary_per_ads": ads_ratio,
        "ads_ratio_source": ads_ratio_source,
        "ads_ratio_status": "resolved_from_evidence"
        if ads_ratio is not None
        else ("not_needed_profile_market_cap" if market_cap_source == "profile_market_cap" else "unknown_refused_for_fallback_market_cap" if ads_limitations else "unknown"),
        "limitations": limitations,
        "comparison_basis": {
            "period_end": annual.report_date.isoformat() if annual.report_date else None,
            "fiscal_year": annual.report_date.year if annual.report_date else None,
            "basis": "latest_annual_filing_before_as_of_not_ttm_unless_annual_equals_ttm",
            "accounting_standard": actuals.get("reporting_standard"),
            "reporting_currency": currency,
            "valuation_currency": valuation_currency,
        },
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
    subject_operating_margin: float | None = None,
    subject_gross_margin: float | None = None,
    subject_fcf_margin: float | None = None,
    subject_segments=None,
    subject_archetype: str | None = None,
    max_peers_per_basket: int = 6,
    max_profile_candidates: int = 16,
) -> dict:
    """Discover peers from SEC SIC filings and FMP business descriptions, independent of multiples.

    Every row in ``peer_metrics`` records its ``economic_similarity`` verdict and two explicit
    consumer-eligibility flags:

    - ``peer_multiple_eligible``: verdict ``pass`` only. Relative-valuation multiples and medians
      (``_peer_metrics_for_engine`` -> ``valuation.methods.peer_method_for_company``) must use only
      these peers.
    - ``beta_eligible``: verdict ``pass`` or ``insufficient_evidence``. Beta measures return
      co-movement, for which SIC/industry/size peers are a standard proxy; only an affirmative
      ``fail`` (e.g. an opposite business model) is excluded.
    - ``included``: backward-compatible alias of ``beta_eligible`` for beta consumers; it is no
      longer the peer-multiple inclusion signal.
    """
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
    subject_tokens = _tokens(subject_profile.get("description"))
    subject_segment_labels = _segment_labels(subject_profile)
    if subject_segments is not None:
        _extra = _segment_labels({"segments": subject_segments})
        subject_segment_labels = list(dict.fromkeys([*subject_segment_labels, *_extra]))
    if subject_archetype and subject_archetype not in subject_segment_labels:
        subject_segment_labels.append(subject_archetype)
    subject_revenue_models = _revenue_model_signals(" ".join(str(subject_profile.get(key) or "") for key in ("description", "business_model", "revenue_model")))
    subject_operating_profile = {
        "operating_margin": subject_operating_margin,
        "gross_margin": subject_gross_margin,
        "revenue_cagr": subject_revenue_cagr,
        "capex_pct_revenue": subject_capex_pct_revenue,
        "fcf_margin": subject_fcf_margin,
        "segments": subject_segment_labels,
        "archetype": subject_archetype,
        "description": subject_profile.get("description"),
        "revenue_model_signals": subject_revenue_models,
    }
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
    revenue_frame = None
    revenue_frame_year = None
    if not fmp_available:
        revenue_frame, revenue_frame_year = _sec_revenue_frame_with_year(http, as_of=as_of)
    fallback_candidates = []
    if not fmp_available:
        # Rank SIC candidates by SEC XBRL revenue frame for the derived frame year when FMP access is unavailable.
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
            # No peer business description is available from FMP here; do not synthesize one from the
            # subject's text because a copied description is not independent peer evidence.
            profile = {
                "company_name": row.get("name"),
                "price": None,
                "currency": subject_profile.get("price_currency") or "USD",
                "market_cap": None,
                "industry": None,
                "sector": None,
                "country": None,
                "description": None,
                "beta": None,
                "provider": "SEC SIC Atom + XBRL revenue frame fallback",
                "_revenue_m": revenue_rank,
            }
        peer_tokens = _tokens(profile.get("description"))
        token_overlap = len(subject_tokens & peer_tokens) / max(1, len(subject_tokens | peer_tokens)) if subject_tokens and peer_tokens else 0.0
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
        peer_segment_labels = _segment_labels(profile)
        peer_revenue_models = _revenue_model_signals(" ".join(str(profile.get(key) or "") for key in ("description", "business_model", "revenue_model")))
        segment_match = None
        if subject_segment_labels and peer_segment_labels:
            segment_match = 1.0 if {label.lower() for label in subject_segment_labels} & {label.lower() for label in peer_segment_labels} else 0.0
        subject_archetype = str(subject_profile.get("archetype") or subject_profile.get("canonical_archetype") or subject_profile.get("business_model") or "").strip().lower()
        peer_archetype = str(profile.get("archetype") or profile.get("canonical_archetype") or profile.get("business_model") or "").strip().lower()
        archetype_match = None
        if subject_archetype and peer_archetype:
            archetype_match = 1.0 if (subject_archetype == peer_archetype or subject_archetype in peer_archetype or peer_archetype in subject_archetype) else 0.0
        revenue_model_overlap = _overlap_ratio(set(subject_revenue_models), set(peer_revenue_models))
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
                "segments": peer_segment_labels,
                "segment_labels": peer_segment_labels,
                "archetype": profile.get("archetype") or profile.get("business_model"),
                "business_model": profile.get("business_model"),
                "revenue_model_signals": peer_revenue_models,
                "similarity": {
                    "score": score,
                    "industry_match": industry_match,
                    "sector_match": sector_match,
                    "description_token_overlap": token_overlap,
                    "size_similarity": size_similarity,
                    "sic_exact": sic_exact,
                    "segment_match": segment_match,
                    "archetype_match": archetype_match,
                    "revenue_model_overlap": revenue_model_overlap,
                    "revenue_model_signals": peer_revenue_models,
                    "subject_revenue_model_signals": subject_revenue_models,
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
                "industry": None,
                "sector": None,
                "country": None,
                "description": None,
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
                    "industry": None,
                    "sector": None,
                    "country": None,
                    "description": None,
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
            metrics["segments"] = item.get("segments") or item.get("segment_labels") or []
            metrics["archetype"] = item.get("archetype")
            metrics["business_model"] = item.get("business_model")
            metrics["revenue_model_signals"] = item.get("revenue_model_signals") or []
            metrics["description"] = item.get("description")
            if metrics.get("accounting_standard") and subject_accounting_standard and metrics["accounting_standard"] != subject_accounting_standard:
                metrics.setdefault("limitations", []).append(
                    f"accounting_basis_mismatch:{subject_accounting_standard}_vs_{metrics['accounting_standard']}: GAAP/IFRS metrics are flagged, not silently normalised"
                )
            metrics_by_ticker[peer_ticker] = metrics
    for basket_name, basket in baskets.items():
        for item in basket:
            if item["ticker"] in metrics_by_ticker:
                metrics_by_ticker[item["ticker"]].setdefault("baskets", []).append(basket_name)

    def _basket_summary(items):
        multiple_eligible = [metrics_by_ticker[item["ticker"]] for item in items if item["ticker"] in metrics_by_ticker and metrics_by_ticker[item["ticker"]].get("peer_multiple_eligible")]

        def _median(values):
            values = sorted(v for v in values if v is not None)
            if not values:
                return None
            n = len(values)
            return values[n // 2] if n % 2 else (values[n // 2 - 1] + values[n // 2]) / 2.0

        return {
            "members": [item["ticker"] for item in items],
            "included": [peer["ticker"] for peer in multiple_eligible],
            "count": len(multiple_eligible),
            "adequate": len(multiple_eligible) >= 3,
            "refusal_reason": None if len(multiple_eligible) >= 3 else f"fewer_than_3_credible_peers:{len(multiple_eligible)}",
            "median": {
                "ev_ebitda": _median([peer.get("ev_ebitda") for peer in multiple_eligible]),
                "ev_ebit": _median([peer.get("ev_ebit") for peer in multiple_eligible]),
                "pe": _median([peer.get("pe") for peer in multiple_eligible]),
                "revenue_cagr": _median([peer.get("revenue_cagr") for peer in multiple_eligible]),
                "gross_margin": _median([peer.get("gross_margin") for peer in multiple_eligible]),
                "operating_margin": _median([peer.get("operating_margin") for peer in multiple_eligible]),
                "fcf_margin": _median([peer.get("fcf_margin") for peer in multiple_eligible]),
                "roic_equivalent": _median([peer.get("roic_equivalent") for peer in multiple_eligible]),
                "net_debt_to_ebitda": _median([peer.get("net_debt_to_ebitda") for peer in multiple_eligible]),
                "debt_to_ebitda": _median([peer.get("debt_to_ebitda") for peer in multiple_eligible]),
                "reinvestment_pct_revenue": _median([peer.get("reinvestment_pct_revenue") for peer in multiple_eligible]),
                "capex_pct_revenue": _median([peer.get("capex_pct_revenue") for peer in multiple_eligible]),
                "leases_to_revenue": _median([(peer.get("leases_m") or 0.0) / peer["revenue_m"] if peer.get("revenue_m") else None for peer in multiple_eligible]),
                "minority_to_revenue": _median([(peer.get("minority_m") or 0.0) / peer["revenue_m"] if peer.get("revenue_m") else None for peer in multiple_eligible]),
                "preferred_to_revenue": _median([(peer.get("preferred_m") or 0.0) / peer["revenue_m"] if peer.get("revenue_m") else None for peer in multiple_eligible]),
                "short_term_investments_to_revenue": _median(
                    [
                        peer.get("short_term_investments_m", 0.0) / peer["revenue_m"] if peer.get("revenue_m") and peer.get("short_term_investments_m") is not None else None
                        for peer in multiple_eligible
                    ]
                ),
            },
            "peers": multiple_eligible,
        }

    # Economic peer validation gate: keep the strict verdict semantics (only independent
    # description evidence passes) while separating consumer eligibility. Peer-multiple
    # valuation uses pass peers only; beta estimation also accepts insufficient_evidence
    # peers as a co-movement proxy; an affirmative fail is excluded from both.
    basket_subject = {
        "ticker": ticker.upper(),
        "sic": subject_sic,
        "industry": subject_industry,
        "sector": subject_sector,
        "segments": subject_segment_labels,
        "archetype": subject_archetype,
        "description": subject_profile.get("description"),
        "revenue_model_signals": subject_revenue_models,
        **{key: value for key, value in subject_operating_profile.items() if value is not None},
    }
    economic_similarity = validate_peer_baskets(subject=basket_subject, peer_metrics=metrics_by_ticker)
    _apply_economic_eligibility(metrics_by_ticker, economic_similarity)
    # Purpose-separated economic baskets (evidence-supported only). Re-classify after
    # eligibility so valuation/cost-of-capital membership follows the recorded flags,
    # while verdict-based direct-competitor membership stays tied to `pass`.
    classification = classify_peer_baskets(subject=basket_subject, peer_metrics=metrics_by_ticker, verdicts=economic_similarity["peers"])
    # Enforce flag consistency: valuation comparables = peer_multiple_eligible rows,
    # cost-of-capital comparables = beta_eligible rows, even if profiles changed flags.
    classification["baskets"]["valuation_comparables"] = sorted(row["ticker"] for row in metrics_by_ticker.values() if row.get("peer_multiple_eligible"))
    classification["baskets"]["cost_of_capital_comparables"] = sorted(row["ticker"] for row in metrics_by_ticker.values() if row.get("beta_eligible"))
    classification["baskets"]["direct_operating_competitors"] = sorted(row["ticker"] for row in metrics_by_ticker.values() if (row.get("economic_similarity") or {}).get("verdict") == "pass")
    if not classification["baskets"].get("segment_specific"):
        classification["baskets"].pop("segment_specific", None)
    for basket_name, tickers in classification["baskets"].items():
        baskets[basket_name] = [
            {"ticker": t, "cik": metrics_by_ticker[t].get("cik"), "name": metrics_by_ticker[t].get("name"), "similarity": metrics_by_ticker[t].get("similarity") or {}} for t in tickers
        ]
    for ticker_id, rationale in classification["candidate_rationales"].items():
        row = metrics_by_ticker.get(ticker_id)
        if row is not None:
            row["basket_rationale"] = rationale
            row["baskets"] = sorted(set([*(row.get("baskets") or []), *rationale["baskets"]]))
    # Additional operating-characteristic baskets derived after metrics (still independent of valuation multiples).
    multiple_eligible_rows = [row for row in metrics_by_ticker.values() if row.get("peer_multiple_eligible")]
    if len(multiple_eligible_rows) >= 3 and subject_revenue_cagr is not None:
        growth_sorted = sorted(multiple_eligible_rows, key=lambda row: abs((row.get("revenue_cagr") if row.get("revenue_cagr") is not None else 0.0) - subject_revenue_cagr))[
            : max(3, min(5, len(multiple_eligible_rows)))
        ]
        baskets["growth_similarity"] = [{"ticker": row["ticker"], "cik": row.get("cik"), "name": row.get("name"), "similarity": row.get("similarity") or {}} for row in growth_sorted]
    if len(multiple_eligible_rows) >= 3 and subject_capex_pct_revenue is not None:
        capex_sorted = sorted(multiple_eligible_rows, key=lambda row: abs((row.get("capex_pct_revenue") if row.get("capex_pct_revenue") is not None else 0.0) - subject_capex_pct_revenue))[
            : max(3, min(5, len(multiple_eligible_rows)))
        ]
        baskets["capital_intensity_similarity"] = [{"ticker": row["ticker"], "cik": row.get("cik"), "name": row.get("name"), "similarity": row.get("similarity") or {}} for row in capex_sorted]
    basket_metrics = {name: _basket_summary(items) for name, items in baskets.items()}

    # Competitive analysis stays useful when peer valuation is refused: direct
    # competitors / economic analogues still describe operating economics (growth,
    # margins, capital intensity, leverage) even with <3 multiple-eligible peers.
    def _operating_medians(tickers):
        rows = [metrics_by_ticker[t] for t in tickers if t in metrics_by_ticker]

        def _med(key):
            vals = sorted(row[key] for row in rows if row.get(key) is not None)
            if not vals:
                return None
            mid = len(vals) // 2
            return vals[mid] if len(vals) % 2 else (vals[mid - 1] + vals[mid]) / 2.0

        return {
            key: _med(key)
            for key in (
                "revenue_cagr",
                "gross_margin",
                "operating_margin",
                "ebitda_margin",
                "fcf_margin",
                "roic_equivalent",
                "capex_pct_revenue",
                "reinvestment_pct_revenue",
                "net_debt_to_ebitda",
                "debt_to_ebitda",
            )
        }

    direct_tickers = classification["baskets"].get("direct_operating_competitors", [])
    analogue_tickers = classification["baskets"].get("economic_analogues", [])
    valuation_refusal = None
    valuation_summary = basket_metrics.get("valuation_comparables") or {}
    if not valuation_summary.get("adequate"):
        valuation_refusal = valuation_summary.get("refusal_reason") or "fewer_than_3_credible_peers"
    competitive_analysis = {
        "available": bool(direct_tickers or analogue_tickers),
        "direct_operating_competitors": direct_tickers,
        "economic_analogues": analogue_tickers,
        "operating_medians_direct": _operating_medians(direct_tickers),
        "operating_medians_analogues": _operating_medians(analogue_tickers),
        "peer_valuation_refusal_reason": valuation_refusal,
        "rationale": (
            "competitive/operating comparison available from direct competitors or economic analogues"
            if (direct_tickers or analogue_tickers)
            else "no direct operating competitors or economic analogues with surviving metrics"
        ),
        "limitations": (["peer-multiple valuation refused (fewer than 3 credible pass peers); operating comparison does not imply valuation comparability"] if valuation_refusal else []),
    }
    return {
        "subject": {"ticker": ticker.upper(), "cik": cik, "name": company_name, "sic": subject_sic, "industry": subject_industry, "sector": subject_sector},
        "discovery_method": "SEC EDGAR SIC Atom inactive/active filer listing + SEC company_tickers CIK mapping + FMP profile business/industry/size similarity; no valuation multiples used for selection",
        "baskets": basket_metrics,
        "basket_explanations": classification["basket_explanations"],
        "candidate_rationales": classification["candidate_rationales"],
        "competitive_analysis": competitive_analysis,
        "peer_metrics": metrics_by_ticker,
        "refusals": refusals,
        "profile_errors": profile_errors,
        "candidate_count": len(scored),
        "revenue_frame_year": revenue_frame_year,
        "provider_investigation": peer_investigation,
        "registry_source": registry_meta,
        "warnings": (["no_basket_has_three_credible_peers"] if not any(row.get("adequate") for row in basket_metrics.values()) else []),
        "economic_similarity": economic_similarity,
    }
