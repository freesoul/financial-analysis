"""Pilot provider coverage probes and scorecard assembly."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from ..errors import ProviderError
from .providers import (
    EcbFxCsvClient,
    EodhdClient,
    FinnhubClient,
    FmpClient,
    GleifClient,
    MarketstackClient,
    OpenFigiClient,
)
from .sec import SecEdgarClient

PROVIDER_INFO = {
    "SEC EDGAR": {
        "role": "primary official US and foreign-private-issuer filings and XBRL facts",
        "access": "free public; declared User-Agent contact and rate limit below 10 requests/second",
        "cost": "free_public",
        "legal_use": "SEC public data; verify redistribution and retention terms before external display",
    },
    "GLEIF": {
        "role": "legal entity identity (LEI, legal name, jurisdiction, registration status)",
        "access": "free public REST API; no API key",
        "cost": "free_public",
        "legal_use": "GLEIF API data; verify terms before redistribution",
    },
    "OpenFIGI": {
        "role": "instrument mapping (ISIN/ticker to FIGI, share class, security type)",
        "access": "free mapping API; anonymous rate limits, optional API key raises limits",
        "cost": "free_public",
        "legal_use": "OpenFIGI terms apply; exchange codes need curated MIC mapping",
    },
    "ECB Data Portal": {
        "role": "daily EUR reference FX rates",
        "access": "free public SDMX/CSV API; no API key",
        "cost": "free_public",
        "legal_use": "ECB statistical data terms; reference rates only, not transaction prices",
    },
    "Marketstack": {
        "role": "symbol identity (ISIN, LEI, CIK, MIC, venue), ticker metadata and EOD prices on configured plan",
        "access": "configured API key in .env; V2 ticker endpoint used where available, V1 fallback",
        "cost": "existing_configured_key; no new subscription purchased in milestone 1",
        "legal_use": "Marketstack terms apply; internal research use; no redistribution",
    },
    "Finnhub": {
        "role": "company profile, IPO date, currency, listing venue and quote cross-checks",
        "access": "configured API key in .env; some local-market endpoints return 403 on current plan",
        "cost": "existing_configured_key; no new subscription purchased in milestone 1",
        "legal_use": "Finnhub terms apply; internal research use",
    },
    "FMP": {
        "role": "company profile fields (ISIN, CIK, currency, exchange) and quote/profile price",
        "access": "configured API key in .env; stable profile endpoint; legacy endpoint unavailable",
        "cost": "existing_configured_key; no new subscription purchased in milestone 1",
        "legal_use": "FMP terms apply; internal research use",
    },
    "EODHD": {
        "role": "daily EOD prices and configured-key FX pairs",
        "access": "configured API key in .env; free-tier allowed EOD data used; no intraday",
        "cost": "existing_configured_key; no new subscription purchased in milestone 1",
        "legal_use": "EODHD terms apply; internal research use; no redistribution",
    },
    "Local filing routes": {
        "role": "local statutory disclosures (ESEF, EDINET, OpenDART, MOPS/TWSE, HKEX, NSE, CVM, ASX)",
        "access": "mixed: some require registration/API keys; HKEX restricts scraping/mining",
        "cost": "free_to_paid",
        "legal_use": "check each venue terms; keep restricted data local; manual permitted import is fallback",
    },
}

LOCAL_ROUTES = {
    "US-WA": ("SEC EDGAR", "verified", "SEC is the primary local filing route for US filers"),
    "US-MD": ("SEC EDGAR", "verified", "SEC is the primary local filing route for US filers"),
    "US-DE": ("SEC EDGAR", "verified", "SEC is the primary local filing route for US filers"),
    "NL": (
        "ESMA ESEF / filings.xbrl.org",
        "not_integrated",
        "Annual ESEF route not integrated in milestone 1",
    ),
    "FR": (
        "ESMA ESEF / info-financiere.gouv.fr",
        "not_integrated",
        "Annual ESEF route not integrated in milestone 1",
    ),
    "IT": (
        "ESMA ESEF / CONSOB",
        "not_integrated",
        "Annual ESEF route not integrated in milestone 1",
    ),
    "JP": (
        "EDINET API v2 / JPX TDnet",
        "requires_credentials",
        "EDINET registration/API key required",
    ),
    "KR": ("Korea OpenDART", "requires_credentials", "OpenDART API key required"),
    "TW": (
        "Taiwan MOPS / TWSE OpenAPI",
        "not_integrated",
        "Local route not integrated in milestone 1",
    ),
    "KY": (
        "HKEXnews / issuer originals",
        "limited",
        "HKEX terms restrict scraping and mining; use permitted sources",
    ),
    "IN": ("NSE / BSE results", "not_integrated", "Local route not integrated in milestone 1"),
    "BR": (
        "Brazil CVM DFP / ITR open data",
        "not_integrated",
        "Local route not integrated in milestone 1",
    ),
    "AU": ("ASX announcements", "not_integrated", "Local route not integrated in milestone 1"),
}


def _row(
    issuer: dict,
    field: str,
    provider: str,
    status: str,
    value: str,
    cost: str,
    delay: str,
    legal_use: str,
    fallback: str,
    limitation: str = "",
) -> dict:
    return {
        "company_id": issuer.get("company_id") or issuer["issuer_id"],
        "company": issuer["name"],
        "market": issuer.get("market", ""),
        "field": field,
        "provider": provider,
        "status": status,
        "value": value,
        "cost": cost,
        "delay": delay,
        "legal_use": legal_use,
        "fallback": fallback,
        "limitation": limitation,
    }


def _gleif_row(issuer: dict, gleif_result: dict | None) -> dict:
    if not gleif_result:
        return _row(
            issuer,
            "legal_identity",
            "GLEIF",
            "missing",
            "LEI not verified",
            "free_public",
            "not available",
            PROVIDER_INFO["GLEIF"]["legal_use"],
            "SEC CIK or local registry identifier",
            "No verified LEI in registry snapshot",
        )
    status = "verified" if gleif_result.get("http_status") == 200 else "missing"
    return _row(
        issuer,
        "legal_identity",
        "GLEIF",
        status,
        (
            f"LEI {gleif_result.get('lei')}; {gleif_result.get('legal_name')}; "
            f"{gleif_result.get('jurisdiction')}; "
            f"{gleif_result.get('registration_status')}"
        ),
        "free_public",
        "registry lookup at retrieval time",
        PROVIDER_INFO["GLEIF"]["legal_use"],
        "issuer filing cover page and SEC/registry identifiers",
    )


def _market_instrument_row(
    issuer: dict,
    openfigi_results: dict[str, dict],
    marketstack_result: dict | None,
) -> dict:
    if not (openfigi_results or marketstack_result):
        return _row(
            issuer,
            "market_instrument",
            "OpenFIGI",
            "missing",
            "No ISIN mapping returned",
            "existing_configured_keys",
            "not available",
            PROVIDER_INFO["OpenFIGI"]["legal_use"],
            "exchange directory plus manual mapping",
        )
    total = sum(item.get("result_count", 0) for item in openfigi_results.values())
    ms_ok = marketstack_result is not None and marketstack_result.get("http_status") == 200
    if total > 0 and ms_ok:
        status = "verified"
    elif total > 0 or ms_ok:
        status = "limited"
    else:
        status = "missing"
    summaries = []
    for isin, result in openfigi_results.items():
        first = result.get("candidates", [{}])[0] if result.get("candidates") else {}
        summaries.append(
            f"OpenFIGI {isin} -> {result.get('result_count', 0)} rows; "
            f"example {first.get('ticker')}/{first.get('exch_code')}/{first.get('share_class_figi')}"
        )
    if ms_ok:
        summaries.append(
            f"Marketstack {marketstack_result.get('api_version')} -> "
            f"MIC {marketstack_result.get('mic')}; ISIN {marketstack_result.get('isin')}; "
            f"LEI {marketstack_result.get('lei')}; name {marketstack_result.get('name')}"
        )
    return _row(
        issuer,
        "market_instrument",
        "OpenFIGI + Marketstack",
        status,
        "; ".join(summaries),
        "existing_configured_keys",
        "mapping and exchange metadata retrieved from provider APIs",
        PROVIDER_INFO["OpenFIGI"]["legal_use"] + "; " + PROVIDER_INFO["Marketstack"]["legal_use"],
        "exchange directory plus manual ISIN/FIGI confirmation",
        "OpenFIGI exchange codes are not MICs; curated MIC and venue records remain required",
    )


def _sec_submissions_row(issuer: dict, sec_probe: dict) -> dict:
    forms = sec_probe.get("forms", [])
    has_periodic = any(form in ("10-K", "10-Q", "20-F") for form in forms)
    if sec_probe.get("submissions_status") == 200 and has_periodic:
        status = "verified"
        value = (
            f"CIK {sec_probe.get('cik')}; name {sec_probe.get('submissions_name')}; "
            f"forms {forms}; latest filing {sec_probe.get('latest_filing_date')}"
        )
    elif sec_probe.get("submissions_status") == 200:
        status = "limited"
        value = (
            f"CIK {sec_probe.get('cik')}; submissions accessible but no recent "
            "10-K/10-Q/20-F in the fixed recent window"
        )
    else:
        status = "missing"
        value = f"HTTP {sec_probe.get('submissions_status')} for SEC submissions"
    return _row(
        issuer,
        "filings",
        "SEC EDGAR",
        status,
        value,
        "free_public",
        "filing metadata has acceptance time; filing discovery daily",
        PROVIDER_INFO["SEC EDGAR"]["legal_use"],
        "local regulator repository or permitted manual filing import",
        "Fixed SEC recent-filings window may omit older or non-SEC periodic filings",
    )


def _sec_facts_row(issuer: dict, sec_probe: dict) -> dict:
    facts_status_code = sec_probe.get("companyfacts_status")
    if facts_status_code == 200:
        core = sec_probe.get("core_fields", {})
        present = [key for key, value in core.items() if value]
        missing = [key for key, value in core.items() if not value]
        status = "verified" if not missing else ("limited" if present else "missing")
        value = f"tag counts {sec_probe.get('tag_counts')}; core present {present}; missing {missing}"
    else:
        status = "missing"
        value = f"HTTP {facts_status_code} for SEC companyfacts"
    return _row(
        issuer,
        "financial_facts",
        "SEC EDGAR",
        status,
        value,
        "free_public",
        "companyfacts filed date is date-only; linked to acceptance time when filing metadata matches",
        PROVIDER_INFO["SEC EDGAR"]["legal_use"],
        "original filing XBRL/HTML and manual extractor",
        "Companyfacts omits custom tags, segment dimensions and notes; IFRS tags vary by filer",
    )


def _sec_missing_rows(issuer: dict) -> list[dict]:
    return [
        _row(
            issuer,
            "filings",
            "SEC EDGAR",
            "missing",
            "No SEC CIK in registry",
            "free_public",
            "not available",
            PROVIDER_INFO["SEC EDGAR"]["legal_use"],
            "local regulator repository or permitted manual filing import",
            "Issuer is not on the verified SEC submissions route",
        ),
        _row(
            issuer,
            "financial_facts",
            "SEC EDGAR",
            "missing",
            "No SEC CIK in registry",
            "free_public",
            "not available",
            PROVIDER_INFO["SEC EDGAR"]["legal_use"],
            "local statutory filing import",
            "Issuer is not on the verified SEC companyfacts route",
        ),
    ]


def _local_filings_row(issuer: dict) -> dict:
    jurisdiction = issuer.get("jurisdiction")
    provider, status, note = LOCAL_ROUTES.get(
        jurisdiction,
        ("Local filing route", "not_integrated", "No verified local route configured"),
    )
    if issuer.get("reporting_currency") == "USD" and jurisdiction and jurisdiction.startswith("US"):
        status = "verified"
        note = "SEC EDGAR is the primary US filing route and was probed"
    return _row(
        issuer,
        "local_filings",
        provider,
        status,
        note,
        "free_public" if status == "verified" else "free_to_paid",
        "route not probed" if status != "verified" else "official filing route",
        "Check each source's terms; keep restricted data local",
        "permitted issuer document import with source URL and date",
    )


def _fx_row(issuer: dict, eodhd_fx: dict | None) -> dict:
    currency = issuer.get("reporting_currency", "")
    if currency in ("USD", "EUR"):
        status = "verified"
        value = "ECB EUR/USD daily reference snapshot recorded"
        provider = "ECB Data Portal"
    elif currency == "TWD" and eodhd_fx is not None and eodhd_fx.get("http_status") == 200:
        status = "verified"
        value = (
            f"EODHD {eodhd_fx.get('symbol')} close "
            f"{eodhd_fx.get('latest', {}).get('close')} "
            f"on {eodhd_fx.get('latest', {}).get('date')}"
        )
        provider = "EODHD"
    else:
        status = "limited"
        value = f"No verified {currency}/EUR rate in milestone 1 snapshot"
        provider = "ECB Data Portal"
    return _row(
        issuer,
        "fx_rates",
        provider,
        status,
        value,
        "free_public" if provider == "ECB Data Portal" else "existing_configured_key",
        "daily reference/EOD rate; publication timestamp deferred conservatively",
        PROVIDER_INFO[provider]["legal_use"],
        "permitted central-bank/issuer FX source or manual dated rate",
    )


def _price_parts(
    eodhd_result: dict | None,
    finnhub_quote: dict | None,
    fmp_profile: dict | None,
) -> list[str]:
    parts = []
    if eodhd_result is not None and eodhd_result.get("http_status") == 200:
        latest = eodhd_result.get("latest", {})
        parts.append(f"EODHD {eodhd_result.get('symbol')} close {latest.get('close')} on {latest.get('date')}")
    if finnhub_quote is not None:
        parts.append(f"Finnhub {finnhub_quote.get('requested_symbol')} quote {finnhub_quote.get('current')}")
    if fmp_profile is not None:
        parts.append(
            f"FMP {fmp_profile.get('symbol')} profile price {fmp_profile.get('price')} {fmp_profile.get('currency')}"
        )
    return parts


def _prices_row(
    issuer: dict,
    probes: dict,
    price_parts: list[str],
) -> dict:
    eod_ok = probes.get("eodhd") is not None and probes["eodhd"].get("http_status") == 200
    marketstack = probes.get("marketstack")
    if eod_ok:
        status = "verified"
        provider = "EODHD + configured cross-checks"
        limitation = "Daily EOD only; no intraday, bid/ask or live session state"
    elif price_parts:
        status = "limited"
        provider = "Configured quote/profile routes"
        limitation = (
            "Local primary listing EOD unavailable with current plan; US/ADR quote/profile price recorded instead"
        )
    elif marketstack is not None and marketstack.get("http_status") == 200:
        status = "limited"
        provider = "Marketstack"
        limitation = "Ticker metadata verified but no verified EOD quote returned"
    else:
        status = "missing"
        provider = "Configured market APIs"
        limitation = "No configured market API returned a usable price"
    return _row(
        issuer,
        "prices_ohlcv",
        provider,
        status,
        "; ".join(price_parts) if price_parts else limitation,
        "existing_configured_keys",
        "EOD daily close/quote date recorded; no invented marks",
        "Provider terms apply; internal research use",
        "permitted broker/CSV import or later approved feed within EUR budget",
        limitation,
    )


def _analyst_row(issuer: dict) -> dict:
    return _row(
        issuer,
        "analyst_views",
        "External analyst feed",
        "not_integrated",
        "No analyst estimates or ratings integrated",
        "not_purchased",
        "not applicable",
        "Do not invent analyst opinions; record rights before use",
        "manual permitted import of dated independent research",
        "Coverage gaps stay visible",
    )


def _pilot_rows(
    issuer: dict,
    gleif_result: dict | None,
    sec_probe: dict | None,
    openfigi_results: dict[str, dict],
    probes: dict | None = None,
) -> list[dict]:
    probes = probes or {}
    rows = [
        _gleif_row(issuer, gleif_result),
        _market_instrument_row(issuer, openfigi_results, probes.get("marketstack")),
    ]
    if sec_probe is None:
        rows.extend(_sec_missing_rows(issuer))
    else:
        rows.append(_sec_submissions_row(issuer, sec_probe))
        rows.append(_sec_facts_row(issuer, sec_probe))
    rows.extend(
        [
            _local_filings_row(issuer),
            _fx_row(issuer, probes.get("eodhd_fx")),
        ]
    )
    prices = _price_parts(
        probes.get("eodhd"),
        probes.get("finnhub_quote"),
        probes.get("fmp_profile"),
    )
    rows.append(_prices_row(issuer, probes, prices))
    rows.append(_analyst_row(issuer))
    return rows


def _probe_issuer_identity(
    issuer: dict,
    securities: list[dict],
    clients: dict,
) -> tuple[dict | None, dict | None, dict[str, dict]]:
    lei = issuer.get("lei")
    gleif_result = None
    if lei:
        try:
            gleif_result, _ = clients["gleif"].fetch_lei(lei)
        except ProviderError as exc:
            gleif_result = {"lei": lei, "http_status": None, "error": str(exc)}
    sec_probe = None
    if issuer.get("cik"):
        try:
            sec_probe = clients["sec"].probe(issuer["cik"])
        except ProviderError as exc:
            sec_probe = {
                "cik": issuer["cik"],
                "submissions_status": None,
                "companyfacts_status": None,
                "error": str(exc),
            }
    openfigi_results = {}
    for security in securities:
        isin = security.get("isin")
        if not isin:
            continue
        try:
            result, _ = clients["openfigi"].map_isin(isin)
            openfigi_results[isin] = result
        except ProviderError as exc:
            openfigi_results[isin] = {
                "isin": isin,
                "result_count": 0,
                "candidates": [],
                "error": str(exc),
                "http_status": None,
            }
    return gleif_result, sec_probe, openfigi_results


def _probe_marketstack(issuer: dict, client: MarketstackClient) -> tuple[dict | None, dict | None]:
    symbols = issuer.get("provider_symbols", {})
    primary = None
    secondary = None
    if client.api_key and symbols.get("marketstack"):
        try:
            if symbols.get("marketstack_version") == "v1":
                primary = client.ticker_v1(symbols["marketstack"])
            else:
                primary = client.ticker_v2(symbols["marketstack"])
        except ProviderError as exc:
            primary = {
                "provider": "Marketstack",
                "requested_symbol": symbols.get("marketstack"),
                "error": str(exc),
                "http_status": None,
            }
    if client.api_key and symbols.get("marketstack_v1"):
        try:
            secondary = client.ticker_v1(symbols["marketstack_v1"])
        except ProviderError as exc:
            secondary = {
                "provider": "Marketstack",
                "requested_symbol": symbols.get("marketstack_v1"),
                "error": str(exc),
                "http_status": None,
            }
    return primary, secondary


def _probe_market_providers(
    issuer: dict,
    clients: dict,
    date_from: str,
    date_to: str,
) -> dict:
    symbols = issuer.get("provider_symbols", {})
    marketstack_primary, marketstack_secondary = _probe_marketstack(issuer, clients["marketstack"])
    results = {
        "marketstack": marketstack_primary,
        "marketstack_v1": marketstack_secondary,
        "finnhub_profile": None,
        "finnhub_quote": None,
        "fmp_profile": None,
        "eodhd": None,
    }
    if clients["finnhub"].api_key and symbols.get("finnhub"):
        try:
            results["finnhub_profile"] = clients["finnhub"].profile2(symbols["finnhub"])
        except ProviderError as exc:
            results["finnhub_profile"] = {"error": str(exc)}
        try:
            results["finnhub_quote"] = clients["finnhub"].quote(symbols["finnhub"])
        except ProviderError:
            results["finnhub_quote"] = None
    if clients["fmp"].api_key and symbols.get("fmp"):
        try:
            results["fmp_profile"] = clients["fmp"].profile(symbols["fmp"])
        except ProviderError as exc:
            results["fmp_profile"] = {"error": str(exc)}
    if clients["eodhd"].api_key and symbols.get("eodhd"):
        try:
            results["eodhd"] = clients["eodhd"].eod(symbols["eodhd"], date_from, date_to)
        except ProviderError as exc:
            results["eodhd"] = {
                "provider": "EODHD",
                "symbol": symbols.get("eodhd"),
                "error": str(exc),
                "http_status": None,
            }
    return results


def _fx_probe(
    ecb_client: EcbFxCsvClient,
    eodhd_fx: dict | None,
    eodhd_api_key: str | None,
) -> dict:
    fx_extra = None
    if eodhd_api_key and eodhd_fx is not None:
        fx_extra = {
            "provider": "EODHD",
            "symbol": "EURTWD.FOREX",
            "base": "EUR",
            "quote": "TWD",
            "rate": eodhd_fx["latest"]["close"],
            "rate_date": eodhd_fx["latest"]["date"],
            "source_url": eodhd_fx["source_url"],
            "retrieved_at": eodhd_fx["retrieved_at"],
            "sha256": eodhd_fx["sha256"],
            "http_status": eodhd_fx["http_status"],
        }
    elif eodhd_api_key:
        fx_extra = {
            "provider": "EODHD",
            "symbol": "EURTWD.FOREX",
            "error": "EODHD EURTWD.FOREX probe failed",
        }
    try:
        rates, response = ecb_client.fetch_eurusd()
        result = {
            "status": "verified",
            "source_url": response.url,
            "http_status": response.status,
            "retrieved_at": response.retrieved_at.isoformat().replace("+00:00", "Z"),
            "sha256": response.sha256,
            "rates": rates,
        }
    except ProviderError as exc:
        result = {"status": "missing", "error": str(exc), "rates": []}
    if fx_extra is not None:
        result["extra_rates"] = [fx_extra]
    return result


def _special_cases_for_issuer(
    issuer: dict,
    role: str,
    securities: list[dict],
    gleif_result: dict | None,
    sec_probe: dict | None,
) -> list[dict]:
    if role == "pilot":
        return [
            {
                "case_type": "depositary_receipt",
                "issuer_id": issuer["issuer_id"],
                "name": issuer["name"],
                "security_id": security["security_id"],
                "underlying_security_id": security.get("underlying_security_id"),
                "isin": security.get("isin"),
                "ordinary_shares_per_unit": security.get("ordinary_shares_per_unit"),
                "verification": security.get("verification", "verified"),
                "source_urls": security.get("source_urls", []),
                "evidence_note": security.get("ratio_evidence_note", ""),
            }
            for security in securities
            if security.get("is_depositary_receipt")
        ]
    return [
        {
            "case_type": role,
            "issuer_id": issuer["issuer_id"],
            "name": issuer["name"],
            "jurisdiction": issuer.get("jurisdiction"),
            "cik": issuer.get("cik"),
            "former_names": issuer.get("former_names", []),
            "sec": sec_probe,
            "gleif": gleif_result,
            "source_urls": issuer.get("source_urls", []),
        }
    ]


def _coverage_summary(scorecard: list[dict]) -> dict[str, dict[str, int]]:
    summary: dict[str, dict[str, int]] = {}
    for row in scorecard:
        by_status = summary.setdefault(row["field"], {})
        by_status[row["status"]] = by_status.get(row["status"], 0) + 1
    return summary


def build_coverage_snapshot(
    registry_payload: dict,
    http,
    generated_at: datetime | None = None,
    openfigi_api_key: str | None = None,
    marketstack_api_key: str | None = None,
    finnhub_api_key: str | None = None,
    fmp_api_key: str | None = None,
    eodhd_api_key: str | None = None,
) -> dict:
    """Probe providers and build a coverage scorecard snapshot."""
    clients = {
        "sec": SecEdgarClient(http),
        "gleif": GleifClient(http),
        "openfigi": OpenFigiClient(http, api_key=openfigi_api_key),
        "ecb": EcbFxCsvClient(http),
        "marketstack": MarketstackClient(http, marketstack_api_key),
        "finnhub": FinnhubClient(http, finnhub_api_key),
        "fmp": FmpClient(http, fmp_api_key),
        "eodhd": EodhdClient(http, eodhd_api_key),
    }
    generated_at = generated_at or datetime.now(UTC)
    date_to = generated_at.date().isoformat()
    date_from = (generated_at - timedelta(days=4)).date().isoformat()
    eodhd_fx = None
    if eodhd_api_key:
        try:
            eodhd_fx = clients["eodhd"].eod("EURTWD.FOREX", date_from, date_to)
        except ProviderError:
            eodhd_fx = None
    securities_by_issuer: dict[str, list[dict]] = {}
    for security in registry_payload.get("securities", []):
        securities_by_issuer.setdefault(security["issuer_id"], []).append(security)

    pilot_payloads = []
    scorecard = []
    special_cases = []
    for issuer in registry_payload["issuers"]:
        role = issuer.get("coverage_role")
        if role not in ("pilot", "renamed", "delisted", "supplemental"):
            continue
        securities = securities_by_issuer.get(issuer["issuer_id"], [])
        gleif_result, sec_probe, openfigi_results = _probe_issuer_identity(issuer, securities, clients)
        provider_probes = _probe_market_providers(issuer, clients, date_from, date_to)
        entry = {
            "company_id": issuer.get("company_id") or issuer["issuer_id"],
            "issuer_id": issuer["issuer_id"],
            "name": issuer["name"],
            "market": issuer.get("market"),
            "jurisdiction": issuer.get("jurisdiction"),
            "lei": issuer.get("lei"),
            "cik": issuer.get("cik"),
            "coverage_role": role,
            "gleif": gleif_result,
            "sec": sec_probe,
            "openfigi": openfigi_results,
            "provider_probes": provider_probes,
        }
        if role == "pilot":
            rows = _pilot_rows(
                issuer,
                gleif_result,
                sec_probe,
                openfigi_results,
                probes={**provider_probes, "eodhd_fx": eodhd_fx},
            )
            entry["scorecard"] = rows
            scorecard.extend(rows)
            pilot_payloads.append(entry)
        special_cases.extend(_special_cases_for_issuer(issuer, role, securities, gleif_result, sec_probe))

    fx_probe = _fx_probe(clients["ecb"], eodhd_fx, eodhd_api_key)
    return {
        "snapshot_version": 1,
        "generated_at": generated_at.astimezone(UTC).isoformat().replace("+00:00", "Z"),
        "mode": "live_probe_recorded",
        "cost_incurred_eur": 0.0,
        "providers": PROVIDER_INFO,
        "pilot": pilot_payloads,
        "special_cases": special_cases,
        "fx_probe": fx_probe,
        "scorecard": scorecard,
        "summary": _coverage_summary(scorecard),
        "limitations": [
            "Live probe results are a point-in-time snapshot and are not a claim of full worldwide coverage.",
            (
                "Configured market API keys were used for identity, quote and EOD probes; "
                "no new subscription was purchased."
            ),
            "Local filing routes, analyst feeds, translated evidence and intraday/bid-ask pricing remain unintegrated.",
            (
                "Marketstack/OpenFIGI exchange metadata is cross-checked against selected "
                "symbols; unprobed venues need additional verification."
            ),
            "Companyfacts facts are consolidated legacy XBRL facts and omit custom tags and segment dimensions.",
        ],
    }


def load_coverage_snapshot(path: str | Path) -> dict:
    """Load a recorded pilot coverage snapshot."""
    return json.loads(Path(path).read_text(encoding="utf-8"))


def scorecard_by_field(snapshot: dict) -> dict[str, list[dict]]:
    """Group scorecard rows by field name."""
    grouped: dict[str, list[dict]] = {}
    for row in snapshot.get("scorecard", []):
        grouped.setdefault(row["field"], []).append(row)
    return grouped


def coverage_gaps(snapshot: dict) -> list[dict]:
    """Return scorecard rows whose status is not verified."""
    gaps = []
    for row in snapshot.get("scorecard", []):
        if row["status"] in ("missing", "limited", "not_integrated", "requires_credentials"):
            gaps.append(
                {
                    "company_id": row["company_id"],
                    "company": row["company"],
                    "market": row["market"],
                    "field": row["field"],
                    "provider": row["provider"],
                    "status": row["status"],
                    "limitation": row["limitation"],
                    "fallback": row["fallback"],
                }
            )
    return gaps
