"""Lightweight issuer-level financial statement acquisition (Milestone 7.5.2 WP6-WP8).

This is a production component used by both ordinary ``invest analyze`` and lightweight
developer/portfolio acquisition. It resolves a verified issuer identity, chooses the
appropriate public primary route (SEC EDGAR for SEC filers; ESEF / issuer-hosted Inline XBRL
for non-SEC issuers), acquires each primary document once into the shared HTTP cache, extracts
and reconciles statement observations, and returns a completeness assessment. It never launches
company AI research, forecasts, valuation or portfolio optimisation.
"""

# pylint: disable=too-many-return-statements,too-many-branches,too-many-statements,unused-argument

from __future__ import annotations

import io
import json
import re
import time
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..coercion import as_text_or_empty as _text
from ..config import load_dotenv, sec_user_agent
from ..data.http import CachedHttpClient, OfflineViolation
from ..data.sec import SecCompanySnapshot, SecEdgarClient
from ..dependencies.cold_start import fetch_sec_ticker_registry
from ..errors import ProviderError, ValidationError
from ..redflags.issuer_identity import load_verified_identities, lookup_verified_identity
from ..redflags.resolution_outcomes import normalise_name
from ..statements.inline_statements import (
    assess_statement_completeness,
    extract_inline_statements,
    reconcile_inline_statements,
)
from ..valuation.data import infer_reporting_currency
from .financial_reconciliation import prepare_financial_package_evidence
from .financials import acquire_financial_package

_DEFAULT_SOURCE_PATH = Path(__file__).resolve().parents[3] / "data" / "analysis" / "issuer_report_sources.json"
_SEC_FORMS_ANNUAL = ("10-K", "20-K", "20-F", "40-F")
_SEC_FORMS_INTERIM = ("10-Q", "6-K")
_DOCUMENT_URL_FIELDS = ("report_url", "package_url", "json_url", "xhtml_url", "document_url")


def _cache_root_for(http: CachedHttpClient, cache_dir: str | Path | None) -> Path:
    if cache_dir:
        return Path(cache_dir)
    store = getattr(http, "store", None)
    directory = getattr(store, "directory", None)
    return Path(directory) if directory is not None else Path(".cache/invest/analyze")


def _norm_key(value: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", _text(value).casefold())


def _parse_datetime(value: Any, *, default: datetime | None = None) -> datetime:
    if isinstance(value, datetime):
        return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)
    text = _text(value)
    if text:
        try:
            parsed = datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith("Z") else text)
            return parsed.astimezone(UTC) if parsed.tzinfo else parsed.replace(tzinfo=UTC)
        except ValueError:
            try:
                return datetime.fromisoformat(text[:10]).replace(tzinfo=UTC)
            except ValueError:
                pass
    if default is not None:
        return default
    now = datetime.now(UTC)
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


def _finalize_acquisition(result: dict, *, http: CachedHttpClient, started: float, calls_before: int, cache_before: int) -> dict:
    """Attach elapsed time and provider/cache counters to an acquisition result."""
    result["runtime_seconds"] = round(time.perf_counter() - started, 3)
    result["provider_requests"] = getattr(http, "external_calls", 0) - calls_before
    result["cache_hits"] = getattr(http, "cache_hits", 0) - cache_before
    return result


def load_report_sources(path: str | Path | None = None) -> list[dict]:
    """Load verified issuer-hosted/ESEF report source locators from the repository config."""
    source_path = Path(path) if path else _DEFAULT_SOURCE_PATH
    try:
        payload = json.loads(source_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    rows = payload.get("sources") if isinstance(payload, dict) else payload
    return [row for row in (rows or []) if isinstance(row, dict)]


def _find_report_source(identity: dict, sources: list[dict]) -> dict | None:
    candidates = {
        _norm_key(value)
        for value in (
            identity.get("ticker"),
            identity.get("canonical_ticker"),
            identity.get("legal_name"),
            identity.get("canonical_name"),
            identity.get("name"),
            identity.get("lei"),
        )
        if _text(value)
    }
    for source in sources:
        keys = {
            _norm_key(value)
            for value in (
                source.get("ticker"),
                source.get("legal_name"),
                source.get("name"),
                source.get("lei"),
                *(source.get("aliases") or []),
            )
            if _text(value)
        }
        if candidates & keys:
            return source
    return None


def _sec_identity(cik: str, ticker: str, name: str, *, source: str = "sec_ticker_registry") -> dict:
    return {
        "status": "resolved",
        "route": "sec_edgar",
        "canonical_cik": str(cik).strip(),
        "canonical_ticker": _text(ticker).upper() or None,
        "canonical_name": _text(name) or _text(ticker) or f"CIK {cik}",
        "legal_name": _text(name) or _text(ticker) or f"CIK {cik}",
        "reason": None,
        "basis": source,
    }


def _resolve_from_identity_record(record: dict) -> dict:
    status = record.get("status")
    if status == "resolved_non_company" or record.get("non_company_kind"):
        return {
            "status": "non_company",
            "route": "not_applicable",
            "canonical_ticker": None,
            "canonical_cik": None,
            "canonical_name": record.get("canonical_name"),
            "legal_name": record.get("canonical_name"),
            "non_company_kind": record.get("non_company_kind"),
            "reason": record.get("non_research_reason") or f"verified identity is a {record.get('non_company_kind') or 'non-company'} instrument",
            "basis": record.get("basis"),
            "evidence": record,
        }
    if status == "collision_rejected":
        return {
            "status": "unresolved_identity",
            "route": "none",
            "canonical_ticker": None,
            "canonical_cik": None,
            "canonical_name": record.get("canonical_name"),
            "legal_name": record.get("canonical_name"),
            "reason": record.get("validation_reason") or "ambiguous/fuzzy issuer identity collision rejected",
            "basis": record.get("basis"),
            "evidence": record,
        }
    cik = record.get("canonical_cik")
    ticker = record.get("canonical_ticker")
    name = record.get("canonical_name")
    if cik:
        resolved = _sec_identity(cik, ticker or "", name or "", source=str(record.get("basis") or "verified_identity_cache"))
        resolved.update(
            {
                "lei": record.get("lei"),
                "country": record.get("country_hint"),
                "exchange": record.get("exchange"),
                "adr": record.get("adr"),
                "adr_ratio": record.get("adr_ratio"),
                "basis": record.get("basis"),
                "evidence": record,
            }
        )
        return resolved
    return {
        "status": "resolved",
        "route": "non_sec_primary",
        "canonical_ticker": ticker,
        "canonical_cik": None,
        "canonical_name": name,
        "legal_name": name or ticker,
        "lei": record.get("lei"),
        "country": record.get("country_hint"),
        "exchange": record.get("exchange"),
        "basis": record.get("basis"),
        "reason": None,
        "evidence": record,
    }


def _lookup_sec_registry(query: str, http: CachedHttpClient | None) -> dict | None:
    if http is None:
        return None
    try:
        registry, _meta = fetch_sec_ticker_registry(http)
    except (ProviderError, OfflineViolation, OSError, ValueError):
        return None
    if not isinstance(registry, dict) or not registry:
        return None
    query_upper = _text(query).upper()
    if query_upper in registry:
        row = registry[query_upper]
        return _sec_identity(row["cik"], row["ticker"], row["company_name"], source="sec_ticker_registry_ticker")
    target = normalise_name(query)
    for row in registry.values():
        if normalise_name(row.get("company_name") or "") == target:
            return _sec_identity(row["cik"], row["ticker"], row["company_name"], source="sec_ticker_registry_name")
    compact_target = _norm_key(query)
    if compact_target:
        compact_hits = [row for row in registry.values() if _norm_key(row.get("company_name") or "") == compact_target]
        if len(compact_hits) == 1:
            row = compact_hits[0]
            return _sec_identity(row["cik"], row["ticker"], row["company_name"], source="sec_ticker_registry_compact_name")
    return None


def _resolve_equibles_identity(
    query: str,
    http: CachedHttpClient | None,
    *,
    exchange: str | None = None,
    market: str | None = None,
    currency: str | None = None,
) -> dict | None:
    """Resolve an otherwise unknown issuer through Equibles listing search without fuzzy guessing."""
    if http is None or not _text(query):
        return None
    try:
        from .equibles import lookup_equibles_listing  # pylint: disable=import-outside-toplevel

        listing = lookup_equibles_listing(query, http=http, exchange=exchange, market=market, currency=currency)
    except Exception:  # pylint: disable=broad-exception-caught
        listing = None
    if not listing or not listing.get("ticker"):
        return None
    ticker = str(listing["ticker"])
    use_sec = bool(listing.get("cik")) and str(listing.get("market") or "").upper() == "US" and ":" not in ticker
    route = "sec_edgar" if use_sec else "equibles"
    security_type = str(listing.get("security_type") or "")
    instrument_kind = None
    if security_type == "DepositaryReceipt":
        instrument_kind = "depositary_receipt"
    elif security_type in {"ExchangeTradedFund", "ExchangeTradedNote", "ClosedEndFund", "TrustUnit"}:
        instrument_kind = "fund"
    return {
        "status": "resolved",
        "route": route,
        "canonical_ticker": ticker if not use_sec else ticker.upper(),
        "canonical_cik": str(listing.get("cik")) if listing.get("cik") else None,
        "canonical_name": listing.get("company_name") or ticker,
        "legal_name": listing.get("company_name") or ticker,
        "lei": listing.get("lei"),
        "country": listing.get("market"),
        "exchange": listing.get("exchange"),
        "reporting_currency": listing.get("currency"),
        "isin": listing.get("isin"),
        "cusip": listing.get("cusip"),
        "security_type": security_type or None,
        "instrument_kind": instrument_kind,
        "primary_listing": listing.get("primary"),
        "listing_candidates": listing.get("candidates"),
        "listing_selection_basis": listing.get("selection_basis"),
        "selection_basis": listing.get("selection_basis"),
        "equibles_ticker": ticker,
        "basis": "equibles_listings_search",
        "listing_provenance": listing.get("provenance"),
        "reason": None,
    }


def resolve_financial_identity(
    query: str | dict,
    *,
    http: CachedHttpClient | None = None,
    identities: dict[str, dict] | None = None,
    sources: list[dict] | None = None,
) -> dict:
    """Resolve a ticker/WKN/name/issuer row to a verified reporting entity and acquisition route."""
    sources = sources if sources is not None else load_report_sources()
    raw = query if isinstance(query, dict) else {"ticker": str(query), "symbol": str(query), "name": str(query), "issuer_id": str(query)}
    if isinstance(query, dict) and isinstance(query.get("resolved_identity"), dict):
        record = query["resolved_identity"]
    else:
        identities = identities if identities is not None else load_verified_identities()
        record = lookup_verified_identity(raw, identities)
    identity: dict
    if record is not None:
        identity = _resolve_from_identity_record(record)
        if isinstance(query, dict):
            identity.setdefault("listing_symbol", query.get("symbol") or query.get("ticker"))
            identity["instrument_kind"] = "depositary_receipt" if record.get("adr") else identity.get("instrument_kind")
    else:
        text_query = _text(raw.get("canonical_ticker") or raw.get("ticker") or raw.get("symbol") or raw.get("name") or raw.get("issuer_id"))
        if text_query.isdigit() and len(text_query) <= 10:
            identity = _sec_identity(text_query, _text(raw.get("ticker")), _text(raw.get("name")), source="explicit_cik")
        else:
            sec_hit = _lookup_sec_registry(text_query, http)
            if sec_hit is not None:
                identity = sec_hit
            else:
                source = _find_report_source(raw, sources)
                if source is not None:
                    identity = {
                        "status": "resolved",
                        "route": "non_sec_primary",
                        "canonical_ticker": source.get("ticker"),
                        "canonical_cik": source.get("cik"),
                        "canonical_name": source.get("legal_name") or source.get("name"),
                        "legal_name": source.get("legal_name") or source.get("name"),
                        "lei": source.get("lei"),
                        "country": source.get("country"),
                        "reporting_currency": source.get("reporting_currency"),
                        "accounting_basis": source.get("accounting_basis"),
                        "basis": "verified_report_source_registry",
                        "reason": None,
                    }
                else:
                    identity = _resolve_equibles_identity(
                        text_query,
                        http,
                        exchange=_text(raw.get("exchange")) or None,
                        market=_text(raw.get("market")) or None,
                        currency=_text(raw.get("currency")) or _text(raw.get("reporting_currency")) or None,
                    )
                    if identity is None:
                        identity = {
                            "status": "unresolved_identity",
                            "route": "none",
                            "canonical_ticker": None,
                            "canonical_cik": None,
                            "canonical_name": text_query,
                            "legal_name": text_query,
                            "reason": "issuer identity could not be verified from broker/SEC/report-source/Equibles listing caches; fuzzy matching requires corroboration",
                            "basis": "unresolved",
                        }
    source = _find_report_source({**identity, **(raw if isinstance(raw, dict) else {})}, sources)
    if source is not None:
        identity["report_source"] = source
        if identity.get("route") == "none":
            identity["route"] = "non_sec_primary"
        if source.get("reporting_currency"):
            identity.setdefault("reporting_currency", source.get("reporting_currency"))
        if not identity.get("lei") and source.get("lei"):
            identity["lei"] = source.get("lei")
        if not identity.get("country") and source.get("country"):
            identity["country"] = source.get("country")
    if identity.get("route") == "non_sec_primary" and not source:
        identity["route"] = "non_sec_esef_api"
    return identity


def _extract_document_from_response(url: str, body: bytes) -> tuple[bytes, str, dict]:
    """Return (document_bytes, document_name, archive_meta) for xhtml/html/zip/json primary packages."""
    lower = url.lower().split("?", 1)[0]
    if lower.endswith(".zip") or body[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(body)) as archive:
            members = [name for name in archive.namelist() if name.lower().endswith((".xhtml", ".html")) and not name.endswith("_viewer.html")]
            if not members:
                raise ValidationError("ESEF/report zip contains no XHTML report member")
            # Prefer the largest report member (financial report), avoiding viewer wrappers.
            member = max(members, key=lambda name: archive.getinfo(name).file_size)
            return archive.read(member), member, {"package_members": archive.namelist(), "selected_member": member}
    if lower.endswith(".json"):
        return body, url.rsplit("/", 1)[-1], {}
    return body, url.rsplit("/", 1)[-1], {}


def _fetch_document(http: CachedHttpClient, url: str, *, provider: str = "esef_report_source") -> tuple[bytes, str, dict, Any]:
    response = http.get(url, provider=provider)
    http.raise_for_status(response)
    document, name, meta = _extract_document_from_response(url, response.body)
    meta = {
        **meta,
        "url": url,
        "sha256": getattr(response, "sha256", None),
        "from_cache": bool(getattr(response, "from_cache", False)),
        "retrieved_at": response.retrieved_at.isoformat() if getattr(response, "retrieved_at", None) else None,
        "content_type": getattr(response, "content_type", None),
    }
    return document, name, meta, response


def _acquire_sec_documents(sec: SecEdgarClient, cik: str, _ticker: str, as_of: datetime, *, mode: str = "statements") -> dict:
    submissions, response = sec.fetch_submissions(cik)
    snapshot = SecCompanySnapshot({"cik": cik, "submissions": submissions})
    filings: list[dict] = []
    wanted_forms = _SEC_FORMS_ANNUAL if mode == "annual" else _SEC_FORMS_INTERIM if mode == "interim" else (*_SEC_FORMS_ANNUAL, *_SEC_FORMS_INTERIM)
    for form in wanted_forms:
        try:
            filing = snapshot.latest_filing(as_of, forms=(form,))
        except Exception:  # pylint: disable=broad-exception-caught
            filing = None
        if filing is not None:
            filings.append(filing.to_dict())
    deduped: list[dict] = []
    seen: set[str] = set()
    for filing in filings:
        accession = _text(filing.get("accession"))
        if accession and accession in seen:
            continue
        seen.add(accession)
        row = {
            **filing,
            "source_url": f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/{filing.get('primary_document')}",
        }
        if filing.get("primary_document") and accession:
            try:
                raw, doc_response = sec.fetch_filing_document(cik, accession, filing.get("primary_document"))
                row["document_acquired"] = True
                row["document_bytes"] = len(raw)
                row["document_sha256"] = getattr(doc_response, "sha256", None)
                row["from_cache"] = bool(getattr(doc_response, "from_cache", False))
                row["retrieved_at"] = doc_response.retrieved_at.isoformat() if getattr(doc_response, "retrieved_at", None) else None
            except OfflineViolation as exc:
                row["document_acquired"] = False
                row["failure_reason"] = f"offline_cache_miss: {exc}"
            except (ProviderError, ValidationError, OSError, ValueError) as exc:
                row["document_acquired"] = False
                row["failure_reason"] = f"{type(exc).__name__}: {exc}"
        deduped.append(row)
    return {
        "status": "documents_acquired" if any(row.get("document_acquired") for row in deduped) else ("documents_discovered" if deduped else "no_filings_found"),
        "filing_count": len(deduped),
        "documents": deduped,
        "submissions_retrieved_at": response.retrieved_at.isoformat() if getattr(response, "retrieved_at", None) else None,
    }


def acquire_financials(
    query: str | dict,
    *,
    as_of: str | datetime | None = None,
    mode: str = "statements",
    documents_only: bool = False,
    offline: bool | None = None,
    http: CachedHttpClient | None = None,
    cache_dir: str | Path | None = None,
    refresh: bool = False,
    identities: dict[str, dict] | None = None,
    sources: list[dict] | None = None,
) -> dict:
    """Acquire financial statements/documents for one issuer without running company research.

    ``mode``: ``statements``/``all`` (annual + interim), ``annual``, ``interim``, ``documents``.
    ``documents_only`` is an alias for ``mode='documents'``.
    """
    load_dotenv()
    started = time.perf_counter()
    as_of_dt = _parse_datetime(as_of)
    if documents_only:
        mode = "documents"
    mode = mode if mode in {"statements", "all", "annual", "interim", "documents"} else "statements"
    if http is None:
        cache_root = Path(cache_dir) if cache_dir else Path(".cache/invest/analyze_financials")
        http = CachedHttpClient(cache_dir=cache_root, user_agent=sec_user_agent(), timeout=60)
    identities = identities if identities is not None else load_verified_identities()
    sources = sources if sources is not None else load_report_sources()
    identity = resolve_financial_identity(query, http=http, identities=identities, sources=sources)
    calls_before = getattr(http, "external_calls", 0)
    cache_before = getattr(http, "cache_hits", 0)
    result: dict = {
        "query": query if isinstance(query, str) else {key: query.get(key) for key in ("issuer_id", "ticker", "symbol", "name", "canonical_ticker", "canonical_cik")},
        "as_of": as_of_dt.isoformat(),
        "requested_mode": mode,
        "identity": identity,
        "status": "not_started",
        "root_cause": None,
        "failure_classification": None,
        "documents": None,
        "package": None,
        "completeness": None,
        "source_evidence": [],
        "warnings": [],
        "ai_calls": 0,
        "ai_cost_eur": 0.0,
    }
    if identity.get("status") == "non_company":
        result.update(
            {
                "status": "not_applicable",
                "root_cause": "verified_non_company_instrument",
                "failure_classification": "not_applicable",
                "completeness": {"status": "not_applicable", "usable_for_fundamental_analysis": False},
            }
        )
        return _finalize_acquisition(result, http=http, started=started, calls_before=calls_before, cache_before=cache_before)
    if identity.get("status") != "resolved":
        result.update(
            {
                "status": "unresolved_identity",
                "root_cause": identity.get("reason") or "issuer_identity_unresolved",
                "failure_classification": "unresolved_issuer_identity",
            }
        )
        return _finalize_acquisition(result, http=http, started=started, calls_before=calls_before, cache_before=cache_before)

    if identity.get("route") == "sec_edgar" and identity.get("canonical_cik"):
        cik = str(identity["canonical_cik"])
        ticker = identity.get("canonical_ticker") or identity.get("legal_name") or cik
        sec = SecEdgarClient(http)
        try:
            if mode == "documents":
                docs = _acquire_sec_documents(sec, cik, ticker, as_of_dt, mode="statements")
                result["documents"] = docs
                result["status"] = docs["status"]
                result["root_cause"] = None if docs["documents"] else "no_sec_filings_found"
                result["failure_classification"] = None if docs["documents"] else "document_discovery_empty"
                result["source_evidence"] = [{"provider": "SEC EDGAR", "route": "submissions_and_filing_documents", "cik": cik, "filing_count": docs.get("filing_count")}]
            else:
                statement_mode = "annual" if mode == "annual" else "interim" if mode == "interim" else "all"
                facts, _facts_response = sec.fetch_companyfacts(cik)
                reporting_currency = identity.get("reporting_currency") or infer_reporting_currency(facts) or "USD"
                package = acquire_financial_package(
                    ticker=ticker.upper(),
                    cik=cik,
                    identity_name=identity.get("canonical_name") or ticker,
                    market={
                        "currency": reporting_currency,
                        "price_currency": reporting_currency,
                        "company_name": identity.get("canonical_name") or ticker,
                    },
                    http=http,
                    as_of=as_of_dt,
                    exchange=identity.get("exchange"),
                    reporting_currency_override=reporting_currency,
                    refresh=refresh,
                    allow_fmp=False,
                    statement_mode=statement_mode,
                )
                cache_root = _cache_root_for(http, cache_dir)
                prepared_document, _evidence_assessment = prepare_financial_package_evidence(
                    {
                        "identity": identity,
                        "as_of": as_of_dt.isoformat(),
                        "financial_package": package,
                    },
                    package=package,
                    cache_root=cache_root,
                    as_of=as_of_dt,
                )
                package = prepared_document["financial_package"]
                actuals = (package.get("company_inputs") or {}).get("actuals") or {}
                reconciliation = (package.get("financial_data_quality") or {}).get("statement_reconciliation") or reconcile_inline_statements(actuals)
                quality = package.setdefault("financial_data_quality", {})
                quality["statement_reconciliation"] = reconciliation
                package["completeness"] = package.get("completeness") or assess_statement_completeness(package)
                result["package"] = package
                result["completeness"] = package["completeness"]
                result["status"] = (
                    "acquired" if package["completeness"].get("usable_for_fundamental_analysis") else ("partial_statements" if any(v is not None for v in actuals.values()) else "unavailable")
                )
                if result["completeness"].get("usable_for_fundamental_analysis"):
                    result["root_cause"] = None
                    result["failure_classification"] = None
                else:
                    result["root_cause"] = "statement_extraction_incomplete:" + ",".join(result["completeness"].get("missing_observations") or [])
                    result["failure_classification"] = "extraction_incomplete"
                result["source_evidence"] = [
                    {
                        "provider": "SEC EDGAR",
                        "route": "companyfacts_plus_annual_primary_document",
                        "cik": cik,
                        "annual_filing": (package.get("company_inputs") or {}).get("annual_filing"),
                        "reconciliation": reconciliation,
                    }
                ]
        except OfflineViolation as exc:
            result.update({"status": "offline_cache_miss", "root_cause": str(exc), "failure_classification": "offline_cache_miss"})
        except (ProviderError, ValidationError, OSError, ValueError, KeyError) as exc:
            message = str(exc)
            if "404" in message or "missing data" in message.lower():
                result.update(
                    {
                        "status": "unavailable_non_sec_required",
                        "root_cause": "SEC entity has no financial-statement facts (exempt F-6/12G3-2B filer or non-filer); a non-SEC primary source is required",
                        "failure_classification": "sec_entity_without_financial_statement_facts",
                    }
                )
            else:
                result.update(
                    {
                        "status": "acquisition_failed",
                        "root_cause": f"{type(exc).__name__}: {exc}",
                        "failure_classification": "provider_or_format_failure",
                    }
                )
        return _finalize_acquisition(result, http=http, started=started, calls_before=calls_before, cache_before=cache_before)

    # Equibles structured route for non-SEC primary listings resolved through Equibles listings.
    if identity.get("route") == "equibles" and identity.get("equibles_ticker"):
        eq_ticker = str(identity.get("equibles_ticker"))
        if mode == "documents":
            result.update(
                {
                    "status": "documents_not_applicable_structured_route",
                    "root_cause": "Equibles provides structured API evidence, not primary filing document packages",
                    "failure_classification": "documents_not_applicable",
                    "source_evidence": [{"provider": "Equibles", "route": "structured_financial_facts", "ticker": eq_ticker}],
                }
            )
            return _finalize_acquisition(result, http=http, started=started, calls_before=calls_before, cache_before=cache_before)
        try:
            from .equibles import build_equibles_financial_package  # pylint: disable=import-outside-toplevel

            built = build_equibles_financial_package(
                ticker=eq_ticker,
                identity={**identity, "company_id": identity.get("canonical_ticker") or eq_ticker},
                http=http,
                as_of=as_of_dt,
            )
            package = built["package"]
            cache_root = _cache_root_for(http, cache_dir)
            prepared_document, _evidence_assessment = prepare_financial_package_evidence(
                {"identity": identity, "as_of": as_of_dt.isoformat(), "financial_package": package},
                package=package,
                cache_root=cache_root,
                as_of=as_of_dt,
            )
            package = prepared_document["financial_package"]
            actuals = (package.get("company_inputs") or {}).get("actuals") or {}
            reconciliation = (package.get("financial_data_quality") or {}).get("statement_reconciliation") or reconcile_inline_statements(actuals)
            package.setdefault("financial_data_quality", {})["statement_reconciliation"] = reconciliation
            package["completeness"] = package.get("completeness") or assess_statement_completeness(package)
            result["package"] = package
            result["completeness"] = package["completeness"]
            result["documents"] = {
                "status": "structured_facts_only",
                "filing_count": 0,
                "documents": [],
                "note": "Equibles structured financial facts cached through the shared HTTP client; raw provider response retained only in gitignored cache",
            }
            result["source_evidence"] = [
                {
                    "provider": "Equibles",
                    "route": "structured_financial_facts",
                    "ticker": eq_ticker,
                    "listing": identity.get("listing_provenance"),
                    "reconciliation": reconciliation,
                    "merge_summary": {
                        "accepted_actuals": built["summary"].get("accepted_actuals"),
                        "conflicting_actuals": built["summary"].get("conflicting_actuals"),
                    },
                }
            ]
            result["status"] = (
                "acquired"
                if package["completeness"].get("usable_for_fundamental_analysis")
                else ("partial_statements" if any(value is not None for key, value in actuals.items() if key != "claim_evidence") else "unavailable")
            )
            if result["status"] == "acquired":
                result["root_cause"] = None
                result["failure_classification"] = None
            else:
                result["root_cause"] = "statement_extraction_incomplete:" + ",".join(package["completeness"].get("missing_observations") or [])
                result["failure_classification"] = "extraction_incomplete"
        except OfflineViolation as exc:
            result.update({"status": "offline_cache_miss", "root_cause": str(exc), "failure_classification": "offline_cache_miss"})
        except (ProviderError, ValidationError, OSError, ValueError, KeyError) as exc:
            status = "quota_or_entitlement_unavailable" if "quota" in str(exc).lower() or "entitlement" in str(exc).lower() else "acquisition_failed"
            result.update(
                {
                    "status": status,
                    "root_cause": f"{type(exc).__name__}: {exc}",
                    "failure_classification": "provider_or_format_failure",
                }
            )
        return _finalize_acquisition(result, http=http, started=started, calls_before=calls_before, cache_before=cache_before)

    # Non-SEC primary route: issuer-hosted/ESEF report package or ESEF XBRL-JSON API.
    source = identity.get("report_source") if isinstance(identity.get("report_source"), dict) else {}
    url = next((source.get(field) for field in _DOCUMENT_URL_FIELDS if _text(source.get(field))), None)
    if not url:
        # Fall back to the generic ESEF directory API only when no issuer-hosted source is known.
        try:
            from ..statements.esef_acquisition import acquire_esef_statements  # pylint: disable=import-outside-toplevel

            ese_result = acquire_esef_statements(
                legal_name=identity.get("legal_name") or identity.get("canonical_name") or "",
                country=identity.get("country"),
                http=http,
                cache_root=Path(cache_dir) if cache_dir else Path(".cache/invest/esef"),
            )
            if ese_result.get("error"):
                result.update(
                    {
                        "status": "acquisition_failed",
                        "root_cause": f"ESEF directory unavailable: {ese_result.get('error')}",
                        "failure_classification": "source_unavailable_or_unsupported_format",
                    }
                )
            else:
                # Existing ESEF parser returns StatementFact objects; expose compact facts.
                facts = (ese_result.get("statements") or {}).get("facts") or []
                result["source_evidence"] = [{"provider": "filings.xbrl.org", "route": "esef_xbrl_json", "lei": identity.get("lei"), "filing": ese_result.get("filing"), "fact_count": len(facts)}]
                result["status"] = "acquired" if facts else "partial_statements"
                result["package"] = {"esef_result": ese_result, "company_inputs": {"actuals": {}}, "completeness": {"status": "not_assessed_for_esef_json"}}
                result["completeness"] = {"status": "partial_esef_json_facts", "usable_for_fundamental_analysis": False, "fact_count": len(facts)}
                if not facts:
                    result["root_cause"] = "esef_xbrl_json_contains_no_statement_facts"
                    result["failure_classification"] = "extraction_incomplete"
        except OfflineViolation as exc:
            result.update({"status": "offline_cache_miss", "root_cause": str(exc), "failure_classification": "offline_cache_miss"})
        except Exception as exc:  # pylint: disable=broad-exception-caught
            result.update(
                {
                    "status": "acquisition_failed",
                    "root_cause": f"ESEF acquisition failed: {type(exc).__name__}: {exc}",
                    "failure_classification": "source_unavailable_or_unsupported_format",
                }
            )
        return _finalize_acquisition(result, http=http, started=started, calls_before=calls_before, cache_before=cache_before)

    try:
        document, name, meta, _response = _fetch_document(http, url)
        result["documents"] = {
            "status": "documents_acquired",
            "filing_count": 1,
            "documents": [
                {
                    "form": "ESEF",
                    "primary_document": name,
                    "source_url": url,
                    "document_bytes": len(document),
                    "document_sha256": meta.get("sha256"),
                    "from_cache": meta.get("from_cache"),
                    "retrieved_at": meta.get("retrieved_at"),
                    "source_page": source.get("source_page"),
                    "package_meta": {k: v for k, v in meta.items() if k != "package_members"},
                }
            ],
        }
        result["source_evidence"].append(
            {
                "provider": "issuer_hosted_primary_report" if "reports.invest" in url or "rolls-royce" in url or source.get("discovery") else "esef_primary",
                "route": source.get("discovery") or "issuer_report_package",
                "url": url,
                "source_page": source.get("source_page"),
                "sha256": meta.get("sha256"),
                "from_cache": meta.get("from_cache"),
            }
        )
        if mode == "documents":
            result["status"] = "documents_acquired"
            result["root_cause"] = None
        else:
            package = extract_inline_statements(
                document,
                reporting_currency=source.get("reporting_currency") or identity.get("reporting_currency"),
                as_of=as_of_dt,
                entity_name=identity.get("legal_name") or identity.get("canonical_name"),
                source_url=url,
                available_at=meta.get("retrieved_at"),
                form="ESEF",
                accession=f"ESEF-{identity.get('lei') or identity.get('canonical_ticker') or 'unknown'}-{as_of_dt.year}",
                accounting_basis=source.get("accounting_basis") or "IFRS",
                ticker=identity.get("canonical_ticker"),
            )
            package.setdefault("financial_data_quality", {})["filing_cover_extraction"] = {
                "instrument_kind": "depositary_receipt" if identity.get("adr") else identity.get("instrument_kind"),
                "source": "verified issuer identity + primary report metadata",
            }
            cache_root = _cache_root_for(http, cache_dir)
            prepared_document, _evidence_assessment = prepare_financial_package_evidence(
                {
                    "identity": identity,
                    "as_of": as_of_dt.isoformat(),
                    "financial_package": package,
                },
                package=package,
                cache_root=cache_root,
                as_of=as_of_dt,
            )
            package = prepared_document["financial_package"]
            package["completeness"] = package.get("completeness") or assess_statement_completeness(package)
            result["package"] = package
            result["completeness"] = package["completeness"]
            result["status"] = "acquired" if package["completeness"].get("usable_for_fundamental_analysis") else ("partial_statements" if package["completeness"].get("categories") else "unavailable")
            if package["completeness"].get("usable_for_fundamental_analysis"):
                result["root_cause"] = None
                result["failure_classification"] = None
            else:
                result["root_cause"] = "statement_extraction_incomplete:" + ",".join(package["completeness"].get("missing_observations") or [])
                result["failure_classification"] = "extraction_incomplete"
    except OfflineViolation as exc:
        result.update({"status": "offline_cache_miss", "root_cause": str(exc), "failure_classification": "offline_cache_miss"})
    except (ProviderError, ValidationError, OSError, ValueError, KeyError) as exc:
        result.update(
            {
                "status": "acquisition_failed",
                "root_cause": f"{type(exc).__name__}: {exc}",
                "failure_classification": "unsupported_format" if isinstance(exc, ValidationError) else "provider_or_format_failure",
            }
        )
    return _finalize_acquisition(result, http=http, started=started, calls_before=calls_before, cache_before=cache_before)


__all__ = [
    "acquire_financials",
    "load_report_sources",
    "resolve_financial_identity",
]
