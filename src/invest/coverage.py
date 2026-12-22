import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .errors import ProviderError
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
    "NL": ("ESMA ESEF / filings.xbrl.org", "not_integrated", "Annual ESEF route not integrated in milestone 1"),
    "FR": ("ESMA ESEF / info-financiere.gouv.fr", "not_integrated", "Annual ESEF route not integrated in milestone 1"),
    "IT": ("ESMA ESEF / CONSOB", "not_integrated", "Annual ESEF route not integrated in milestone 1"),
    "JP": ("EDINET API v2 / JPX TDnet", "requires_credentials", "EDINET registration/API key required"),
    "KR": ("Korea OpenDART", "requires_credentials", "OpenDART API key required"),
    "TW": ("Taiwan MOPS / TWSE OpenAPI", "not_integrated", "Local route not integrated in milestone 1"),
    "KY": ("HKEXnews / issuer originals", "limited", "HKEX terms restrict scraping and mining; use permitted sources"),
    "IN": ("NSE / BSE results", "not_integrated", "Local route not integrated in milestone 1"),
    "BR": ("Brazil CVM DFP / ITR open data", "not_integrated", "Local route not integrated in milestone 1"),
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


def _pilot_rows(
    issuer: dict,
    registry_payload: dict,
    gleif_result: dict | None,
    sec_probe: dict | None,
    openfigi_results: dict[str, dict],
    marketstack_result: dict | None = None,
    finnhub_profile: dict | None = None,
    finnhub_quote: dict | None = None,
    fmp_profile: dict | None = None,
    eodhd_result: dict | None = None,
    eodhd_fx: dict | None = None,
) -> list[dict]:
    rows = []
    if gleif_result:
        status = "verified" if gleif_result.get("http_status") == 200 else "missing"
        rows.append(
            _row(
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
        )
    else:
        rows.append(
            _row(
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
        )

    if openfigi_results or marketstack_result:
        total = sum(item.get("result_count", 0) for item in openfigi_results.values())
        ms_ok = (
            marketstack_result is not None
            and marketstack_result.get("http_status") == 200
        )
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
        rows.append(
            _row(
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
        )
    else:
        rows.append(
            _row(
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
        )

    if sec_probe is not None:
        forms = sec_probe.get("forms", [])
        has_periodic = any(form in ("10-K", "10-Q", "20-F") for form in forms)
        if sec_probe.get("submissions_status") == 200 and has_periodic:
            sec_status = "verified"
            sec_value = (
                f"CIK {sec_probe.get('cik')}; name {sec_probe.get('submissions_name')}; "
                f"forms {forms}; latest filing {sec_probe.get('latest_filing_date')}"
            )
        elif sec_probe.get("submissions_status") == 200:
            sec_status = "limited"
            sec_value = (
                f"CIK {sec_probe.get('cik')}; submissions accessible but no recent "
                "10-K/10-Q/20-F in the fixed recent window"
            )
        else:
            sec_status = "missing"
            sec_value = f"HTTP {sec_probe.get('submissions_status')} for SEC submissions"
        rows.append(
            _row(
                issuer,
                "filings",
                "SEC EDGAR",
                sec_status,
                sec_value,
                "free_public",
                "filing metadata has acceptance time; filing discovery daily",
                PROVIDER_INFO["SEC EDGAR"]["legal_use"],
                "local regulator repository or permitted manual filing import",
                "Fixed SEC recent-filings window may omit older or non-SEC periodic filings",
            )
        )
        facts_status_code = sec_probe.get("companyfacts_status")
        if facts_status_code == 200:
            core = sec_probe.get("core_fields", {})
            present = [key for key, value in core.items() if value]
            missing = [key for key, value in core.items() if not value]
            facts_status = "verified" if not missing else ("limited" if present else "missing")
            facts_value = (
                f"tag counts {sec_probe.get('tag_counts')}; "
                f"core present {present}; missing {missing}"
            )
        else:
            facts_status = "missing"
            facts_value = f"HTTP {facts_status_code} for SEC companyfacts"
        rows.append(
            _row(
                issuer,
                "financial_facts",
                "SEC EDGAR",
                facts_status,
                facts_value,
                "free_public",
                "companyfacts filed date is date-only; linked to acceptance time when filing metadata matches",
                PROVIDER_INFO["SEC EDGAR"]["legal_use"],
                "original filing XBRL/HTML and manual extractor",
                "Companyfacts omits custom tags, segment dimensions and notes; IFRS tags vary by filer",
            )
        )
    else:
        rows.append(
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
            )
        )
        rows.append(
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
            )
        )

    jurisdiction = issuer.get("jurisdiction")
    local_provider, local_status, local_note = LOCAL_ROUTES.get(
        jurisdiction,
        ("Local filing route", "not_integrated", "No verified local route configured"),
    )
    if issuer.get("reporting_currency") == "USD" and jurisdiction and jurisdiction.startswith("US"):
        local_status = "verified"
        local_note = "SEC EDGAR is the primary US filing route and was probed"
    rows.append(
        _row(
            issuer,
            "local_filings",
            local_provider,
            local_status,
            local_note,
            "free_public" if local_status == "verified" else "free_to_paid",
            "route not probed" if local_status != "verified" else "official filing route",
            "Check each source's terms; keep restricted data local",
            "permitted issuer document import with source URL and date",
        )
    )

    currency = issuer.get("reporting_currency", "")
    if currency in ("USD", "EUR"):
        fx_status = "verified"
        fx_value = "ECB EUR/USD daily reference snapshot recorded"
        fx_provider = "ECB Data Portal"
    elif currency == "TWD" and eodhd_fx is not None and eodhd_fx.get("http_status") == 200:
        fx_status = "verified"
        fx_value = (
            f"EODHD {eodhd_fx.get('symbol')} close "
            f"{eodhd_fx.get('latest', {}).get('close')} "
            f"on {eodhd_fx.get('latest', {}).get('date')}"
        )
        fx_provider = "EODHD"
    else:
        fx_status = "limited"
        fx_value = f"No verified {currency}/EUR rate in milestone 1 snapshot"
        fx_provider = "ECB Data Portal"
    rows.append(
        _row(
            issuer,
            "fx_rates",
            fx_provider,
            fx_status,
            fx_value,
            "free_public" if fx_provider == "ECB Data Portal" else "existing_configured_key",
            "daily reference/EOD rate; publication timestamp deferred conservatively",
            PROVIDER_INFO[fx_provider]["legal_use"],
            "permitted central-bank/issuer FX source or manual dated rate",
        )
    )
    price_parts = []
    eod_ok = eodhd_result is not None and eodhd_result.get("http_status") == 200
    if eod_ok:
        latest = eodhd_result.get("latest", {})
        price_parts.append(
            f"EODHD {eodhd_result.get('symbol')} close {latest.get('close')} on {latest.get('date')}"
        )
    if finnhub_quote is not None:
        price_parts.append(
            f"Finnhub {finnhub_quote.get('requested_symbol')} quote {finnhub_quote.get('current')}"
        )
    if fmp_profile is not None:
        price_parts.append(
            f"FMP {fmp_profile.get('symbol')} profile price {fmp_profile.get('price')} "
            f"{fmp_profile.get('currency')}"
        )
    if eod_ok:
        price_status = "verified"
        price_provider = "EODHD + configured cross-checks"
        price_limit = "Daily EOD only; no intraday, bid/ask or live session state"
    elif price_parts:
        price_status = "limited"
        price_provider = "Configured quote/profile routes"
        price_limit = (
            "Local primary listing EOD unavailable with current plan; US/ADR quote/profile "
            "price recorded instead"
        )
    elif (
        marketstack_result is not None
        and marketstack_result.get("http_status") == 200
    ):
        price_status = "limited"
        price_provider = "Marketstack"
        price_limit = "Ticker metadata verified but no verified EOD quote returned"
    else:
        price_status = "missing"
        price_provider = "Configured market APIs"
        price_limit = "No configured market API returned a usable price"
    rows.append(
        _row(
            issuer,
            "prices_ohlcv",
            price_provider,
            price_status,
            "; ".join(price_parts) if price_parts else price_limit,
            "existing_configured_keys",
            "EOD daily close/quote date recorded; no invented marks",
            "Provider terms apply; internal research use",
            "permitted broker/CSV import or later approved feed within EUR budget",
            price_limit,
        )
    )
    rows.append(
        _row(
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
    )
    return rows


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
    sec_client = SecEdgarClient(http)
    gleif_client = GleifClient(http)
    openfigi_client = OpenFigiClient(http, api_key=openfigi_api_key)
    ecb_client = EcbFxCsvClient(http)
    marketstack_client = MarketstackClient(http, marketstack_api_key)
    finnhub_client = FinnhubClient(http, finnhub_api_key)
    fmp_client = FmpClient(http, fmp_api_key)
    eodhd_client = EodhdClient(http, eodhd_api_key)
    generated_at = generated_at or datetime.now(timezone.utc)
    date_to = generated_at.date().isoformat()
    date_from = (generated_at - timedelta(days=4)).date().isoformat()
    eodhd_fx = None
    if eodhd_api_key:
        try:
            eodhd_fx = eodhd_client.eod("EURTWD.FOREX", date_from, date_to)
        except ProviderError:
            eodhd_fx = None
    issuers_by_id = {issuer["issuer_id"]: issuer for issuer in registry_payload["issuers"]}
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
        lei = issuer.get("lei")
        gleif_result = None
        if lei:
            try:
                gleif_result, _ = gleif_client.fetch_lei(lei)
            except ProviderError as exc:
                gleif_result = {
                    "lei": lei,
                    "http_status": None,
                    "error": str(exc),
                }
        sec_probe = None
        if issuer.get("cik"):
            try:
                sec_probe = sec_client.probe(issuer["cik"])
            except ProviderError as exc:
                sec_probe = {
                    "cik": issuer["cik"],
                    "submissions_status": None,
                    "companyfacts_status": None,
                    "error": str(exc),
                }
        openfigi_results = {}
        for security in securities_by_issuer.get(issuer["issuer_id"], []):
            isin = security.get("isin")
            if not isin:
                continue
            try:
                result, _ = openfigi_client.map_isin(isin)
                openfigi_results[isin] = result
            except ProviderError as exc:
                openfigi_results[isin] = {
                    "isin": isin,
                    "result_count": 0,
                    "candidates": [],
                    "error": str(exc),
                    "http_status": None,
                }
        entry = {
            "company_id": issuer.get("company_id") or issuer["issuer_id"],
            "issuer_id": issuer["issuer_id"],
            "name": issuer["name"],
            "market": issuer.get("market"),
            "jurisdiction": issuer.get("jurisdiction"),
            "lei": lei,
            "cik": issuer.get("cik"),
            "coverage_role": role,
            "gleif": gleif_result,
            "sec": sec_probe,
            "openfigi": openfigi_results,
        }
        provider_symbols = issuer.get("provider_symbols", {})
        marketstack_result = None
        marketstack_v1_result = None
        finnhub_profile = None
        finnhub_quote = None
        fmp_profile = None
        eodhd_result = None
        if marketstack_api_key and provider_symbols.get("marketstack"):
            try:
                if provider_symbols.get("marketstack_version") == "v1":
                    marketstack_result = marketstack_client.ticker_v1(
                        provider_symbols["marketstack"]
                    )
                else:
                    marketstack_result = marketstack_client.ticker_v2(
                        provider_symbols["marketstack"]
                    )
            except ProviderError as exc:
                marketstack_result = {
                    "provider": "Marketstack",
                    "requested_symbol": provider_symbols.get("marketstack"),
                    "error": str(exc),
                    "http_status": None,
                }
        if marketstack_api_key and provider_symbols.get("marketstack_v1"):
            try:
                marketstack_v1_result = marketstack_client.ticker_v1(
                    provider_symbols["marketstack_v1"]
                )
            except ProviderError as exc:
                marketstack_v1_result = {
                    "provider": "Marketstack",
                    "requested_symbol": provider_symbols.get("marketstack_v1"),
                    "error": str(exc),
                    "http_status": None,
                }
        if finnhub_api_key and provider_symbols.get("finnhub"):
            try:
                finnhub_profile = finnhub_client.profile2(provider_symbols["finnhub"])
            except ProviderError as exc:
                finnhub_profile = {"error": str(exc)}
            try:
                finnhub_quote = finnhub_client.quote(provider_symbols["finnhub"])
            except ProviderError:
                finnhub_quote = None
        if fmp_api_key and provider_symbols.get("fmp"):
            try:
                fmp_profile = fmp_client.profile(provider_symbols["fmp"])
            except ProviderError as exc:
                fmp_profile = {"error": str(exc)}
        if eodhd_api_key and provider_symbols.get("eodhd"):
            try:
                eodhd_result = eodhd_client.eod(
                    provider_symbols["eodhd"], date_from, date_to
                )
            except ProviderError as exc:
                eodhd_result = {
                    "provider": "EODHD",
                    "symbol": provider_symbols.get("eodhd"),
                    "error": str(exc),
                    "http_status": None,
                }
        entry["provider_probes"] = {
            "marketstack": marketstack_result,
            "marketstack_v1": marketstack_v1_result,
            "finnhub_profile": finnhub_profile,
            "finnhub_quote": finnhub_quote,
            "fmp_profile": fmp_profile,
            "eodhd": eodhd_result,
        }
        if role == "pilot":
            rows = _pilot_rows(
                issuer,
                registry_payload,
                gleif_result,
                sec_probe,
                openfigi_results,
                marketstack_result=marketstack_result,
                finnhub_profile=finnhub_profile,
                finnhub_quote=finnhub_quote,
                fmp_profile=fmp_profile,
                eodhd_result=eodhd_result,
                eodhd_fx=eodhd_fx,
            )
            entry["scorecard"] = rows
            scorecard.extend(rows)
            pilot_payloads.append(entry)
            for security in securities_by_issuer.get(issuer["issuer_id"], []):
                if security.get("is_depositary_receipt"):
                    special_cases.append(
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
                    )
        else:
            special_cases.append(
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
            )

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

    fx_probe = {}
    try:
        rates, response = ecb_client.fetch_eurusd()
        fx_probe = {
            "status": "verified",
            "source_url": response.url,
            "http_status": response.status,
            "retrieved_at": response.retrieved_at.isoformat().replace("+00:00", "Z"),
            "sha256": response.sha256,
            "rates": rates,
        }
    except ProviderError as exc:
        fx_probe = {"status": "missing", "error": str(exc), "rates": []}
    if fx_extra is not None:
        fx_probe["extra_rates"] = [fx_extra]

    summary: dict[str, dict[str, int]] = {}
    for row in scorecard:
        by_status = summary.setdefault(row["field"], {})
        by_status[row["status"]] = by_status.get(row["status"], 0) + 1

    return {
        "snapshot_version": 1,
        "generated_at": generated_at.astimezone(timezone.utc)
        .isoformat()
        .replace("+00:00", "Z"),
        "mode": "live_probe_recorded",
        "cost_incurred_eur": 0.0,
        "providers": PROVIDER_INFO,
        "pilot": pilot_payloads,
        "special_cases": special_cases,
        "fx_probe": fx_probe,
        "scorecard": scorecard,
        "summary": summary,
        "limitations": [
            "Live probe results are a point-in-time snapshot and are not a claim of full worldwide coverage.",
            "Configured market API keys were used for identity, quote and EOD probes; no new subscription was purchased.",
            "Local filing routes, analyst feeds, translated evidence and intraday/bid-ask pricing remain unintegrated.",
            "Marketstack/OpenFIGI exchange metadata is cross-checked against selected symbols; unprobed venues need additional verification.",
            "Companyfacts facts are consolidated legacy XBRL facts and omit custom tags and segment dimensions.",
        ],
    }


def load_coverage_snapshot(path: str | Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def scorecard_by_field(snapshot: dict) -> dict[str, list[dict]]:
    grouped: dict[str, list[dict]] = {}
    for row in snapshot.get("scorecard", []):
        grouped.setdefault(row["field"], []).append(row)
    return grouped


def coverage_gaps(snapshot: dict) -> list[dict]:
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
