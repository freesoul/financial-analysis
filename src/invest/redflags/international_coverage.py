"""Milestone 7.2F — convert potential coverage into actual coverage (issuer-by-issuer).

This module ties the identifier chain (:mod:`invest.redflags.issuer_resolution`) to the real
portfolio's research-eligible issuers and validates the **potential** estimate (53/55 SEC-reachable)
issuer by issuer. It distinguishes, per issuer, the *coverage funnel* stages:

1. ``identified``        — a verified issuer/ticker was resolved;
2. ``sec_reachable``     — a confirmed SEC filer (CIK) with 10-K/20-F availability to acquire;
3. ``statements_available`` — SEC companyfacts/submissions actually returned statements;
4. ``statements_normalized`` — statements mapped to the normalized model;
5. ``diagnostics_executed`` — deterministic financial diagnostics ran;
6. ``governance_available`` — governance filing evidence was acquired;
7. ``full_analysis``     — the unified company analysis completed.

Identification is never equated with completed research: each stage is measured independently and
reported. It is read-only and deterministic (no AI); acquisition is opt-in via ``acquire``.
"""
# pylint: disable=missing-function-docstring, too-many-arguments, too-many-positional-arguments, too-many-locals, too-many-branches, too-many-statements, import-outside-toplevel, line-too-long

from __future__ import annotations

STAGES = (
    "identified",
    "sec_reachable",
    "statements_available",
    "statements_normalized",
    "diagnostics_executed",
    "governance_available",
    "full_analysis",
)


def _source_text(outcome) -> str | None:
    """Return the Finnhub/OpenFIGI description that named the resolved instrument (if any)."""
    if outcome is None:
        return None
    for step in outcome.evidence or []:
        if step.get("description"):
            return step["description"]
    return outcome.name


def _issuer_row(resolved: dict, outcome) -> dict:
    return {
        "source_text": _source_text(outcome),
        "issuer_id": resolved.get("issuer_id"),
        "symbol": resolved.get("ticker") or resolved.get("symbol"),
        "name": resolved.get("name"),
        "nav": round(float(resolved.get("nav") or 0.0), 2),
        "exchange": resolved.get("exchange"),
        "isin": resolved.get("isin"),
        "status": outcome.status if outcome is not None else "not_resolved",
        "ticker": outcome.ticker if outcome is not None else None,
        "cik": outcome.cik if outcome is not None else None,
        "basis": outcome.basis if outcome is not None else None,
        "exchange_resolved": outcome.exchange if outcome is not None else None,
        "identifiers": (outcome.identifiers if outcome is not None else {}) or {},
        "evidence": (outcome.evidence if outcome is not None else []) or [],
    }


#: Known UCITS/ETC/ETP fund names whose Finnhub/German trading description omits the word "ETF".
#: These are fund holdings in the real portfolio that must be classified as funds (look-through),
#: never as non-SEC operating companies. Matched case-insensitively against the resolved source text.
_KNOWN_FUND_HINTS = (
    "overnight rate swap",
    "x eur overnight",
    "ultrashort",
    "treasury bond",
    "treasury tb",
    "physical gold",
    "core physical gold",
    "msci world",
    "msci wrd",
    "sp 500 ucits",
    "sp500 ucit",
    "spdr s p 500",
    "eur gov bd",
    "euro govt bond",
    "gov bd",
    "usd trsy",
    "hitrend",
    "ucits",
    "uetf",
)


def _is_fund_basis(basis: str | None) -> bool:
    """Whether the resolution basis itself declares a fund listing."""
    return bool(basis and "fund" in basis)


def is_fund_holding(basis: str | None, description: str | None, *, known_name: str | None = None, ticker: str | None = None) -> bool:
    """Classify a resolved holding as a fund/ETF/ETC (look-through) rather than a company.

    A ticker registered in the held-funds registry (:data:`invest.portfolio.fund_holdings.HELD_FUNDS`)
    is authoritative (e.g. OM3G whose broker description does not contain a fund keyword).
    """
    from .issuer_resolution import _is_fund_like_name

    if _is_fund_basis(basis):
        return True
    try:
        from ..portfolio.fund_holdings import HELD_FUNDS

        if ticker and str(ticker).split(".")[0].upper() in HELD_FUNDS:
            return True
    except Exception:  # pylint: disable=broad-except
        pass
    text = " ".join(str(x or "").lower() for x in (description, known_name))
    return _is_fund_like_name(text) or any(hint in text for hint in _KNOWN_FUND_HINTS)


def identify_portfolio_issuers(portfolio: dict, *, resolver, positions: list[dict] | None = None) -> dict:
    """Resolve every research-eligible issuer to typed identifiers and an SEC-reachability verdict.

    ``resolver`` is an :class:`IssuerResolutionService`. Issuers already holding a verified mapping
    are served from cache. Returns per-issuer rows plus a NAV-weighted funnel.
    """
    from .portfolio_service import resolve_positions

    resolved = positions if positions is not None else resolve_positions(portfolio)
    eligible = [row for row in resolved if row.get("research_eligible")]
    rows: list[dict] = []
    for issuer in sorted(eligible, key=lambda r: -float(r.get("nav") or 0.0)):
        symbol = issuer.get("ticker") or issuer.get("issuer_id")
        outcome = resolver.resolve(
            key=issuer.get("issuer_id") or symbol,
            symbol=symbol,
            name=issuer.get("name"),
            isin=issuer.get("isin"),
            exchange=issuer.get("exchange"),
        )
        rows.append(_issuer_row(issuer, outcome))

    eligible_nav = round(sum(float(r["nav"]) for r in rows), 2)
    funds = [r for r in rows if is_fund_holding(r["basis"], r.get("source_text"), known_name=r.get("name"), ticker=r.get("symbol"))]
    sec = [r for r in rows if r["cik"]]
    non_sec_equity = [r for r in rows if r["status"] == "resolved" and not r["cik"] and not is_fund_holding(r["basis"], r.get("source_text"), known_name=r.get("name"), ticker=r.get("symbol"))]
    unresolved = [r for r in rows if r["status"] != "resolved"]
    return {
        "as_of": portfolio.get("as_of"),
        "eligible_issuer_count": len(rows),
        "eligible_nav": eligible_nav,
        "rows": rows,
        "funds": funds,
        "sec_reachable": sec,
        "non_sec_equity": non_sec_equity,
        "unresolved": unresolved,
        "summary": {
            "identified": len(rows) - len(unresolved),
            "sec_reachable": len(sec),
            "non_sec_equity": len(non_sec_equity),
            "funds": len(funds),
            "unresolved": len(unresolved),
            "sec_reachable_nav": round(sum(float(r["nav"]) for r in sec), 2),
            "non_sec_equity_nav": round(sum(float(r["nav"]) for r in non_sec_equity), 2),
            "funds_nav": round(sum(float(r["nav"]) for r in funds), 2),
            "unresolved_nav": round(sum(float(r["nav"]) for r in unresolved), 2),
            "sec_reachable_nav_pct": _pct(sum(float(r["nav"]) for r in sec), eligible_nav),
        },
    }


def _pct(value: float, total: float) -> float | None:
    return round(value / total * 100.0, 3) if total else None


def validate_sec_reachability(identified: dict, *, http, as_of=None, max_workers: int = 4) -> dict:
    """Confirm, per SEC-reachable issuer, that filings/companyfacts are actually obtainable.

    Distinguishes: identified → confirmed SEC filer → statements available. A CIK whose SEC
    submissions/companyfacts cannot be fetched (404, transient) is downgraded to
    ``sec_reachable=False`` with the reason recorded rather than assumed reachable.
    """
    from concurrent.futures import ThreadPoolExecutor

    from ..data.sec import SecEdgarClient

    client = SecEdgarClient(http)

    def _probe(row: dict) -> dict:
        result = dict(row)
        cik = row.get("cik")
        if not cik:
            result["sec_reachable"] = False
            result["sec_reachability_reason"] = "not an SEC filer"
            return result
        try:
            submissions, _ = client.fetch_submissions(cik)
        except Exception as exc:  # pylint: disable=broad-except
            result["sec_reachable"] = False
            result["sec_reachability_reason"] = f"submissions fetch failed: {type(exc).__name__}"
            return result
        recent = (submissions.get("filings") or {}).get("recent") or {}
        forms = recent.get("form") or []
        annual_forms = {"10-K", "20-F", "40-F"}
        has_annual = any(form in annual_forms for form in forms)
        result["sec_reachable"] = True
        result["sec_forms_sample"] = sorted({f for f in forms if f in annual_forms or f in {"10-Q", "6-K", "8-K"}})[:8]
        result["annual_report_available"] = has_annual
        result["statements_available"] = bool(has_annual)
        result["sec_company_name"] = submissions.get("name")
        result["reporting_currency_hint"] = "IFRS/20-F" if "20-F" in forms else ("US GAAP/10-K" if "10-K" in forms else "unknown")
        return result

    rows = identified.get("sec_reachable") or []
    with ThreadPoolExecutor(max_workers=max(1, max_workers)) as pool:
        validated = list(pool.map(_probe, rows))
    reachable = [r for r in validated if r.get("sec_reachable")]
    with_statements = [r for r in validated if r.get("statements_available")]
    return {
        "validated_rows": validated,
        "sec_reachable_confirmed": len(reachable),
        "statements_available": len(with_statements),
        "sec_reachable_nav": round(sum(float(r.get("nav") or 0) for r in reachable), 2),
        "statements_available_nav": round(sum(float(r.get("nav") or 0) for r in with_statements), 2),
        "statements_available_nav_pct": _pct(sum(float(r.get("nav") or 0) for r in with_statements), float(identified.get("eligible_nav") or 0)),
    }


def acquire_non_sec_statements(identified: dict, *, http, as_of=None, max_workers: int = 2) -> dict:
    """Attempt ESEF/IFRS acquisition for non-SEC EU/UK issuers (jurisdiction-reusable, free).

    Returns per-issuer ESEF coverage and NAV-weighted totals. Where no structured filing exists
    (e.g. Rheinmetall not ingested into filings.xbrl.org), the issuer is reported unavailable with a
    reason — never fabricated — so the remaining gap is explicit.
    """
    from concurrent.futures import ThreadPoolExecutor

    from ..statements.esef_acquisition import acquire_esef_statements

    rows = identified.get("non_sec_equity") or []

    def _probe(row: dict) -> dict:
        result = dict(row)
        legal_name = row.get("source_text") or row.get("name") or row.get("symbol")
        country = _country_hint(row)
        try:
            acq = acquire_esef_statements(legal_name=legal_name, country=country, as_of=as_of, http=http)
        except Exception as exc:  # pylint: disable=broad-except
            result.update({"esef_source": None, "esef_error": f"{type(exc).__name__}"})
            return result
        result["esef_source"] = acq.get("source")
        result["esef_lei"] = (acq.get("lei") or {}).get("lei")
        result["esef_period_end"] = acq.get("period_end")
        result["esef_coverage"] = acq.get("coverage") or []
        result["esef_gaps"] = acq.get("gaps") or []
        result["esef_available"] = acq.get("source") == "esef_ifrs"
        result["esef_error"] = acq.get("error")
        return result

    with ThreadPoolExecutor(max_workers=max(1, max_workers)) as pool:
        probed = list(pool.map(_probe, rows))
    available = [r for r in probed if r.get("esef_available")]
    return {
        "rows": probed,
        "esef_available": len(available),
        "esef_available_nav": round(sum(float(r.get("nav") or 0) for r in available), 2),
        "esef_attempted": len(probed),
    }


def _country_hint(row: dict) -> str | None:
    exchange = str(row.get("exchange_resolved") or row.get("exchange") or "").upper()
    mapping = {
        "EURONEXT PARIS": "FR",
        "EURONEXT AMSTERDAM": "NL",
        "XETRA": "DE",
        "FRANKFURT": "DE",
        "BORSA ITALIANA": "IT",
        "LONDON STOCK EXCHANGE": "GB",
        "SIX SWISS": "CH",
        "EURONEXT BRUSSELS": "BE",
        "BME MADRID": "ES",
        "OSLO": "NO",
        "NASDAQ STOCKHOLM": "SE",
        "NASDAQ HELSINKI": "FI",
        "NASDAQ COPENHAGEN": "DK",
    }
    return mapping.get(exchange)


def build_coverage_funnel(identified: dict, validation: dict | None = None) -> dict:
    """Assemble the coverage funnel (identified → …) with NAV weights, honestly."""
    eligible_nav = float(identified.get("eligible_nav") or 0)
    summary = identified.get("summary") or {}
    funnel = {
        "eligible_issuers": identified.get("eligible_issuer_count"),
        "eligible_nav": eligible_nav,
        "identified": summary.get("identified"),
        "sec_reachable_potential": summary.get("sec_reachable"),
        "non_sec_equity": summary.get("non_sec_equity"),
        "funds": summary.get("funds"),
        "unresolved": summary.get("unresolved"),
        "non_sec_equity_nav": summary.get("non_sec_equity_nav"),
        "funds_nav": summary.get("funds_nav"),
        "unresolved_nav": summary.get("unresolved_nav"),
    }
    if validation is not None:
        funnel["sec_reachable_confirmed"] = validation.get("sec_reachable_confirmed")
        funnel["statements_available"] = validation.get("statements_available")
        funnel["statements_available_nav"] = validation.get("statements_available_nav")
        funnel["statements_available_nav_pct"] = validation.get("statements_available_nav_pct")
    esef = identified.get("esef")
    if esef is not None:
        funnel["non_sec_esef_available"] = esef.get("esef_available")
        funnel["non_sec_esef_available_nav"] = esef.get("esef_available_nav")
    return funnel


def render_identification_text(identified: dict, validation: dict | None = None) -> str:
    """Render a compact, private identification/coverage summary."""
    s = identified.get("summary") or {}
    lines = [
        f"Research-eligible issuers: {identified.get('eligible_issuer_count')}  (eligible NAV base {identified.get('eligible_nav')})",
        f"  identified:        {s.get('identified')}",
        f"  SEC-reachable:     {s.get('sec_reachable')}  (potential, {s.get('sec_reachable_nav_pct')}% of eligible NAV)",
        f"  non-SEC equity:    {s.get('non_sec_equity')}  (local-filing route)",
        f"  funds/ETF:         {s.get('funds')}  (look-through route)",
        f"  unresolved:        {s.get('unresolved')}",
    ]
    if validation is not None:
        lines.append(f"  SEC confirmed + annual report available: {validation.get('statements_available')} ({validation.get('statements_available_nav_pct')}% of eligible NAV)")
    return "\n".join(lines)
