"""Milestone 7.2E — operational portfolio red-flag reporting.

This service reads a computed portfolio, resolves one research identity per company
(merging broker accounts and listings so exposure is never double counted), reuses
cached company analyses instead of investigating the same issuer twice, runs the
existing red-flag pipeline and aggregates the result with
:func:`invest.redflags.integration.portfolio_red_flag_summary`.

Privacy: the full report contains portfolio NAV values and must stay in the private
report directory (``.cache/redflags/portfolio`` by default).  :func:`public_report`
produces the sanitized view used for console output; it removes portfolio amounts while
keeping company-level findings, coverage and research evidence.
"""
# pylint: disable=missing-function-docstring, too-many-arguments, too-many-locals, too-many-branches, too-many-statements, too-many-instance-attributes, too-many-positional-arguments, too-many-lines, broad-exception-caught, line-too-long, import-outside-toplevel, protected-access

from __future__ import annotations

import contextlib
import json
import os
import re
import tempfile
import threading
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from pathlib import Path

from ..coercion import as_text_or_empty as as_text
from ..coercion import to_float
from ..markdown import markdown_table
from ..reporting.render import report_to_json
from ..valuation.workbook import write_xlsx
from .context_builder import _apply_governance_block, _fetch_governance, build_payload_from_analysis
from .coverage import CATEGORY_LABELS, FULLY_ASSESSED, PARTIALLY_ASSESSED
from .engine import summarise
from .integration import consequence_model, issuer_assessment, portfolio_red_flag_summary
from .issuer_identity import _venue_compatible, enrich_issuer_identity, normalise_symbol
from .issuer_identity import load_verified_identities as _load_verified_identities
from .models import ClaimCategory, Confidence, EligibilityEffect, Finding, Materiality, Severity, Status
from .research_eligibility import classify_research_eligibility, research_funnel
from .service import run_red_flags
from .thesis import thesis_finding, thesis_history
from .thesis_automation import auto_create_and_assess

DEFAULT_ANALYSES_DIR = Path(".cache/reports/research")
DEFAULT_CACHE_DIR = Path(".cache/invest/analyze")
DEFAULT_THESIS_FILE = Path(".cache/redflags/thesis.json")
DEFAULT_OUT_DIR = Path(".cache/redflags/portfolio")

# Per-destination persistence locks: concurrent acquisitions for the same ticker
# must serialize their read-existing → compare-as_of → write-temp → replace
# critical section, otherwise an older analysis could overwrite a newer one
# that landed between the first thread's read and its replace.
_PERSIST_LOCKS: dict[str, threading.Lock] = {}
_PERSIST_LOCKS_GUARD = threading.Lock()

# Bounded retention for revalidated analysis bodies in _AnalysisLibrary.
# Cached documents can be tens of MiB on disk (far larger as Python objects);
# retaining every corpus body (the previous behaviour) measured ~0.8 GiB RSS
# for two large files and ~1.3 GiB when a second library was also alive.
# Metadata entries are retained for the whole corpus; full bodies only for
# the most recently hydrated winners.
_MAX_RETAINED_ANALYSES = 2

_FUND_ASSET_CLASSES = frozenset({"fund", "etf", "etc", "etn", "mutual_fund", "mutual fund", "money_market", "money market"})
_FUND_INSTRUMENT_TYPES = frozenset({"etf", "fund", "mutual fund", "mutualfund", "etc", "etn", "unit investment trust", "closed end fund", "money market fund"})
_FUND_NAME_PATTERN = re.compile(r"\b(?:etf|ucits|fund|funds|spdr|ishares|xtrackers|vanguard|wisdomtree|amundi|lyxor|invesco)\b", re.IGNORECASE)
_LEGAL_SUFFIXES = frozenset(
    {
        "ab",
        "ag",
        "asa",
        "co",
        "company",
        "corp",
        "corporation",
        "group",
        "groupe",
        "holding",
        "holdings",
        "inc",
        "incorporated",
        "kk",
        "limited",
        "ltd",
        "nv",
        "oyj",
        "plc",
        "sa",
        "se",
        "spa",
    }
)
_SHARE_CLASS_PATTERN = re.compile(r"\b(?:class|cl|series)\s+[a-z0-9]+\b", re.IGNORECASE)
_ADR_PATTERN = re.compile(r"\b(?:adr|ads|gdr)\b", re.IGNORECASE)

# Portfolio amounts and balances are removed from the sanitized console view.
_PRIVATE_FIELDS = frozenset(
    {
        "affected_nav",
        "affected_nav_fraction",
        "affected_research_eligible_fraction",
        "affected_research_eligible_nav",
        "assessed_nav",
        "assessed_nav_fraction",
        "cost_basis_base",
        "covered_nav",
        "market_value_base",
        "market_value_local",
        "nav",
        "non_research_eligible_nav",
        "quantity",
        "research_coverage",
        "research_eligible_nav",
        "total_nav",
        "unassessed_nav",
        "unrealized_pnl_base",
    }
)


# --------------------------------------------------------------------------------------
# small value / identity helpers
# --------------------------------------------------------------------------------------


def _enum_value(value):
    return getattr(value, "value", value)


def _date_text(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = str(value).strip()
    if len(text) >= 10 and text[4] == "-" and text[7] == "-":
        return text[:10]
    return text or None


def _as_datetime(value) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, date):
        parsed = datetime(value.year, value.month, value.day, tzinfo=UTC)
    else:
        text = str(value).strip()
        if not text:
            return None
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _normalise_name(value) -> str:
    text = as_text(value).lower().replace("&", " and ").replace("'", "").replace("\u2019", "")
    text = re.sub(r"\.com\b", "", text)
    text = _SHARE_CLASS_PATTERN.sub(" ", text)
    text = _ADR_PATTERN.sub(" ", text)
    text = re.sub(r"[^a-z0-9]+", " ", text)
    words = text.split()
    while len(words) > 1 and words[-1] in _LEGAL_SUFFIXES:
        words.pop()
    return " ".join(words)


_normalise_symbol = normalise_symbol


def _symbol_quality(value: str) -> tuple[int, int, str]:
    return (0 if re.fullmatch(r"[A-Za-z0-9.\-]{1,15}", value) else 1, len(value), value.upper())


def _is_fund_like(position: dict, asset_class: str) -> bool:
    if asset_class in _FUND_ASSET_CLASSES:
        return True
    instrument_type = as_text(position.get("instrument_type")).casefold().replace("_", " ")
    if instrument_type in _FUND_INSTRUMENT_TYPES:
        return True
    classification = position.get("classification") or {}
    if as_text(classification.get("fund_structure")).casefold() in {"etf", "etc", "fund"}:
        return True
    return bool(_FUND_NAME_PATTERN.search(as_text(position.get("name"))))


def _research_eligible(position: dict, asset_class: str, fund_like: bool) -> bool:
    """Market-aware research eligibility (replaces the equity-only default).

    Delegates to the authoritative classifier so REITs, banks, insurers, ADRs and broker
    ``other/real_asset`` operating companies are eligible, while funds/ETC/cash/crypto/restricted
    are not. An explicit ``research_eligible`` flag still wins.
    """
    explicit = position.get("research_eligible")
    if explicit is not None and not fund_like:
        return bool(explicit)
    verdict = classify_research_eligibility(position)
    return bool(verdict["research_eligible"]) and not fund_like


def _position_aliases(position: dict, eligible: bool, asset_class: str, index: int) -> set[str]:
    scope = "research" if eligible else f"nonresearch:{asset_class or 'other'}"
    aliases: set[str] = set()
    issuer_id = as_text(position.get("issuer_id"))
    if issuer_id:
        aliases.add(f"{scope}:issuer:{issuer_id.casefold()}")
    for raw in (
        position.get("isin"),
        (position.get("classification") or {}).get("isin"),
        (position.get("instrument") or {}).get("isin"),
    ):
        isin = as_text(raw).upper()
        if isin:
            aliases.add(f"{scope}:isin:{isin}")
    for raw in (position.get("name"), position.get("issuer_name")):
        name = _normalise_name(raw)
        if name:
            aliases.add(f"{scope}:name:{name}")
    for raw in (position.get("symbol"), position.get("ticker")):
        symbol = _normalise_symbol(raw)
        if symbol:
            # Only the full listing symbol participates in issuer grouping: a bare base symbol
            # (e.g. "T" from "T.TO") must never merge distinct issuers sharing a ticker stem.
            aliases.add(f"{scope}:symbol:{symbol}")
    resolved = position.get("resolved_identity") if isinstance(position.get("resolved_identity"), dict) else {}
    canonical_symbols = [position.get("canonical_ticker"), resolved.get("canonical_ticker"), resolved.get("listing_symbol")]
    canonical_symbols.extend(position.get("issuer_aliases") or [])
    for raw in canonical_symbols:
        text = as_text(raw)
        if not text:
            continue
        symbol = _normalise_symbol(text)
        if symbol and not _looks_like_company_name(text):
            aliases.add(f"{scope}:symbol:{symbol}")
        name = _normalise_name(text)
        if name and _looks_like_company_name(text):
            aliases.add(f"{scope}:name:{name}")
    for raw in (position.get("canonical_cik"), resolved.get("canonical_cik")):
        cik = _normalise_cik(raw)
        if cik:
            aliases.add(f"{scope}:cik:{cik}")
    for raw in (position.get("canonical_name"), resolved.get("canonical_name")):
        name = _normalise_name(raw)
        if name:
            aliases.add(f"{scope}:name:{name}")
    if not aliases:
        fallback = as_text(position.get("instrument_id")) or as_text(position.get("lot_id")) or str(index)
        aliases.add(f"{scope}:instrument:{fallback}")
    return aliases


def _union_groups(alias_sets: list[set[str]]) -> list[list[int]]:
    parent = list(range(len(alias_sets)))

    def find(node: int) -> int:
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    def union(left: int, right: int) -> None:
        left_root, right_root = find(left), find(right)
        if left_root != right_root:
            parent[right_root] = left_root

    known: dict[str, int] = {}
    for index, aliases in enumerate(alias_sets):
        for alias in aliases:
            if alias in known:
                union(index, known[alias])
            else:
                known[alias] = index
    groups: dict[int, list[int]] = {}
    for index in range(len(alias_sets)):
        groups.setdefault(find(index), []).append(index)
    return list(groups.values())


def _merge_positions(items: list[tuple[dict, bool, str, bool, set[str]]], ordinal: int) -> dict:
    positions = [item[0] for item in items]
    eligible = bool(items[0][1])
    asset_classes = [item[2] for item in items]
    fund_like = any(item[3] for item in items)
    nav = 0.0
    value_missing = False
    for position in positions:
        value = to_float(position.get("market_value_base"))
        if value is None:
            value_missing = True
        else:
            nav += value
    issuer_ids = [as_text(position.get("issuer_id")) for position in positions if as_text(position.get("issuer_id"))]
    symbols = [as_text(position.get("symbol") or position.get("ticker")) for position in positions if as_text(position.get("symbol") or position.get("ticker"))]
    names = [as_text(position.get("name")) or as_text(position.get("issuer_name")) for position in positions if as_text(position.get("name")) or as_text(position.get("issuer_name"))]
    issuer_names = [as_text(position.get("issuer_name")) for position in positions if as_text(position.get("issuer_name"))]
    ticker = min(symbols, key=_symbol_quality) if symbols else ""
    issuer_id = issuer_ids[0] if issuer_ids else (ticker or (max(names, key=len) if names else f"unidentified-{ordinal}"))
    name = max(names, key=len) if names else (ticker or issuer_id)
    isin = next((as_text(position.get("isin")).upper() for position in positions if as_text(position.get("isin"))), None)
    sector = next((as_text(position.get("sector")) for position in positions if as_text(position.get("sector"))), None)
    exchange = next((as_text(position.get("exchange")) for position in positions if as_text(position.get("exchange"))), None)
    accounts = {as_text(position.get("account_id")) for position in positions if as_text(position.get("account_id"))}
    resolved_records = [position.get("resolved_identity") for position in positions if isinstance(position.get("resolved_identity"), dict)]
    canonical_tickers = sorted({as_text(record.get("canonical_ticker")) for record in resolved_records if as_text(record.get("canonical_ticker"))})
    canonical_ciks = sorted({_normalise_cik(record.get("canonical_cik")) for record in resolved_records if _normalise_cik(record.get("canonical_cik"))})
    canonical_ticker = canonical_tickers[0] if len(canonical_tickers) == 1 else None
    canonical_cik = canonical_ciks[0] if len(canonical_ciks) == 1 else None
    canonical_name = next((as_text(record.get("canonical_name")) for record in resolved_records if as_text(record.get("canonical_name"))), None)
    issuer_aliases = sorted({alias for position in positions for alias in (position.get("issuer_aliases") or []) if as_text(alias)})
    listings = [
        {
            "listing_id": position.get("listing_id"),
            "lot_id": position.get("lot_id"),
            "account_id": position.get("account_id"),
            "symbol": as_text(position.get("symbol") or position.get("ticker")),
            "exchange": as_text(position.get("exchange")) or None,
            "currency": as_text(position.get("currency")) or None,
            "isin": as_text(position.get("isin")).upper() or None,
            "market_value_base": position.get("market_value_base"),
        }
        for position in positions
    ]
    identity_conflict = None
    if len(canonical_ciks) > 1 or len(canonical_tickers) > 1:
        identity_conflict = {
            "code": "verified_identity_conflict",
            "detail": "grouped listings have conflicting verified issuer identifiers; research reuse and paid acquisition are blocked until confirmed",
            "canonical_tickers": canonical_tickers,
            "canonical_ciks": canonical_ciks,
            "required_confirmation": "confirm the issuer identity and canonical research ticker/CIK for each broker listing",
        }
    return {
        "issuer_id": issuer_id,
        "ticker": ticker or issuer_id,
        "symbol": ticker or issuer_id,
        "name": name,
        "issuer_name": max(issuer_names, key=len) if issuer_names else name,
        "asset_class": "equity" if eligible else next((value for value in asset_classes if value), "other"),
        "research_eligible": eligible,
        "fund_like": fund_like,
        "nav": round(nav, 2),
        "market_value_base": round(nav, 2),
        "value_missing": value_missing,
        "isin": isin,
        "sector": sector,
        "exchange": exchange,
        "position_count": len(positions),
        "account_count": len(accounts),
        "canonical_ticker": canonical_ticker,
        "canonical_cik": canonical_cik,
        "canonical_name": canonical_name,
        "cik": canonical_cik or next((as_text(position.get("cik")) for position in positions if as_text(position.get("cik"))), None),
        "issuer_aliases": issuer_aliases,
        "resolved_identity": resolved_records[0] if resolved_records else None,
        "resolved_identities": resolved_records,
        "identity_verified": bool(resolved_records and all(record.get("evidence_validated") is True for record in resolved_records)),
        "identity_conflict": identity_conflict,
        "identity_status": "conflict" if identity_conflict else ("verified" if resolved_records and all(record.get("evidence_validated") is True for record in resolved_records) else "unverified"),
        "listings": listings,
        "exchanges": sorted({item["exchange"] for item in listings if item["exchange"]}),
        "broker_tickers": sorted({item["symbol"] for item in listings if item["symbol"]}),
        "issuer_identifiers": next((position.get("issuer_identifiers") for position in positions if isinstance(position.get("issuer_identifiers"), dict)), None),
        "non_research_reason": next((position.get("non_research_reason") for position in positions if position.get("non_research_reason")), None),
    }


def _cash_position(portfolio: dict) -> dict | None:
    rows = [row for row in (portfolio.get("cash_positions") or []) if isinstance(row, dict)]
    total = to_float((portfolio.get("totals") or {}).get("total_cash"))
    value_missing = False
    if total is None:
        total = 0.0
        for row in rows:
            parts = [to_float(row.get("settled_base")), to_float(row.get("unsettled_base")), to_float(row.get("unclassified_base"))]
            if any(part is None for part in parts):
                value_missing = True
            total += sum(part for part in parts if part is not None)
    if not rows and not total:
        return None
    accounts = {as_text(row.get("account_id")) for row in rows if as_text(row.get("account_id"))}
    return {
        "issuer_id": "CASH",
        "ticker": "CASH",
        "symbol": "CASH",
        "name": "Cash",
        "issuer_name": "Cash",
        "asset_class": "cash",
        "research_eligible": False,
        "fund_like": False,
        "nav": round(total or 0.0, 2),
        "market_value_base": round(total or 0.0, 2),
        "value_missing": value_missing,
        "isin": None,
        "sector": None,
        "exchange": None,
        "position_count": len(rows) or (1 if total else 0),
        "account_count": len(accounts),
    }


def _looks_like_company_name(value: str) -> bool:
    return bool(re.search(r"\s", as_text(value)))


def _identity_key(position: dict) -> str:
    for field in ("issuer_id", "symbol", "name"):
        value = as_text(position.get(field))
        if value:
            return value.casefold()
    return ""


def _research_exempt_issuers(portfolio: dict) -> set[str]:
    """Honour a sync-provided research-eligibility override.

    Some brokers classify exchange-traded funds, notes and commodity trusts as ``equity`` with
    no usable name, so a symbol cannot be told apart from an operating company. The latest
    sync may attach ``research_eligible`` or ``exempt_issuers`` metadata; when present it
    decides eligibility rather than guessing from the asset class. Unresolvable securities are
    excluded from *research-eligible* NAV and reported as a limitation, never researched as a
    company.
    """
    exempt: set[str] = set()
    rows = portfolio.get("exempt_issuers") or (portfolio.get("classification") or {}).get("exempt_issuers") or []
    for row in rows:
        key = as_text(row if isinstance(row, str) else row.get("symbol") or row.get("identifier") or "")
        if key:
            exempt.add(key.casefold())
    for position in portfolio.get("positions") or []:
        if not isinstance(position, dict) or position.get("research_eligible") is not False:
            continue
        if as_text(position.get("asset_class")).casefold() != "equity":
            continue
        key = _identity_key(position)
        if key:
            exempt.add(key)
    return exempt


def resolve_positions(portfolio: dict) -> list[dict]:
    """Resolve unique companies from a computed portfolio.

    Positions are grouped by normalized issuer identity (``issuer_id``, ISIN, name and
    symbol aliases).  Broker accounts and listings of the same company are merged so
    their base-currency values are summed once.  Funds/ETFs, cash, crypto, commodities
    and other non-company positions are kept in the totals but flagged as not
    research-eligible; a fund is never merged into a company even when its name matches
    an underlying holding.
    """
    positions = [position for position in (portfolio.get("positions") or []) if isinstance(position, dict)]
    prepared: list[tuple[dict, bool, str, bool, set[str]]] = []
    exempt = _research_exempt_issuers(portfolio)
    identities = _load_verified_identities()
    for index, raw_position in enumerate(positions):
        position = enrich_issuer_identity(raw_position, identities)
        asset_class = as_text(position.get("asset_class")).casefold() or "other"
        resolved = position.get("resolved_identity") if isinstance(position.get("resolved_identity"), dict) else {}
        non_company = bool(resolved.get("non_company_kind") or position.get("non_research_reason"))
        fund_like = _is_fund_like(position, asset_class) or non_company or _identity_key(position) in exempt
        eligible = False if non_company else _research_eligible(position, asset_class, fund_like)
        prepared.append((position, eligible, asset_class, fund_like, _position_aliases(position, eligible, asset_class, index)))
    groups = _union_groups([item[4] for item in prepared])
    resolved = [_merge_positions([prepared[index] for index in members], ordinal) for ordinal, members in enumerate(groups, start=1)]
    cash = _cash_position(portfolio)
    if cash is not None:
        resolved.append(cash)
    resolved.sort(key=lambda row: (-float(row.get("nav") or 0.0), row.get("issuer_id") or ""))
    return resolved


# --------------------------------------------------------------------------------------
# cached company-analysis reuse
# --------------------------------------------------------------------------------------


def _unwrap_analysis_document(document):
    """Return the embedded full analysis from a wrapper export, or the document itself.

    Supported wrappers are ``{"results": [analysis, ...]}`` (the multi-ticker export shape,
    whose first entry is the full analysis) and ``{"analysis": {...}}``. Unwrapping is
    recursive so a wrapper around a wrapper still resolves. ``None`` is returned when no
    embedded/full analysis object is present.
    """
    if not isinstance(document, dict):
        return None
    if "financial_package" in document or "company_inputs" in document:
        return document
    results = document.get("results")
    if isinstance(results, list):
        for item in results:
            unwrapped = _unwrap_analysis_document(item)
            if unwrapped is not None:
                return unwrapped
    embedded = document.get("analysis")
    if isinstance(embedded, dict):
        return _unwrap_analysis_document(embedded)
    return None


def _normalise_cik(value) -> str:
    digits = re.sub(r"\D", "", as_text(value))
    return digits.lstrip("0") or digits


def _analysis_ticker_of(analysis: dict) -> str:
    if not isinstance(analysis, dict):
        return ""
    identity = analysis.get("identity") or {}
    profile = analysis.get("profile") or {}
    market = analysis.get("market") or {}
    package = analysis.get("financial_package") or {}
    inputs = package.get("company_inputs") or {}
    for value in (analysis.get("ticker"), identity.get("ticker"), profile.get("ticker"), market.get("ticker"), inputs.get("ticker")):
        text = as_text(value)
        if text:
            return text
    tickers = identity.get("tickers") or profile.get("tickers") or []
    if isinstance(tickers, list):
        for value in tickers:
            if as_text(value):
                return as_text(value)
    return ""


def _analysis_as_of_dt(analysis: dict) -> datetime | None:
    if not isinstance(analysis, dict):
        return None
    parsed = _as_datetime(analysis.get("as_of"))
    if parsed is not None:
        return parsed
    point_in_time = analysis.get("point_in_time")
    if isinstance(point_in_time, dict):
        return _as_datetime(point_in_time.get("requested_as_of") or point_in_time.get("as_of"))
    return _as_datetime(point_in_time)


def _analysis_as_of_text(analysis: dict) -> str | None:
    parsed = _analysis_as_of_dt(analysis)
    return parsed.date().isoformat() if parsed is not None else (_date_text(analysis.get("as_of")) if isinstance(analysis, dict) else None)


def _analysis_schema_status(document) -> tuple[str, str]:
    """Classify a cached document as a current validated analysis or an explicit rejection.

    Returns ``(schema_status, reason)`` where ``schema_status`` is one of ``compatible``,
    ``incompatible_schema``, ``legacy_schema`` or ``superseded``. A compatible analysis is a
    full-schema document (``identity`` + ``market`` + ``financial_package``) or the equivalent
    known ``company_inputs`` shape, with a ticker and a parseable as-of. Legacy/incompatible
    documents are never silently treated as current validated research (WP2).
    """
    analysis = _unwrap_analysis_document(document)
    if analysis is None:
        return "incompatible_schema", "incompatible_schema: document is not a full company analysis"
    # Explicit superseded / legacy markers win over structural checks.
    status_texts: list[str] = []
    for value in (analysis.get("schema"), analysis.get("schema_version"), analysis.get("status")):
        if value is not None:
            status_texts.append(str(value).casefold())
    analysis_status = analysis.get("analysis_status")
    if isinstance(analysis_status, dict):
        for value in (analysis_status.get("status"), analysis_status.get("label")):
            if value is not None:
                status_texts.append(str(value).casefold())
    elif analysis_status is not None:
        status_texts.append(str(analysis_status).casefold())
    joined = " ".join(status_texts)
    if analysis.get("superseded") is True or analysis.get("superseded_by") or "superseded" in joined:
        return "superseded", "superseded: cached analysis is marked superseded and must not be treated as current"
    if analysis.get("legacy") is True or analysis.get("deprecated") is True or any(marker in joined for marker in ("legacy", "deprecated", "pre-7", "pre_7")):
        return "legacy_schema", "legacy_schema: cached analysis uses a legacy/deprecated schema"
    schema_version = analysis.get("schema_version") or analysis.get("analysis_schema_version") or analysis.get("schema")
    if schema_version is not None and str(schema_version).strip():
        try:
            from ..portfolio.contracts import _classify_schema  # pylint: disable=import-outside-toplevel

            version_status, version_reason = _classify_schema(str(schema_version))
            if version_status == "legacy":
                return "legacy_schema", f"legacy_schema: {version_reason}"
            if version_status == "incompatible":
                return "incompatible_schema", f"incompatible_schema: {version_reason}"
        except ImportError:
            pass
    identity = analysis.get("identity") if isinstance(analysis.get("identity"), dict) else {}
    market = analysis.get("market") if isinstance(analysis.get("market"), dict) else {}
    profile = analysis.get("profile") if isinstance(analysis.get("profile"), dict) else {}
    package = analysis.get("financial_package") if isinstance(analysis.get("financial_package"), dict) else {}
    has_package = bool(package)
    has_inputs = isinstance(analysis.get("company_inputs"), dict) or isinstance(package.get("company_inputs"), dict)
    if not _analysis_ticker_of(analysis):
        return "incompatible_schema", "incompatible_schema: cached analysis has no ticker identity"
    if _analysis_as_of_dt(analysis) is None:
        return "incompatible_schema", "incompatible_schema: cached analysis has no parseable as-of timestamp"
    if has_package and identity and market:
        return "compatible", ""
    if has_inputs and (identity or market or profile):
        return "compatible", ""
    missing = [label for label, present in (("identity", bool(identity)), ("market", bool(market)), ("financial_package", has_package or has_inputs)) if not present]
    return "incompatible_schema", f"incompatible_schema: cached analysis is missing required full-schema field(s): {', '.join(missing) or 'financial_package'}"


def _recover_specialized_valuation_inputs(analysis: dict) -> dict:
    """Try deterministic evidence recovery for a refused specialized valuation.

    Only already-acquired statements/profile evidence is used. If a specialized template was
    refused solely because its inputs were not assembled from available data, re-run the same
    valuation engine with those inputs and keep provenance. No assumptions are invented: when
    an input is absent the refusal remains, with the named missing input.
    """
    profile = analysis.get("profile") if isinstance(analysis.get("profile"), dict) else None
    package = analysis.get("financial_package") if isinstance(analysis.get("financial_package"), dict) else None
    valuation = analysis.get("valuation") if isinstance(analysis.get("valuation"), dict) else None
    if not profile or not package or not valuation or not profile.get("require_specialized"):
        return analysis
    if not isinstance(analysis.get("peers"), dict):
        # Publication eligibility is revalidated by the caller; do not replace a valuation
        # when the document lacks the rest of the schema required for that revalidation.
        return analysis
    from ..analysis.orchestrator import _acquire_specialized_inputs, _is_specialized_archetype

    research = analysis.get("research") if isinstance(analysis.get("research"), dict) else {}
    business_model = research.get("business_model") if isinstance(research.get("business_model"), dict) else {}
    candidates = (
        profile.get("specialized_archetype"),
        business_model.get("canonical_archetype"),
        business_model.get("classification"),
        profile.get("business_model"),
        profile.get("archetype"),
    )
    archetype = next((str(value) for value in candidates if _is_specialized_archetype(str(value or ""))), None)
    if not archetype:
        return analysis
    existing = {key: value for key, value in (profile.get("specialized_inputs") or {}).items() if value is not None} if isinstance(profile.get("specialized_inputs"), dict) else {}
    existing_reit = {key: value for key, value in (profile.get("reit_inputs") or {}).items() if value is not None} if isinstance(profile.get("reit_inputs"), dict) else {}
    if not profile.get("actuals") and isinstance(package.get("company_inputs"), dict):
        profile = {**profile, "actuals": (package.get("company_inputs") or {}).get("actuals") or {}}
        analysis["profile"] = profile
    assembled = _acquire_specialized_inputs(archetype, profile, package)
    assembled_inputs = {key: value for key, value in assembled.items() if value is not None and key != "reit_inputs"}
    assembled_reit = {key: value for key, value in (assembled.get("reit_inputs") or {}).items() if value is not None} if isinstance(assembled.get("reit_inputs"), dict) else {}
    merged_inputs = {**existing, **assembled_inputs}
    merged_reit = {**existing_reit, **assembled_reit}
    if merged_inputs == existing and merged_reit == existing_reit:
        return analysis
    previous_specialized = existing
    profile["specialized_inputs"] = merged_inputs
    if merged_reit:
        profile["reit_inputs"] = merged_reit
    try:
        from ..valuation.revaluation import recompute_analysis_valuation

        recomputed = recompute_analysis_valuation(analysis)
        new_valuation = recomputed.get("valuation")
        if isinstance(new_valuation, dict):
            new_valuation["automatic_recovery"] = {
                "performed": True,
                "action": "specialized_inputs_from_acquired_evidence",
                "archetype": archetype,
                "previous_specialized_inputs": sorted(previous_specialized),
                "before_base_value_per_share": recomputed.get("base_value_per_share_before"),
                "after_base_value_per_share": recomputed.get("base_value_per_share_after"),
                "note": "Deterministic revaluation from evidence already acquired; publication gates are revalidated afterwards.",
            }
            analysis["valuation"] = new_valuation
    except Exception:  # frozen inputs may be insufficient or the analysis may not be a replay document
        # Keep the original valuation/refusal if the frozen inputs are insufficient for revaluation.
        analysis["specialized_input_recovery"] = {
            "performed": False,
            "assembled_inputs": sorted(key for key, value in assembled.items() if value is not None),
            "note": "Specialized inputs were assembled but the frozen document lacked the inputs required for a safe deterministic revaluation.",
        }
    return analysis


def _revalidated_cached_analysis(analysis: dict, cache_root: str | Path | None = None) -> dict:
    """Refresh recovered financial evidence, completeness and deterministic eligibility for cached documents."""
    if not isinstance(analysis, dict):
        return analysis
    corrected = analysis
    recovery: dict = {}
    completeness: dict = {}
    try:
        from ..analysis.financial_reconciliation import prepare_financial_package_evidence  # pylint: disable=import-outside-toplevel
        from ..statements.inline_statements import assess_statement_completeness  # pylint: disable=import-outside-toplevel

        corrected, evidence_assessment = prepare_financial_package_evidence(
            analysis,
            cache_root=cache_root if cache_root is not None else Path(".cache/invest/analyze"),
        )
        recovery = evidence_assessment.get("recovery") or {}
        package = corrected.get("financial_package") if isinstance(corrected.get("financial_package"), dict) else None
        if package:
            valuation = corrected.get("valuation") if isinstance(corrected.get("valuation"), dict) else None
            completeness = assess_statement_completeness(package, valuation=valuation)
            package["completeness"] = completeness
            if recovery.get("executed"):
                corrected["financial_evidence_recovery"] = {
                    key: value
                    for key, value in recovery.items()
                    if key
                    in {
                        "executed",
                        "status",
                        "cutoff",
                        "cutoff_source",
                        "sec_facts_recovered",
                        "sec_companyfacts_zero_evidence",
                        "sec_companyfacts_rejected_zero_evidence",
                        "sec_companyfacts_applied",
                        "filing_text_claim_evidence",
                        "filing_text_numeric_observations",
                        "conflicts",
                        "notes",
                        "sec_cache_dir",
                        "filing_body",
                        "specialized_reit_evidence",
                    }
                }
    except (KeyError, TypeError, ValueError):
        corrected = analysis
        recovery = {}
        completeness = {}
    # Reconcile stored (possibly legacy) business-model labels against scoped own-business evidence
    # and canonical archetype. Incompatible labels are replaced with the canonical-derived label or
    # explicitly marked unclassified; the legacy label is preserved only as stored_classification.
    try:
        from ..analysis.classification import reconcile_business_model_classification  # pylint: disable=import-outside-toplevel

        research = corrected.get("research") if isinstance(corrected.get("research"), dict) else None
        business_model = research.get("business_model") if isinstance(research, dict) else None
        if isinstance(business_model, dict):
            reconciled = reconcile_business_model_classification(
                corrected.get("evidence") if isinstance(corrected.get("evidence"), list) else [],
                business_model,
                corrected.get("profile") if isinstance(corrected.get("profile"), dict) else None,
            )
            business_model["stored_classification"] = reconciled.get("stored_classification")
            business_model["classification"] = reconciled.get("classification")
            business_model["stored_tags"] = reconciled.get("stored_tags") or business_model.get("tags")
            business_model["tags"] = reconciled.get("tags") or []
            if reconciled.get("evidence_ids"):
                business_model["classification_evidence_ids"] = reconciled.get("evidence_ids")
            business_model["canonical_archetype"] = reconciled.get("canonical_archetype")
            business_model["canonical_evidence"] = reconciled.get("canonical_evidence")
            business_model["canonical_conflicts"] = reconciled.get("canonical_conflicts")
            business_model["classification_reconciliation"] = {
                "changed": reconciled.get("changed"),
                "stored_classification": reconciled.get("stored_classification"),
                "effective_classification": reconciled.get("effective_classification"),
                "canonical_archetype": reconciled.get("canonical_archetype"),
                "supporting_evidence": reconciled.get("supporting_evidence"),
                "conflict_count": len(reconciled.get("conflicts") or []),
                "source": reconciled.get("source"),
            }
    except (KeyError, TypeError, ValueError, AttributeError):
        pass
    corrected = _recover_specialized_valuation_inputs(corrected)
    if not (isinstance(corrected.get("profile"), dict) and isinstance(corrected.get("valuation"), dict) and isinstance(corrected.get("peers"), dict)):
        return corrected
    claims_rows = (completeness or {}).get("capital_claims") if isinstance(completeness, dict) else {}
    if isinstance(claims_rows, dict) and claims_rows:
        resolved_statuses = {
            "directly_verified",
            "independently_derived",
            "explicitly_zero",
            "verified_zero",
            "economically_inapplicable",
            "already_included_elsewhere",
            "evidence_bounded_immaterial",
            "independently_corroborated_absence",
        }
        unresolved_statuses = {
            "missing_unresolved",
            "missing_and_unresolved",
            "missing_immaterial",
            "unavailable_assumed_zero",
            "conflicting",
            "stale",
            "no_disclosure_detected",
            "incomplete_document_extraction",
            "unresolved_material_uncertainty",
        }
        profile = corrected.setdefault("profile", {})
        claims = profile.get("claims") if isinstance(profile.get("claims"), dict) else {}
        profile["claims"] = claims
        original_unresolved = [str(item) for item in (claims.get("unresolved_claims") or [])]
        statuses = claims.get("claim_statuses") if isinstance(claims.get("claim_statuses"), dict) else {}
        claims["claim_statuses"] = statuses
        recovered_claims: dict = {}
        remaining: list[str] = []
        claim_aliases = {
            "lease_claim": "lease_liabilities",
            "lease_obligations": "lease_liabilities",
            "total_debt": "financial_debt",
            "debt": "financial_debt",
            "other_long_term_liabilities": "other_claims",
        }
        profile_name_for_claim = {
            "lease_liabilities": "lease_claim",
            "minority_interest": "minority_interest",
            "preferred_stock": "preferred_stock",
            "short_term_investments": "short_term_investments",
        }
        priority_claims = {"minority_interest", "preferred_stock", "lease_liabilities", "short_term_investments"}

        def _apply_claim(item: str) -> None:
            canonical = claim_aliases.get(item, item)
            row = claims_rows.get(canonical)
            if isinstance(row, dict) and row.get("status") in resolved_statuses:
                value = row.get("value_m")
                if value is not None:
                    claims[item] = value
                statuses[item] = row.get("status")
                # Preserve issuer-specific evidence provenance (filing snippet / SEC tag) in the
                # profile so claim-bound revalidation can corroborate from profile evidence.
                evidence_record = None
                package_inputs = ((corrected.get("financial_package") or {}).get("company_inputs") or {}) if isinstance(corrected.get("financial_package"), dict) else {}
                for source_key in ("reconciliation_actuals", "actuals"):
                    source_actuals = package_inputs.get(source_key) if isinstance(package_inputs, dict) else None
                    source_evidence = source_actuals.get("claim_evidence") if isinstance(source_actuals, dict) else None
                    candidate = source_evidence.get(canonical) if isinstance(source_evidence, dict) else None
                    if isinstance(candidate, dict):
                        evidence_record = {
                            **candidate,
                            "status": row.get("status"),
                            "value_m": candidate.get("value_m") if candidate.get("value_m") is not None else value,
                        }
                        break
                if evidence_record is not None:
                    if not isinstance(claims.get("claim_evidence"), dict):
                        claims["claim_evidence"] = {}
                    claims["claim_evidence"][item] = evidence_record
                recovered_claims[item] = {
                    "status": row.get("status"),
                    "value_m": value,
                    "canonical_claim": row.get("canonical_claim"),
                    "economic_treatment": row.get("economic_treatment"),
                    "evidence_basis": row.get("evidence_basis"),
                    "overlap_assessment": row.get("overlap_assessment"),
                    "source": evidence_record.get("source") if evidence_record else row.get("source"),
                }
            else:
                if isinstance(row, dict) and row.get("status"):
                    statuses[item] = row.get("status")
                if item not in remaining:
                    remaining.append(item)

        for item in original_unresolved:
            _apply_claim(item)
        # Propagate newly unresolved priority claims into the profile (e.g., absence-based
        # evidence downgraded to no_disclosure_detected) so publication eligibility cannot
        # silently retain an earlier assumption.
        for claim_key in priority_claims:
            row = claims_rows.get(claim_key)
            if not isinstance(row, dict) or not row.get("status"):
                continue
            profile_item = profile_name_for_claim.get(claim_key, claim_key)
            if profile_item in remaining or profile_item in recovered_claims:
                continue
            if row.get("status") in resolved_statuses:
                # Senior claims resolved by issuer filing/SEC evidence must replace weak legacy
                # statuses (e.g. verified_fmp_alternative_zero) even when the frozen profile did
                # not list them as unresolved; otherwise revalidation cannot see the provenance.
                if claim_key in {"minority_interest", "preferred_stock"}:
                    _apply_claim(profile_item)
                continue
            if row.get("status") not in unresolved_statuses:
                continue
            # Prefer an existing legacy alias already present in profile unresolved list.
            if profile_item not in original_unresolved:
                claims[profile_item] = None
            statuses[profile_item] = row.get("status")
            remaining.append(profile_item)
        # Legacy cached peer metrics defaulted missing claim fields to 0.0; do not use those
        # unsupported zero peers as explicit-zero bounds for unresolved claims.
        peer_field_map = {
            "preferred_stock": "preferred_m",
            "minority_interest": "minority_m",
            "lease_claim": "leases_m",
            "lease_liabilities": "leases_m",
            "short_term_investments": "short_term_investments_m",
        }
        peers = corrected.get("peers") if isinstance(corrected.get("peers"), dict) else {}
        peer_metrics = peers.get("peer_metrics") if isinstance(peers.get("peer_metrics"), dict) else {}
        removed_legacy_peer_zeros: list[str] = []
        for item in remaining:
            field_name = peer_field_map.get(claim_aliases.get(item, item))
            if not field_name:
                continue
            for peer in peer_metrics.values():
                if not isinstance(peer, dict):
                    continue
                value = peer.get(field_name)
                if isinstance(value, (int, float)) and float(value) == 0.0:
                    peer[field_name] = None
                    removed_legacy_peer_zeros.append(field_name)
        if removed_legacy_peer_zeros:
            peer_notes = [str(n) for n in (peers.get("notes") or [])]
            peer_notes.append("legacy_peer_zero_claim_values_removed_for_unresolved_claims:" + ",".join(sorted(set(removed_legacy_peer_zeros))))
            peers["notes"] = peer_notes
            corrected.setdefault("financial_evidence_recovery", {})["legacy_peer_zero_claim_values_removed"] = sorted(set(removed_legacy_peer_zeros))
        changed = bool(recovered_claims) or remaining != original_unresolved
        if changed:
            claims["unresolved_claims"] = remaining
            claims["bridge_conditional"] = bool(remaining)
            claims["warnings"] = [str(w) for w in (claims.get("warnings") or []) if not any(item in w for item in recovered_claims)]
            valuation = corrected.get("valuation") or {}
            if isinstance(valuation, dict):
                valuation_unresolved = [str(item) for item in (valuation.get("unresolved_claims") or []) if item not in recovered_claims]
                for item in remaining:
                    if item not in valuation_unresolved:
                        valuation_unresolved.append(item)
                valuation["unresolved_claims"] = valuation_unresolved
                if isinstance(valuation.get("claims"), dict):
                    valuation_claims = valuation["claims"]
                    for item, record in recovered_claims.items():
                        if record.get("value_m") is not None:
                            valuation_claims[item] = record["value_m"]
                    valuation_claim_statuses = valuation_claims.get("claim_statuses")
                    if isinstance(valuation_claim_statuses, dict):
                        for item, record in recovered_claims.items():
                            if record.get("status"):
                                valuation_claim_statuses[item] = record.get("status")
                    valuation_claims["unresolved_claims"] = list(valuation_unresolved)
                    valuation_claims["bridge_conditional"] = bool(valuation_unresolved)
                    if not valuation_unresolved:
                        valuation_claims["valuation_status"] = "complete_claims_observed"
                        valuation_claims["warnings"] = [str(warning) for warning in (valuation_claims.get("warnings") or []) if not any(item in str(warning) for item in recovered_claims)]
                valuation["claim_bridge_conditional"] = bool(valuation_unresolved)
                if not valuation_unresolved:
                    valuation["valuation_status"] = "complete_claims_observed"
            if recovered_claims:
                # Revalue-before-unlock (Milestone 7.5.6 WP2 review): rebuild the
                # enterprise-to-equity bridge with the recovered claims through the
                # production bridge before any complete-claims status takes effect.
                # Enterprise values/forecast discounting are preserved; only
                # claim-bridge deltas move the equity value.  A blocked
                # recomputation keeps the bridge conditional (no forced unlock).
                base_equity_before = float((corrected.get("valuation") or {}).get("base_equity_value") or 0.0)
                bridge_recomputation: dict = {"executed": False, "blocked_reason": "recomputation_not_attempted"}
                valuation_for_bridge = corrected.get("valuation") if isinstance(corrected.get("valuation"), dict) else None
                if isinstance(valuation_for_bridge, dict):
                    try:
                        from ..analysis.financial_reconciliation import recompute_equity_bridge_after_claim_recovery  # pylint: disable=import-outside-toplevel

                        bridge_recomputation = recompute_equity_bridge_after_claim_recovery(
                            valuation_for_bridge,
                            recovered_claims,
                            reporting_to_valuation_rate=to_float(profile.get("reporting_to_valuation_rate")),
                            reporting_currency=as_text(profile.get("reporting_currency")) or None,
                            valuation_currency=as_text(profile.get("valuation_currency")) or as_text(valuation_for_bridge.get("valuation_currency")) or None,
                        )
                    except (KeyError, TypeError, ValueError):
                        bridge_recomputation = {"executed": False, "blocked_reason": "recomputation_failed"}
                    valuation_for_bridge["claim_bridge_recomputation"] = bridge_recomputation
                    if not bridge_recomputation.get("executed"):
                        # Do not force publication on a bridge we could not rebuild.
                        valuation_for_bridge["claim_bridge_conditional"] = True
                        valuation_for_bridge["valuation_status"] = "conditional_on_unresolved_claims"
                        if isinstance(valuation_for_bridge.get("claims"), dict):
                            valuation_for_bridge["claims"]["bridge_conditional"] = True
                            valuation_for_bridge["claims"]["valuation_status"] = "conditional_on_unresolved_claims"
                        profile_claims_block = profile.get("claims") if isinstance(profile.get("claims"), dict) else {}
                        profile_claims_block["bridge_conditional"] = True
                max_claim = max((abs(float(record.get("value_m") or 0.0)) for record in recovered_claims.values()), default=0.0)
                corrected.setdefault("financial_evidence_recovery", {})["claim_recovery_assessment"] = {
                    "recovered_claims": recovered_claims,
                    "remaining_unresolved_claims": remaining,
                    "max_recovered_claim_m": max_claim,
                    "max_recovered_claim_pct_of_base_equity": round(100.0 * max_claim / abs(base_equity_before), 4) if base_equity_before else None,
                    "materiality_threshold": 0.15,
                    "material_by_legacy_threshold": bool(base_equity_before and max_claim > 0.15 * abs(base_equity_before)),
                    "valuation_recomputed": bool(bridge_recomputation.get("executed")),
                    "claim_bridge_recomputation": bridge_recomputation,
                    "note": (
                        "Equity bridge rebuilt with recovered claims via the production _equity_bridge "
                        "(enterprise values/forecasts preserved; claim deltas only). Before/after components "
                        "and per-share values are in claim_bridge_recomputation; unchanged values are explained "
                        "there per claim (already included / corroborated absence / non-EV operating claim)."
                    ),
                }
    try:
        from ..analysis.revalidation import revalidate_components  # pylint: disable=import-outside-toplevel

        result = revalidate_components(corrected)
        final = result["corrected_document"]
        final["revalidation"] = {
            "executed": True,
            "function": "invest.analysis.revalidation.revalidate_components",
            "stale_metric_count": result["provenance"].get("stale_metric_count"),
            "translation_treatment": result["provenance"].get("translation_treatment"),
            "publication_blockers": result.get("publication_blockers"),
            "allocation_blockers": result.get("allocation_blockers"),
            "point_estimate_publishable": result["eligibility"].get("point_estimate_publishable"),
            "balance_sheet_reconciliation_grade": (completeness or {}).get("balance_sheet_reconciliation_grade"),
            "enterprise_valuation_ready": (completeness or {}).get("enterprise_valuation_ready"),
            "common_equity_bridge_ready": (completeness or {}).get("common_equity_bridge_ready"),
            "conventional_fcff_valuation_ready": (completeness or {}).get("conventional_fcff_valuation_ready"),
        }
        return final
    except (KeyError, TypeError, ValueError):
        return corrected


def _load_analysis_file(path: Path, cache_root: str | Path | None = None) -> dict | None:
    """Load a cached analysis file, unwrapping wrapper exports and validating compatibility.

    Only documents classified ``compatible`` by :func:`_analysis_schema_status` are returned;
    legacy/incompatible/superseded documents return ``None`` here and are surfaced through the
    library diagnostics instead of being silently reused. ``cache_root`` is forwarded to
    revalidation (evidence recovery reads per-ticker cache data there); callers that omit
    it keep the revalidator's default cache root.
    """
    try:
        document = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    analysis = _unwrap_analysis_document(document)
    if analysis is None:
        return None
    status, _reason = _analysis_schema_status(analysis)
    if status != "compatible":
        return None
    return _revalidated_cached_analysis(analysis, cache_root=cache_root)


def _filename_identity_text(path: Path) -> str:
    """Raw identity text implied by a cache filename/directory (no file read).

    Handles ``<TICKER>.json``, ``<ticker>_analysis.json``/``<ticker>-analysis.json``
    (any case) and ``<ticker>/analysis.json``. Malformed/uncanonical names simply
    yield whatever text they carry; callers must verify it against document
    content before trusting it (see ``_AnalysisLibrary``).
    """
    path = Path(path)
    if path.name.casefold() == "analysis.json":
        return path.parent.name
    stem = path.stem
    lowered = stem.casefold()
    for suffix in ("_analysis", "-analysis"):
        if lowered.endswith(suffix):
            stem = stem[: -len(suffix)]
            break
    return stem


def _filename_lookup_key(path: Path) -> tuple[str, str] | None:
    symbol = _normalise_symbol(_filename_identity_text(path))
    return ("symbol", symbol) if symbol else None


def _analysis_lookup_keys(document: dict, path: Path, *, include_filename: bool = True) -> set[tuple[str, str]]:
    keys: set[tuple[str, str]] = set()

    def add_symbol(value) -> None:
        symbol = _normalise_symbol(value)
        if symbol:
            keys.add(("symbol", symbol))

    def add_name(value) -> None:
        name = _normalise_name(value)
        if name:
            keys.add(("name", name))

    def add_isin(value) -> None:
        isin = as_text(value).upper()
        if isin:
            keys.add(("isin", isin))

    def add_company_id(value) -> None:
        company_id = as_text(value).casefold()
        if company_id:
            keys.add(("company_id", company_id))

    def add_cik(value) -> None:
        cik = _normalise_cik(value)
        if cik:
            keys.add(("cik", cik))

    def add_symbols(values) -> None:
        if isinstance(values, (list, tuple, set)):
            for value in values:
                add_symbol(value)
        elif values:
            add_symbol(values)

    identity = document.get("identity") or {}
    profile = document.get("profile") or {}
    market = document.get("market") or {}
    research = document.get("research") or {}
    package = document.get("financial_package") or {}
    inputs = package.get("company_inputs") or {}
    for value in (document.get("ticker"), identity.get("ticker"), profile.get("ticker"), market.get("ticker"), market.get("symbol"), inputs.get("ticker")):
        add_symbol(value)
    add_symbols(identity.get("tickers"))
    add_symbols(profile.get("tickers"))
    add_symbols(document.get("tickers"))
    for value in (
        document.get("company_name"),
        identity.get("name"),
        profile.get("name"),
        market.get("company_name"),
        research.get("company_name"),
        inputs.get("entity_name"),
        inputs.get("company_name"),
    ):
        add_name(value)
    for value in (identity.get("isin"), market.get("isin"), profile.get("isin"), document.get("isin")):
        add_isin(value)
    for value in (identity.get("company_id"), profile.get("company_id"), document.get("company_id")):
        add_company_id(value)
    for value in (identity.get("cik"), market.get("cik"), profile.get("cik"), document.get("cik")):
        add_cik(value)
    # Filename / cache-directory identity: ``<TICKER>.json`` exports and ``<ticker>/analysis.json``.
    if include_filename:
        filename_key = _filename_lookup_key(path)
        if filename_key is not None:
            keys.add(filename_key)
    return keys


def _issuer_lookup_keys(issuer: dict) -> list[tuple[str, str]]:
    """Verified-identity lookup keys for an issuer, in match-priority order.

    Order: ``company_id``/CIK/ISIN (verified identifiers), then ticker(s)/symbols
    (including the base before a listing suffix), then normalized exact names. Fuzzy
    name matching is handled separately by the library and never outranks these keys.
    """
    keys: list[tuple[str, str]] = []
    for value in (issuer.get("company_id"), (issuer.get("classification") or {}).get("company_id")):
        company_id = as_text(value).casefold()
        if company_id:
            keys.append(("company_id", company_id))
    for value in (issuer.get("cik"), (issuer.get("classification") or {}).get("cik")):
        cik = _normalise_cik(value)
        if cik:
            keys.append(("cik", cik))
    resolved = issuer.get("resolved_identity") if isinstance(issuer.get("resolved_identity"), dict) else {}
    for value in (
        issuer.get("canonical_cik"),
        resolved.get("canonical_cik"),
        (issuer.get("issuer_identifiers") or {}).get("cik"),
    ):
        cik = _normalise_cik(value)
        if cik:
            keys.append(("cik", cik))
    for raw in (
        issuer.get("isin"),
        (issuer.get("classification") or {}).get("isin"),
        (issuer.get("instrument") or {}).get("isin"),
    ):
        isin = as_text(raw).upper()
        if isin:
            keys.append(("isin", isin))

    def add_symbol(value) -> None:
        symbol = _normalise_symbol(value)
        if symbol:
            keys.append(("symbol", symbol))

    for value in (
        issuer.get("canonical_ticker"),
        resolved.get("canonical_ticker"),
        (issuer.get("issuer_identifiers") or {}).get("ticker"),
        issuer.get("ticker"),
        issuer.get("symbol"),
        issuer.get("issuer_id"),
    ):
        add_symbol(value)
    for field in ("tickers", "symbols", "issuer_aliases"):
        values = issuer.get(field)
        if isinstance(values, (list, tuple, set)):
            for value in values:
                add_symbol(value)
    for value in (
        issuer.get("canonical_name"),
        resolved.get("canonical_name"),
        (issuer.get("issuer_identifiers") or {}).get("name"),
        issuer.get("name"),
        issuer.get("issuer_name"),
        issuer.get("company_name"),
    ):
        name = _normalise_name(value)
        if name:
            keys.append(("name", name))
    return list(dict.fromkeys(keys))


def _issuer_is_fund_like(issuer: dict) -> bool:
    asset_class = as_text(issuer.get("asset_class")).casefold()
    if issuer.get("fund_like") is True:
        return True
    if _is_fund_like(issuer, asset_class):
        return True
    return any(_FUND_NAME_PATTERN.search(as_text(issuer.get(field))) for field in ("name", "issuer_name"))


def _doc_is_fund_like(document: dict) -> bool:
    names = _analysis_names(document)
    try:
        from .issuer_resolution import _is_fund_like_name

        if any(_is_fund_like_name(name) for name in names):
            return True
    except Exception:  # pragma: no cover - issuer_resolution is always importable in-tree
        pass
    return any(_FUND_NAME_PATTERN.search(name) for name in names)


def _analysis_names(document: dict) -> list[str]:
    if not isinstance(document, dict):
        return []
    identity = document.get("identity") or {}
    profile = document.get("profile") or {}
    market = document.get("market") or {}
    research = document.get("research") or {}
    package = document.get("financial_package") or {}
    inputs = package.get("company_inputs") or {}
    names = [
        as_text(document.get("company_name")),
        as_text(identity.get("name")),
        as_text(profile.get("name")),
        as_text(market.get("company_name")),
        as_text(research.get("company_name")),
        as_text(inputs.get("entity_name")),
        as_text(inputs.get("company_name")),
    ]
    return [name for name in dict.fromkeys(names) if name]


def _collect_analysis_files(root: Path | None, cache_root: Path | None) -> list[Path]:
    """Collect exported analyses plus ``<ticker>/analysis.json`` files under both roots."""
    collected: list[Path] = []
    seen: set[str] = set()

    def add(path: Path) -> None:
        try:
            key = str(path.resolve())
        except OSError:
            key = str(path)
        if key not in seen:
            seen.add(key)
            collected.append(path)

    if root and Path(root).is_dir():
        base = Path(root)
        for path in sorted(base.glob("*.json")):
            add(path)
        for path in sorted(base.glob("*/analysis.json")):
            add(path)
    if cache_root and Path(cache_root).is_dir():
        base = Path(cache_root)
        for path in sorted(base.glob("*/analysis.json")):
            if any(part.startswith("_") for part in path.relative_to(base).parts[:-1]):
                continue
            add(path)
        for path in sorted(base.glob("*_analysis.json")):
            add(path)
    return collected


def _document_quality(document: dict | None) -> tuple[int, int, int]:
    """Rank valid analyses by research completion before storage location or recency ties."""
    if not isinstance(document, dict):
        return (-1, 0, 0)
    from ..portfolio.research_outcomes import derive_outcome

    derived = derive_outcome(document)
    outcome_rank = {
        "allocation_eligible": 7,
        "published": 6,
        "diagnostic": 5,
        "refused": 4,
        "incomplete": 3,
        "statements_only": 2,
        "failed": 0,
        "missing": 0,
        "excluded": 0,
    }.get(derived.get("outcome"), 0)
    depth_rank = {"quick": 1, "standard": 2, "deep": 3}.get(as_text(document.get("research_depth")).casefold(), 0)
    calculation = 1 if derived.get("publication_evidence", {}).get("has_valuation_calculation") else 0
    return (outcome_rank, depth_rank, calculation)


def _venue_mic_of(container: dict) -> str | None:
    """MIC for a venue label/MIC carried on a position, identity record or analysis section."""
    if not isinstance(container, dict):
        return None
    from .issuer_resolution import VENUE_MICS, normalise_venue_to_mic

    known_mics = set(VENUE_MICS.values())
    mic = as_text(container.get("mic")).upper()
    if mic and mic in known_mics:
        return mic
    for field in ("exchange", "venue", "listing_exchange"):
        mapped = normalise_venue_to_mic(container.get(field))
        if mapped:
            return mapped
        raw = as_text(container.get(field)).upper()
        if raw and raw in known_mics:
            return raw
    return None


def _held_listing_facts(issuer: dict) -> dict:
    """Listing facts stated on the held row itself (broker listing data).

    Canonical identifiers copied from a verified-identity record are excluded
    from the raw identifier sets: they are the mapping under test, not
    independent corroboration for it.
    """
    issuer = issuer if isinstance(issuer, dict) else {}
    listings = [item for item in (issuer.get("listings") or []) if isinstance(item, dict)] if isinstance(issuer.get("listings"), list) else []
    instrument = issuer.get("instrument") if isinstance(issuer.get("instrument"), dict) else {}
    classification = issuer.get("classification") if isinstance(issuer.get("classification"), dict) else {}
    containers = [issuer, *listings, *([instrument] if instrument else [])]
    venue_mics: set[str] = set()
    trading_currencies: set[str] = set()
    isins: set[str] = set()
    for container in containers:
        mic = _venue_mic_of(container)
        if mic:
            venue_mics.add(mic)
        for field in ("trading_currency", "price_currency", "currency"):
            currency = as_text(container.get(field)).upper()
            if currency:
                trading_currencies.add(currency)
        isin = as_text(container.get("isin")).upper()
        if isin:
            isins.add(isin)
    symbols: set[str] = set()
    for value in (issuer.get("ticker"), issuer.get("symbol")):
        symbol = _normalise_symbol(value)
        if symbol:
            symbols.add(symbol)
    for item in listings:
        symbol = _normalise_symbol(item.get("symbol") or item.get("ticker"))
        if symbol:
            symbols.add(symbol)
    for value in issuer.get("broker_tickers") or []:
        symbol = _normalise_symbol(value)
        if symbol:
            symbols.add(symbol)
    names: set[str] = set()
    for field in ("name", "issuer_name"):
        name = _normalise_name(issuer.get(field))
        if name:
            names.add(name)
    company_ids: set[str] = set()
    for container in (issuer, classification):
        company_id = as_text(container.get("company_id")).casefold()
        if company_id:
            company_ids.add(company_id)
    ciks: set[str] = set()
    for container in (issuer, classification, instrument):
        cik = _normalise_cik(container.get("cik"))
        if cik:
            ciks.add(cik)
    resolved = issuer.get("resolved_identity") if isinstance(issuer.get("resolved_identity"), dict) else {}
    canonical_cik = _normalise_cik(issuer.get("canonical_cik") or resolved.get("canonical_cik"))
    if canonical_cik:
        ciks.discard(canonical_cik)
    resolved_identities = issuer.get("resolved_identities") if isinstance(issuer.get("resolved_identities"), list) else []
    records = [item for item in (issuer.get("resolved_identity"), *resolved_identities) if isinstance(item, dict)]
    return {
        "venue_mics": venue_mics,
        "trading_currencies": trading_currencies,
        "isins": isins,
        "symbols": symbols,
        "names": names,
        "company_ids": company_ids,
        "ciks": ciks,
        "records": records,
    }


def _verified_record_corroborates(record: dict, held_facts: dict, known_symbols: set[str]) -> bool:
    """Whether a validated identity record independently links the held listing.

    A record corroborates when its venue evidence matches the held venue, its
    listing symbol names the held local symbol (``MSF.DE``), or its canonical
    company name is a real legal name rather than the ticker restated.  A bare
    name/ticker lookup whose canonical name is just the held symbol does not.
    """
    if not isinstance(record, dict) or record.get("evidence_validated") is not True:
        return False
    mic = _venue_mic_of(record)
    if mic and mic in held_facts["venue_mics"]:
        return True
    listing_symbol = as_text(record.get("listing_symbol")).upper()
    if listing_symbol and any(listing_symbol.startswith(f"{symbol}.") for symbol in held_facts["symbols"] if symbol):
        return True
    canonical_name = _normalise_name(record.get("canonical_name"))
    folded_symbols = {str(symbol).casefold() for symbol in known_symbols} | {str(symbol).casefold() for symbol in held_facts["symbols"]}
    return bool(canonical_name and canonical_name.casefold() not in folded_symbols)


def _listing_identity_corroborated(held_facts: dict, entry: dict | None = None) -> bool:
    """Corroboration linking a held listing to a candidate (``entry``) or a bare SEC route.

    With a candidate: a shared ISIN/CIK/company_id, a shared distinct legal
    name, or a corroborating verified record whose canonical identity matches
    the candidate.  Without a candidate (paid SEC-ticker routing): a
    corroborating identifier stated on the held row, or a corroborating
    verified record.  Circular canonical identifiers are excluded upstream
    in :func:`_held_listing_facts`.
    """
    if entry is not None:
        if held_facts["isins"] & set(entry.get("isins") or set()):
            return True
        if held_facts["company_ids"] & set(entry.get("company_ids") or set()):
            return True
        if held_facts["ciks"] & set(entry.get("ciks") or set()):
            return True
        entry_tickers = set(entry.get("tickers") or set())
        entry_ciks = set(entry.get("ciks") or set())
        known_symbols = held_facts["symbols"] | entry_tickers
        folded_symbols = {str(symbol).casefold() for symbol in known_symbols}
        shared_names = held_facts["names"] & set(entry.get("names") or set())
        if any(name and name.casefold() not in folded_symbols for name in shared_names):
            return True
        for record in held_facts["records"]:
            if record.get("evidence_validated") is not True:
                continue
            canonical_cik = _normalise_cik(record.get("canonical_cik"))
            canonical_ticker = _normalise_symbol(record.get("canonical_ticker"))
            if canonical_cik and entry_ciks and canonical_cik not in entry_ciks:
                continue
            if not ((canonical_cik and canonical_cik in entry_ciks) or (canonical_ticker and canonical_ticker in entry_tickers)):
                continue
            if _verified_record_corroborates(record, held_facts, known_symbols):
                return True
        return False
    if held_facts["isins"] or held_facts["company_ids"] or held_facts["ciks"]:
        return True
    return any(_verified_record_corroborates(record, held_facts, held_facts["symbols"]) for record in held_facts["records"])


def _entry_sort_key(entry: dict) -> tuple:
    # Compatible first, then the most complete research (not merely the export directory),
    # then newest as-of. Exported and cache-root copies use the same validity rules.
    # Metadata entries carry a precomputed ``quality`` tuple (derived from the
    # transiently parsed document) so sorting never needs a retained body.
    as_of = entry.get("as_of_dt")
    timestamp = as_of.timestamp() if as_of is not None else float("-inf")
    quality = entry.get("quality")
    if quality is None:
        quality = _document_quality(entry.get("document"))
    outcome_rank, depth_rank, calculation = quality
    return (
        0 if entry.get("schema_status") == "compatible" else 1,
        -outcome_rank,
        -depth_rank,
        -calculation,
        0 if entry.get("source_kind") == "analyses_dir" else 1,
        -timestamp,
        str(entry.get("path")),
    )


class _AnalysisLibrary:
    """Lazy, metadata-first reader over exported analyses and the per-ticker cache.

    Indexes both ``analyses_dir`` (``*.json`` exports, including ``{results:[...]}``
    wrappers, and ``*/analysis.json``) and ``cache_root`` (``*/analysis.json`` plus
    ``*_analysis.json``). Matching uses verified identity keys first (company_id,
    CIK, ISIN, ticker/symbols including ``identity.tickers``, normalized exact
    name), then a conservative strong token-overlap fuzzy name match that requires
    a unique top candidate and never matches fund/ETF-like names.

    Memory contract: corpus entries are metadata only (identity keys, schema
    status, as-of, venue/currency, quality tuple, name tokens, file
    fingerprint) extracted from a transient parse whose body is discarded,
    one file at a time. Winner selection always runs over the full shared
    metadata index — every candidate (canonical or legacy-named) with an
    equal/higher-priority key competes — and only the winning candidate is
    revalidated, with its hydrated identity/PIT rechecked against the
    snapshot before reuse. Retained revalidated bodies are bounded to
    ``_MAX_RETAINED_ANALYSES`` (LRU). Share one library instance across
    workers/planning/execution (see ``_acquire_analyses(library=...)``)
    rather than constructing one per issuer: each instance otherwise
    re-decodes the corpus metadata.
    """

    def __init__(self, root: Path | None, cache_root: Path | None = None) -> None:
        self.root = Path(root) if root else None
        self.cache_root = Path(cache_root) if cache_root else None
        self._files = _collect_analysis_files(self.root, self.cache_root)
        # Bounded LRU of revalidated bodies (winners only); metadata for the
        # whole corpus is kept separately in ``_metadata`` and is small.
        self._loaded: OrderedDict[Path, dict | None] = OrderedDict()
        self._lock = threading.RLock()
        self._index: dict[tuple[str, str], list[dict]] | None = None
        self._entries: list[dict] = []
        self._metadata: dict[Path, dict] = {}
        try:
            self._root_resolved = self.root.resolve() if self.root is not None else None
        except OSError:
            self._root_resolved = self.root
        try:
            self._cache_root_resolved = self.cache_root.resolve() if self.cache_root is not None else None
        except OSError:
            self._cache_root_resolved = self.cache_root

    # -- loading ---------------------------------------------------------------
    def _load(self, path: Path) -> dict | None:
        """Load+revalidate one candidate document, retaining at most a bounded LRU of bodies."""
        with self._lock:
            if path in self._loaded:
                self._loaded.move_to_end(path)
                return self._loaded[path]
            document = _load_analysis_file(path, cache_root=self.cache_root)
            self._loaded[path] = document
            self._loaded.move_to_end(path)
            while len(self._loaded) > _MAX_RETAINED_ANALYSES:
                self._loaded.popitem(last=False)
            return document

    def _metadata_entry_for_path(self, path: Path) -> dict:
        """Metadata-only entry for one file: transient parse, body discarded, no revalidation.

        Identity/schema/as-of/quality facts are extracted from the parsed
        document and the parsed objects are released on return, so building
        metadata for off-target files never retains (or revalidates) their
        bodies. The winning candidate is revalidated lazily via :meth:`_load`.
        Content identity wins over filename identity: a filename symbol is
        only used as a lookup key when the document carries no symbol at all,
        so a misnamed file cannot masquerade as another issuer.
        """
        try:
            _stat_before = Path(path).stat()
            file_size, file_mtime_ns = _stat_before.st_size, _stat_before.st_mtime_ns
        except OSError:
            file_size, file_mtime_ns = None, None
        try:
            raw = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = None
        analysis = _unwrap_analysis_document(raw) if isinstance(raw, dict) else None
        document_for_keys = analysis or (raw if isinstance(raw, dict) else {})
        status, reason = _analysis_schema_status(raw) if isinstance(raw, dict) else ("incompatible_schema", "incompatible_schema: unreadable cached analysis document")
        source_kind = "analyses_dir"
        if self.cache_root is not None and self.root != self.cache_root:
            try:
                resolved = path.resolve()
                cache_resolved = self._cache_root_resolved or Path(self.cache_root).resolve()
                resolved.relative_to(cache_resolved)
                under_root = False
                if self.root is not None:
                    try:
                        resolved.relative_to(self._root_resolved or Path(self.root).resolve())
                        under_root = True
                    except ValueError:
                        under_root = False
                source_kind = "analyses_dir" if under_root else "cache_root"
            except (OSError, ValueError):
                pass
        identity = document_for_keys.get("identity") or {}
        profile = document_for_keys.get("profile") or {}
        try:
            from .issuer_resolution import _distinctive_tokens

            tokens: set[str] = set()
            for name in _analysis_names(document_for_keys):
                tokens |= _distinctive_tokens(name)
        except Exception:  # pragma: no cover - fallback to normalized names
            tokens = set()
            for name in _analysis_names(document_for_keys):
                tokens |= set(_normalise_name(name).split())
        economic_key = _normalise_cik(identity.get("cik") or profile.get("cik")) or as_text(identity.get("company_id") or profile.get("company_id")).casefold()
        ticker = _analysis_ticker_of(document_for_keys)
        if not economic_key:
            economic_key = _normalise_symbol(ticker) or (_normalise_name(_analysis_names(document_for_keys)[0]) if _analysis_names(document_for_keys) else str(path))
        if document_for_keys:
            lookup_keys = _analysis_lookup_keys(document_for_keys, path, include_filename=False)
            if not any(kind == "symbol" for kind, _value in lookup_keys):
                filename_key = _filename_lookup_key(path)
                if filename_key is not None:
                    lookup_keys.add(filename_key)
        else:
            lookup_keys = set()
        market = document_for_keys.get("market") if isinstance(document_for_keys.get("market"), dict) else {}
        venue_mics: set[str] = set()
        for container in (identity, market, profile):
            mic = _venue_mic_of(container if isinstance(container, dict) else {})
            if mic:
                venue_mics.add(mic)
        trading_currencies: set[str] = set()
        for container, currency_fields in (
            (market, ("price_currency", "trading_currency", "currency")),
            (identity, ("price_currency", "trading_currency")),
            (profile, ("price_currency", "trading_currency")),
        ):
            if not isinstance(container, dict):
                continue
            for field in currency_fields:
                currency = as_text(container.get(field)).upper()
                if currency:
                    trading_currencies.add(currency)
        # Quality was historically derived from the unwrapped analysis (or None);
        # keep that exact basis so incompatible-entry ordering is unchanged.
        quality = _document_quality(analysis) if analysis is not None else (-1, 0, 0)
        entry = {
            "path": path,
            "document": None,
            "quality": quality,
            "schema_status": status,
            "reason": reason,
            "reason_code": status if status != "compatible" else None,
            "as_of_dt": _analysis_as_of_dt(document_for_keys),
            "as_of_text": _analysis_as_of_text(document_for_keys),
            "ticker": ticker,
            "keys": lookup_keys,
            "ciks": {_normalise_cik(value) for kind, value in lookup_keys if kind == "cik"},
            "tickers": {value for kind, value in lookup_keys if kind == "symbol"},
            "isins": {value for kind, value in lookup_keys if kind == "isin"},
            "company_ids": {value for kind, value in lookup_keys if kind == "company_id"},
            "names": {value for kind, value in lookup_keys if kind == "name"},
            "venue_mics": venue_mics,
            "trading_currencies": trading_currencies,
            "name_tokens": tokens,
            "fund_like": _doc_is_fund_like(document_for_keys) if document_for_keys else False,
            "source_kind": source_kind,
            "economic_key": economic_key,
            "file_size": file_size,
            "file_mtime_ns": file_mtime_ns,
        }
        # Release the transiently parsed document before returning metadata.
        del raw, analysis, document_for_keys
        return entry

    # Back-compatible alias: entries are metadata-only (see above).
    def _entry_for_path(self, path: Path) -> dict:
        return self._metadata_entry_for_path(path)

    def _get_metadata(self, path: Path) -> dict:
        with self._lock:
            entry = self._metadata.get(path)
            if entry is None:
                entry = self._metadata_entry_for_path(path)
                self._metadata[path] = entry
                self._entries.append(entry)
            return entry

    def _snapshot_changed_for(self, path: Path) -> bool:
        """True when a file's size/mtime no longer matches its metadata snapshot."""
        entry = self._metadata.get(path)
        if entry is None or entry.get("file_size") is None:
            return False
        try:
            current = Path(path).stat()
        except OSError:
            return True
        return current.st_size != entry.get("file_size") or current.st_mtime_ns != entry.get("file_mtime_ns")

    def _evict_loaded(self, path: Path) -> None:
        with self._lock:
            self._loaded.pop(path, None)

    def _ensure_index(self) -> dict[tuple[str, str], list[dict]]:
        if self._index is not None:
            return self._index
        with self._lock:
            if self._index is not None:
                return self._index
            entries = [self._get_metadata(path) for path in self._files]
            entries.sort(key=_entry_sort_key)
            index: dict[tuple[str, str], list[dict]] = {}
            for entry in entries:
                for key in entry["keys"]:
                    index.setdefault(key, []).append(entry)
            self._entries = entries
            self._index = index
            return self._index

    def diagnostics(self) -> dict:
        """Index statistics for research planning (counts only, no bodies retained).

        Building the metadata index is transient (each file is parsed once and
        its body discarded; nothing is revalidated or retained here), so the
        counts below never hold analysis documents in memory.
        """
        self._ensure_index()
        rejected: dict[str, int] = {}
        compatible = 0
        for entry in self._entries:
            if entry["schema_status"] == "compatible":
                compatible += 1
            else:
                rejected[entry["schema_status"]] = rejected.get(entry["schema_status"], 0) + 1
        return {
            "files_indexed": len(self._entries),
            "compatible_files": compatible,
            "rejected_files": rejected,
            "files_collected": len(self._files),
            "index_complete": self._index is not None,
            "retained_bodies": len(self._loaded),
        }

    # -- candidate gathering -----------------------------------------------------
    _BASIS_BY_KIND = {"company_id": "company_id", "cik": "cik", "isin": "isin", "symbol": "ticker", "name": "exact_name"}

    def _gather_candidates(
        self,
        issuer_keys: list[tuple[str, str]],
        entries_for_key,
        *,
        cache_root_only: bool = False,
    ) -> list[tuple[dict, str, float | None, int]]:
        """Candidates in original order: issuer-key priority, then _entry_sort_key within a key.

        ``entries_for_key(key, basis_index)`` yields metadata entries for that key
        (already preference-sorted where the caller can guarantee it). Each entry
        is kept once, under its earliest matching issuer key.
        """
        seen: set[Path] = set()
        gathered: list[tuple[dict, str, float | None, int]] = []
        for basis_index, key in enumerate(issuer_keys):
            basis = self._BASIS_BY_KIND.get(key[0], key[0])
            matched = [entry for entry in entries_for_key(key, basis_index) if entry["path"] not in seen]
            matched.sort(key=_entry_sort_key)
            for entry in matched:
                if cache_root_only and entry.get("source_kind") != "cache_root":
                    continue
                seen.add(entry["path"])
                gathered.append((entry, basis, None, basis_index))
        return gathered

    def _full_candidates(
        self,
        issuer_keys: list[tuple[str, str]],
        *,
        cache_root_only: bool = False,
    ) -> list[tuple[dict, str, float | None, int]]:
        index = self._ensure_index()
        return self._gather_candidates(issuer_keys, lambda key, _i: index.get(key, []), cache_root_only=cache_root_only)

    # -- matching --------------------------------------------------------------
    @staticmethod
    def _candidate_summary(entry: dict, basis: str | None, fuzzy_score: float | None = None) -> dict:
        return {
            "path_label": entry["path"].name if entry["path"].name != "analysis.json" else f"{entry['path'].parent.name}/analysis.json",
            "source_kind": entry["source_kind"],
            "ticker": entry["ticker"] or None,
            "cache_match_basis": basis,
            "schema_status": entry["schema_status"],
            "reason_code": entry["reason_code"],
            "analysis_as_of": entry["as_of_text"],
            "fuzzy_score": round(fuzzy_score, 4) if fuzzy_score is not None else None,
        }

    def _select(self, candidates: list[tuple[dict, str, float | None]], as_of_dt: datetime | None) -> tuple[dict | None, dict]:
        """Pick the best compatible, point-in-time-valid candidate or explain the refusal."""
        if not candidates:
            return None, {"reason_code": "no_match", "detail": "no cached analysis matched this issuer"}
        # Candidate order encodes match priority (verified keys before symbols/names,
        # fuzzy rank), and entries within a key are already preference-sorted.
        ordered = list(candidates)
        compatible = [item for item in ordered if item[0]["schema_status"] == "compatible"]
        if compatible:
            if as_of_dt is not None:
                _date_only_cutoff = as_of_dt.hour == 0 and as_of_dt.minute == 0 and as_of_dt.second == 0 and as_of_dt.microsecond == 0
                current = [item for item in compatible if item[0]["as_of_dt"] is None or (item[0]["as_of_dt"].date() <= as_of_dt.date() if _date_only_cutoff else item[0]["as_of_dt"] <= as_of_dt)]
                if current:
                    entry, basis, score = current[0]
                    return entry, {"reason_code": None, "basis": basis, "fuzzy_score": score, "matched": True, "detail": ""}
                entry, basis, score = compatible[0]
                return None, {
                    "reason_code": "point_in_time_refused",
                    "basis": basis,
                    "fuzzy_score": score,
                    "matched": True,
                    "detail": f"point_in_time_refused: cached analysis dated {entry['as_of_text']} is later than the requested as-of; point-in-time reuse refused.",
                }
            entry, basis, score = compatible[0]
            return entry, {"reason_code": None, "basis": basis, "fuzzy_score": score, "matched": True, "detail": ""}
        entry, basis, score = ordered[0]
        return None, {"reason_code": entry["reason_code"] or entry["schema_status"], "basis": basis, "fuzzy_score": score, "matched": True, "detail": entry["reason"]}

    @staticmethod
    def _identity_conflict(issuer: dict, entry: dict) -> bool:
        """Reject a cache candidate contradicting verified identity or the held listing.

        Verified canonical CIK/ticker mismatches are conflicts (existing path).
        Additionally, a ticker-only match whose listing venue or trading
        currency demonstrably differs from the held listing is a conflict
        unless a corroborating identifier (shared ISIN/CIK/company_id, a
        distinct legal name, or a venue-backed verified record) links them.
        Unverified issuers without such mismatch evidence are not rejected:
        unknown venue/currency on either side never conflicts.
        """
        if issuer.get("identity_verified") is True:
            resolved = issuer.get("resolved_identity") if isinstance(issuer.get("resolved_identity"), dict) else {}
            canonical_cik = _normalise_cik(issuer.get("canonical_cik") or resolved.get("canonical_cik"))
            canonical_ticker = _normalise_symbol(issuer.get("canonical_ticker") or resolved.get("canonical_ticker"))
            candidate_ciks = entry.get("ciks") or set()
            candidate_tickers = entry.get("tickers") or set()
            if canonical_cik:
                if candidate_ciks:
                    if canonical_cik not in candidate_ciks:
                        return True
                elif canonical_ticker and candidate_tickers and canonical_ticker not in candidate_tickers:
                    return True
            elif canonical_ticker and candidate_tickers and canonical_ticker not in candidate_tickers and not candidate_ciks:
                return True
        held_facts = _held_listing_facts(issuer)
        if not held_facts["venue_mics"] and not held_facts["trading_currencies"]:
            return False
        venue_mismatch = bool(
            held_facts["venue_mics"] and entry.get("venue_mics") and held_facts["venue_mics"].isdisjoint(entry["venue_mics"])
        )
        currency_mismatch = bool(
            held_facts["trading_currencies"]
            and entry.get("trading_currencies")
            and held_facts["trading_currencies"].isdisjoint(entry["trading_currencies"])
        )
        if not (venue_mismatch or currency_mismatch):
            return False
        return not _listing_identity_corroborated(held_facts, entry)

    def lookup(self, issuer: dict, as_of_dt: datetime | None = None, *, cache_root_only: bool = False) -> dict:
        """Resolve an issuer to a cached analysis with full match/rejection diagnostics.

        Winner selection always runs over the full shared metadata index
        (built once per library, one transient decode per file): every
        candidate sharing an equal/higher-priority issuer key competes,
        regardless of filename canonicity. Only the winner is revalidated,
        and hydration fails closed if the file changed after its metadata
        snapshot (see :meth:`_result`). ``cache_root_only`` restricts
        candidates to cache-root entries and is used only by the
        shared-library cache fallback.
        """
        if isinstance(issuer.get("identity_conflict"), dict) or issuer.get("identity_status") == "conflict":
            conflict = issuer.get("identity_conflict") if isinstance(issuer.get("identity_conflict"), dict) else {}
            verdict = {
                "reason_code": "identity_conflict",
                "basis": None,
                "fuzzy_score": None,
                "matched": False,
                "detail": conflict.get("detail") or "identity_conflict: conflicting verified issuer identifiers; cached research reuse refused",
            }
            return self._result(issuer, None, verdict, [])
        issuer_keys = _issuer_lookup_keys(issuer)

        def exact_result(candidates4: list[tuple[dict, str, float | None, int]]):
            """Result for exact-key candidates, or None when there are none."""
            candidates = [(entry, basis, score) for entry, basis, score, _idx in candidates4]
            usable = [item for item in candidates if not self._identity_conflict(issuer, item[0])]
            if candidates and not usable:
                conflict_verdict = {
                    "reason_code": "identity_conflict",
                    "basis": candidates[0][1],
                    "fuzzy_score": None,
                    "matched": True,
                    "detail": (
                        "identity_conflict: cached candidates belong to a different issuer than the verified holding identity"
                        if issuer.get("identity_verified") is True
                        else "identity_conflict: ticker-only cached candidate(s) conflict with the held listing "
                        "venue/trading currency and no corroborating identifier or verified issuer mapping links them"
                    ),
                }
                return self._result(issuer, None, conflict_verdict, candidates, as_of_dt)
            if not usable:
                return None
            chosen, verdict = self._select(usable, as_of_dt)
            return self._result(issuer, chosen, verdict, usable, as_of_dt)

        candidates4 = self._full_candidates(issuer_keys, cache_root_only=cache_root_only)
        if candidates4:
            return exact_result(candidates4)
        # Conservative fuzzy name match: strong, unique, never fund-like.
        if _issuer_is_fund_like(issuer):
            verdict_fund = {
                "reason_code": "fund_like_no_company_research",
                "basis": None,
                "fuzzy_score": None,
                "matched": False,
                "detail": "fund/ETF-like issuer is never fuzzy-matched to a company analysis",
            }
            return self._result(issuer, None, verdict_fund, [])
        verdict = self._fuzzy_candidates(issuer, as_of_dt, cache_root_only=cache_root_only)
        if verdict is None:
            return self._result(issuer, None, {"reason_code": "no_match", "basis": None, "fuzzy_score": None, "matched": False, "detail": "no cached analysis matched this issuer"}, [])
        chosen, info, fuzzy_candidates = verdict
        return self._result(issuer, chosen, info, fuzzy_candidates, as_of_dt)

    def _hydration_rejection(self, issuer: dict, chosen: dict, verdict: dict, candidates: list, reason_code: str, detail: str) -> dict:
        """Fail-closed result for a winner whose hydration cannot be trusted."""
        return {
            "analysis": None,
            "path": chosen["path"],
            "source": str(chosen["path"]),
            "source_kind": chosen["source_kind"],
            "cache_match_basis": verdict.get("basis"),
            "schema_status": chosen["schema_status"],
            "reason_code": reason_code,
            "reason": detail,
            "analysis_as_of": chosen["as_of_text"],
            "fuzzy_score": verdict.get("fuzzy_score"),
            "matched": True,
            "candidates": [self._candidate_summary(entry, basis, score) for entry, basis, score in candidates[:5]],
        }

    def _result(self, issuer: dict, chosen: dict | None, verdict: dict, candidates: list, as_of_dt: datetime | None = None) -> dict:
        if chosen is not None:
            # Fail closed on any file change after the metadata snapshot: the
            # indexed identity/as-of/selection no longer describe the file.
            if self._snapshot_changed_for(chosen["path"]):
                self._evict_loaded(chosen["path"])
                return self._hydration_rejection(
                    issuer,
                    chosen,
                    verdict,
                    candidates,
                    "cache_snapshot_changed",
                    "cache_snapshot_changed: cached analysis file changed after indexing; refusing stale snapshot reuse",
                )
            analysis = self._load(chosen["path"])
            if analysis is None:
                # Metadata said compatible but revalidation/load failed (e.g. the
                # file changed after indexing). Never fabricate a body: report
                # an explicit rejection for the chosen candidate instead.
                return self._hydration_rejection(
                    issuer,
                    chosen,
                    verdict,
                    candidates,
                    chosen["reason_code"] or "incompatible_schema",
                    chosen["reason"] or "incompatible_schema: cached analysis could not be loaded and revalidated",
                )
            # Recheck hydrated identity/PIT against the snapshot and issuer:
            # catches same-stat content swaps and revalidation drift.
            hydrated_keys = _analysis_lookup_keys(analysis, chosen["path"], include_filename=False)
            if not any(kind == "symbol" for kind, _value in hydrated_keys):
                filename_key = _filename_lookup_key(chosen["path"])
                if filename_key is not None:
                    hydrated_keys.add(filename_key)
            snapshot_changed_detail = "cache_snapshot_changed: hydrated analysis identity differs from indexed snapshot; refusing reuse"
            if not (hydrated_keys & set(chosen.get("keys") or set())):
                return self._hydration_rejection(issuer, chosen, verdict, candidates, "cache_snapshot_changed", snapshot_changed_detail)
            if verdict.get("basis") in ("ticker", "cik", "isin", "company_id", "exact_name") and not (hydrated_keys & set(_issuer_lookup_keys(issuer))):
                return self._hydration_rejection(issuer, chosen, verdict, candidates, "cache_snapshot_changed", snapshot_changed_detail)
            identity = analysis.get("identity") if isinstance(analysis.get("identity"), dict) else {}
            profile = analysis.get("profile") if isinstance(analysis.get("profile"), dict) else {}
            market = analysis.get("market") if isinstance(analysis.get("market"), dict) else {}
            hydrated_venue_mics: set[str] = set()
            for container in (identity, market, profile):
                mic = _venue_mic_of(container)
                if mic:
                    hydrated_venue_mics.add(mic)
            hydrated_currencies: set[str] = set()
            for container, currency_fields in (
                (market, ("price_currency", "trading_currency", "currency")),
                (identity, ("price_currency", "trading_currency")),
                (profile, ("price_currency", "trading_currency")),
            ):
                for field in currency_fields:
                    currency = as_text(container.get(field)).upper()
                    if currency:
                        hydrated_currencies.add(currency)
            hydrated_entry = {
                "keys": hydrated_keys,
                "ciks": {_normalise_cik(value) for kind, value in hydrated_keys if kind == "cik"},
                "tickers": {value for kind, value in hydrated_keys if kind == "symbol"},
                "isins": {value for kind, value in hydrated_keys if kind == "isin"},
                "company_ids": {value for kind, value in hydrated_keys if kind == "company_id"},
                "names": {value for kind, value in hydrated_keys if kind == "name"},
                "venue_mics": hydrated_venue_mics,
                "trading_currencies": hydrated_currencies,
            }
            if self._identity_conflict(issuer, hydrated_entry):
                return self._hydration_rejection(
                    issuer,
                    chosen,
                    verdict,
                    candidates,
                    "identity_conflict",
                    (
                        "identity_conflict: hydrated cached candidate belongs to a different issuer than the verified holding identity"
                        if issuer.get("identity_verified") is True
                        else "identity_conflict: hydrated ticker-only candidate conflicts with the held listing "
                        "venue/trading currency and no corroborating identifier links them"
                    ),
                )
            if as_of_dt is not None and not _analysis_is_current(analysis, as_of_dt):
                return self._hydration_rejection(
                    issuer,
                    chosen,
                    verdict,
                    candidates,
                    "point_in_time_refused",
                    f"point_in_time_refused: hydrated cached analysis dated {_analysis_as_of_text(analysis)} is later than the requested as-of; point-in-time reuse refused.",
                )
            return {
                "analysis": analysis,
                "path": chosen["path"],
                "source": str(chosen["path"]),
                "source_kind": chosen["source_kind"],
                "cache_match_basis": verdict.get("basis"),
                "schema_status": chosen["schema_status"],
                "reason_code": verdict.get("reason_code"),
                "reason": verdict.get("detail") or None,
                "analysis_as_of": chosen["as_of_text"],
                "fuzzy_score": verdict.get("fuzzy_score"),
                "matched": True,
                "candidates": [self._candidate_summary(entry, basis, score) for entry, basis, score in candidates[:5]],
            }
        entry = candidates[0][0] if candidates else None
        basis = verdict.get("basis") or (candidates[0][1] if candidates else None)
        return {
            "analysis": None,
            "path": entry["path"] if entry else None,
            "source": str(entry["path"]) if entry else None,
            "source_kind": entry["source_kind"] if entry else None,
            "cache_match_basis": basis,
            "schema_status": entry["schema_status"] if entry else None,
            "reason_code": verdict.get("reason_code"),
            "reason": verdict.get("detail") or None,
            "analysis_as_of": entry["as_of_text"] if entry else None,
            "fuzzy_score": verdict.get("fuzzy_score"),
            "matched": bool(verdict.get("matched")),
            "candidates": [self._candidate_summary(e, b, s) for e, b, s in candidates[:5]],
        }

    def _fuzzy_candidates(self, issuer: dict, as_of_dt: datetime | None, *, cache_root_only: bool = False):
        try:
            from .issuer_resolution import _distinctive_tokens
        except Exception:  # pragma: no cover
            return None
        issuer_tokens: set[str] = set()
        for value in (issuer.get("name"), issuer.get("issuer_name"), issuer.get("company_name")):
            issuer_tokens |= _distinctive_tokens(value)
        if not issuer_tokens:
            return None
        # Best entry per economic issuer (compatible entries preferred inside a group).
        groups: dict[str, tuple[dict, float, float]] = {}
        for entry in self._entries:
            if cache_root_only and entry.get("source_kind") != "cache_root":
                continue
            if entry["fund_like"]:
                continue
            cand_tokens = entry["name_tokens"]
            if not cand_tokens:
                continue
            shared = issuer_tokens & cand_tokens
            if not shared:
                continue
            overlap_issuer = len(shared) / len(issuer_tokens)
            overlap_cand = len(shared) / len(cand_tokens)
            # Strong match: most of the queried name is covered, at least half of the
            # candidate's distinctive tokens are shared, and a single shared token is
            # only enough for an exact one-token brand.
            if overlap_issuer < 0.8 or overlap_cand < 0.5:
                continue
            if len(shared) < 2 and overlap_issuer < 0.99:
                continue
            score = overlap_issuer
            group_key = entry["economic_key"]
            current = groups.get(group_key)
            candidate_rank = (entry["schema_status"] == "compatible", score, overlap_cand)
            if current is None or candidate_rank > (current[0]["schema_status"] == "compatible", current[1], current[2]):
                groups[group_key] = (entry, score, overlap_cand)
        if not groups:
            return None
        ranked = sorted(groups.values(), key=lambda item: (-item[1], -item[2], str(item[0]["path"])))
        _top_entry, top_score, _top_cand = ranked[0]
        if len(ranked) > 1 and ranked[1][1] >= top_score - 1e-9:
            tied = [(entry, "fuzzy_name", score) for entry, score, _ in ranked if score >= top_score - 1e-9]
            verdict_ambiguous = {
                "reason_code": "ambiguous_name",
                "basis": "fuzzy_name",
                "fuzzy_score": top_score,
                "matched": True,
                "detail": "ambiguous_name: multiple cached issuers match this name equally strongly; fuzzy match refused",
            }
            return None, verdict_ambiguous, tied
        candidates = [(entry, "fuzzy_name", score) for entry, score, _ in ranked[:5]]
        chosen, verdict = self._select(candidates, as_of_dt)
        verdict["basis"] = verdict.get("basis") or "fuzzy_name"
        return chosen, verdict, candidates

    def get(self, issuer: dict) -> tuple[dict | None, Path | None]:
        """Back-compatible accessor returning the best compatible cached analysis."""
        result = self.lookup(issuer)
        return result["analysis"], result["path"] if result["analysis"] is not None else None

    def _build_index(self) -> dict[tuple[str, str], list[dict]]:
        return self._ensure_index()


def _direct_cache_doc_matches(document: dict, lookup_name: str, path: Path) -> bool:
    """Verify a direct cache candidate really belongs to the requested identity.

    Content keys (excluding filename identity) must intersect the stub keys
    for ``lookup_name``; a compatible document always carries a content
    ticker/name, so a misnamed directory/file cannot return another issuer's
    analysis under this ticker.
    """
    stub: dict = {"name": lookup_name} if not _looks_like_ticker(lookup_name) else {"ticker": lookup_name}
    stub_keys = set(_issuer_lookup_keys(stub))
    if not stub_keys:
        return False
    content_keys = _analysis_lookup_keys(document, path, include_filename=False)
    return bool(content_keys & stub_keys)


def _analysis_from_cache_root(
    cache_root: Path | None,
    ticker: str,
    library: _AnalysisLibrary | None = None,
) -> tuple[dict | None, Path | None]:
    """Cache-root fallback for one ticker/name, reusing ``library`` when supplied.

    Direct ``<ticker>/analysis.json`` / ``<ticker>_analysis.json`` candidates are
    tried first (content-verified), then an index scan by verified identity
    keys. When a shared ``library`` is supplied it is used for both steps, so
    a per-miss fallback never rebuilds a second corpus library; cache-root
    entries only are considered in the scan, preserving previous provenance.
    """
    if cache_root is None or not ticker:
        return None, None
    root = Path(cache_root)
    lookup_name = as_text(ticker)
    candidates = (root / lookup_name.casefold() / "analysis.json", root / f"{lookup_name.casefold()}_analysis.json")
    for path in candidates:
        if path.is_file():
            if library is not None:
                # Direct candidates are read fresh: never serve a body cached
                # before a post-snapshot file change.
                if library._snapshot_changed_for(path):
                    library._evict_loaded(path)
                document = library._load(path)
            else:
                document = _load_analysis_file(path)
            if document is not None and _direct_cache_doc_matches(document, lookup_name, path):
                return document, path
    issuer: dict = {"name": lookup_name} if not _looks_like_ticker(lookup_name) else {"ticker": lookup_name}
    if library is not None:
        result = library.lookup(issuer, cache_root_only=True)
    else:
        standalone = _AnalysisLibrary(None, cache_root=root)
        result = standalone.lookup(issuer)
    if result["analysis"] is not None:
        return result["analysis"], result["path"]
    return None, None


def _analysis_is_current(analysis: dict, as_of_dt: datetime | None) -> bool:
    if as_of_dt is None:
        return True
    analysis_as_of = _analysis_as_of_dt(analysis)
    if analysis_as_of is None:
        return True
    if as_of_dt.hour == 0 and as_of_dt.minute == 0 and as_of_dt.second == 0 and as_of_dt.microsecond == 0:
        # Portfolio research cutoffs are calendar dates; a date-only cutoff includes analyses
        # performed on that calendar date (their evidence still honours the timestamped cutoff).
        return analysis_as_of.date() <= as_of_dt.date()
    return analysis_as_of <= as_of_dt


def _looks_like_ticker(value: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.\-]{0,14}", as_text(value)))


def _governance_block(issuer: dict, analysis: dict, cache_root: Path, as_of_text: str, skip_governance: bool, offline: bool) -> dict | None:
    if skip_governance or offline:
        return None
    ticker = as_text(analysis.get("ticker") or issuer.get("ticker") or issuer.get("issuer_id"))
    if not ticker:
        return None
    target = Path(cache_root) / ticker.casefold()
    target.mkdir(parents=True, exist_ok=True)
    try:
        from .governance_fetch import acquire_governance

        return _fetch_governance(acquire_governance, analysis, target, as_of_text)
    except Exception as exc:  # pragma: no cover - defensive around optional network acquisition
        return {"limitations": [f"governance acquisition unavailable: {type(exc).__name__}: {exc}"]}


def _join_note(note: str, limitation: str | None) -> str:
    return f"{note} {limitation}" if limitation else note


def _issuer_http(cache_root: Path):
    from ..config import load_dotenv, sec_user_agent
    from ..data.http import CachedHttpClient

    load_dotenv()
    target = Path(cache_root) / "_sec_acq"
    target.mkdir(parents=True, exist_ok=True)
    return CachedHttpClient(cache_dir=target, user_agent=sec_user_agent(), min_interval_seconds=0.12)


def identification_http(cache_root: Path):
    """A resolver-specific HTTP client tuned for bulk identification.

    Identification fans out one Finnhub ``/search`` per issuer; a short burst can return HTTP 429,
    and the default circuit breaker opens after five failures and then rejects the rest of the
    batch. This client raises the breaker threshold and paces Finnhub so a 429 on one issuer never
    blocks the others (each issuer is independent and its negative/transient outcome is TTL-cached).
    """
    from dataclasses import replace

    from ..config import load_dotenv, sec_user_agent
    from ..data.http import CachedHttpClient
    from ..data.policies import get_policy

    load_dotenv()
    target = Path(cache_root) / "_identity"
    target.mkdir(parents=True, exist_ok=True)
    overrides = {
        "finnhub": replace(get_policy("finnhub"), circuit_failure_threshold=200, circuit_cooldown_seconds=5.0, min_interval_seconds=1.05, requests_per_minute=50, daily_quota=4800),
        "openfigi": replace(get_policy("openfigi"), circuit_failure_threshold=200, min_interval_seconds=0.25),
        "fmp": replace(get_policy("fmp"), circuit_failure_threshold=200),
        "sec": replace(get_policy("sec"), min_interval_seconds=0.12),
    }
    return CachedHttpClient(cache_dir=target, user_agent=sec_user_agent(), policies=overrides, min_interval_seconds=None)


def _persist_lock_for(destination: Path) -> threading.Lock:
    """Return the module-level lock serializing persistence to ``destination``."""
    try:
        key = str(Path(destination).resolve())
    except (OSError, RuntimeError):
        key = str(destination)
    with _PERSIST_LOCKS_GUARD:
        lock = _PERSIST_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _PERSIST_LOCKS[key] = lock
        return lock


def _persist_analysis_atomic(target: Path, analysis: dict, *, cached_candidate: dict | None = None) -> str | None:
    """Persist ``analysis`` to ``target/analysis.json`` under the per-destination lock.

    The whole read-existing → compare-as_of → write-unique-temp → ``os.replace``
    section runs under ``_persist_lock_for(destination)`` so concurrent writers
    for the same destination cannot interleave a stale read with a replace.
    A strictly newer existing (or library-cached) analysis is preserved.
    Returns a limitation string on preservation/failure, else ``None``; failures
    are non-fatal to the caller.
    """
    target = Path(target)
    destination = target / "analysis.json"
    with _persist_lock_for(destination):
        existing_analysis = None
        if destination.is_file():
            existing_analysis = _load_analysis_file(destination)
            if existing_analysis is None:
                try:
                    existing_analysis = _unwrap_analysis_document(json.loads(destination.read_text(encoding="utf-8")))
                except (OSError, ValueError):
                    existing_analysis = None

        def _doc_as_of_dt(document) -> datetime | None:
            if not isinstance(document, dict):
                return None
            return _analysis_as_of_dt(document) or _as_datetime(document.get("analysis_as_of"))

        def _doc_as_of_text(document, parsed: datetime | None) -> str:
            if isinstance(document, dict):
                return _analysis_as_of_text(document) or _date_text(document.get("analysis_as_of")) or (parsed.date().isoformat() if parsed else "")
            return parsed.date().isoformat() if parsed else ""

        existing_candidates = [doc for doc in (existing_analysis, cached_candidate) if isinstance(doc, dict)]
        existing_as_of_dt = None
        newest_existing: dict | None = None
        for candidate in existing_candidates:
            candidate_dt = _doc_as_of_dt(candidate)
            if candidate_dt is not None and (existing_as_of_dt is None or candidate_dt > existing_as_of_dt):
                existing_as_of_dt = candidate_dt
                newest_existing = candidate
        new_as_of_dt = _doc_as_of_dt(analysis)
        if existing_as_of_dt is not None and new_as_of_dt is not None and existing_as_of_dt > new_as_of_dt:
            existing_as_of_text = _doc_as_of_text(newest_existing, existing_as_of_dt)
            new_as_of_text = _doc_as_of_text(analysis, new_as_of_dt)
            return (
                f"preserved newer cached analysis dated {existing_as_of_text}; "
                f"older live analysis dated {new_as_of_text} was not persisted over it."
            )
        if (
            newest_existing is not None
            and existing_as_of_dt is not None
            and new_as_of_dt is not None
            and existing_as_of_dt.date() == new_as_of_dt.date()
            and _document_quality(newest_existing) > _document_quality(analysis)
        ):
            existing_as_of_text = _doc_as_of_text(newest_existing, existing_as_of_dt)
            return (
                f"preserved higher-quality cached analysis dated {existing_as_of_text}; "
                "a less complete same-cutoff analysis was not persisted over it."
            )
        tmp_path: Path | None = None
        try:
            fd, tmp_name = tempfile.mkstemp(dir=target, prefix="analysis.", suffix=".tmp")
            tmp_path = Path(tmp_name)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(report_to_json(analysis))
                handle.flush()
                with contextlib.suppress(OSError):
                    os.fsync(handle.fileno())
            os.replace(tmp_path, destination)  # noqa: PTH105
            tmp_path = None
        except Exception as persist_exc:  # pylint: disable=broad-except
            if tmp_path is not None:
                with contextlib.suppress(OSError):
                    tmp_path.unlink(missing_ok=True)
            return f"failed to persist analysis cache to {destination} ({type(persist_exc).__name__}: {persist_exc}); analysis returned but not reused from cache."
        return None


def _acquire_one(
    issuer: dict,
    *,
    library: _AnalysisLibrary,
    cache_root: Path,
    as_of_dt: datetime | None,
    as_of_text: str,
    offline: bool,
    ai_client,
    budget_eur: float,
    skip_governance: bool,
    resolve_ticker=None,
    issuer_resolver=None,
    force_refresh: bool = False,
    research_depth: str = "standard",
) -> dict:
    effective_research_depth = str(research_depth or "standard").strip().casefold()
    if effective_research_depth not in {"quick", "standard", "deep"}:
        effective_research_depth = "standard"
    if isinstance(issuer.get("identity_conflict"), dict) or as_text(issuer.get("identity_status")) == "conflict":
        conflict = issuer.get("identity_conflict") if isinstance(issuer.get("identity_conflict"), dict) else {}
        return {
            "analysis": None,
            "source": None,
            "auto_analyzed": False,
            "governance": None,
            "cache_match_basis": None,
            "schema_status": None,
            "analysis_as_of": None,
            "rejection_reason": "identity_conflict",
            "cache_candidates": [],
            "limitation": conflict.get("detail") or "identity_conflict: conflicting verified issuer identifiers; acquisition blocked until the issuer is confirmed",
        }
    lookup = library.lookup(issuer, as_of_dt=as_of_dt) if hasattr(library, "lookup") else {}
    analysis = lookup.get("analysis")
    source = lookup.get("path")
    cache_match_basis = lookup.get("cache_match_basis")
    schema_status = lookup.get("schema_status")
    analysis_as_of = lookup.get("analysis_as_of")
    rejection_reason = lookup.get("reason_code")
    limitation = None
    if lookup.get("matched") and analysis is None and lookup.get("reason"):
        limitation = lookup["reason"]
    if as_text(lookup.get("reason_code")) == "identity_conflict":
        return {
            "analysis": None,
            "source": None,
            "auto_analyzed": False,
            "governance": None,
            "cache_match_basis": lookup.get("cache_match_basis"),
            "schema_status": lookup.get("schema_status"),
            "analysis_as_of": lookup.get("analysis_as_of"),
            "rejection_reason": "identity_conflict",
            "cache_candidates": lookup.get("candidates") or [],
            "limitation": lookup.get("reason") or "identity_conflict: cached candidates belong to another issuer; acquisition blocked until the issuer is confirmed",
        }
    ticker = as_text(
        issuer.get("canonical_ticker")
        or (issuer.get("resolved_identity") or {}).get("canonical_ticker")
        or issuer.get("ticker")
        or issuer.get("issuer_id")
        or issuer.get("name")
    )
    broker_ticker = as_text(issuer.get("ticker") or issuer.get("symbol") or issuer.get("issuer_id"))
    has_verified_canonical = bool(issuer.get("canonical_ticker") or (issuer.get("resolved_identity") or {}).get("canonical_ticker"))
    ticker_resolved_by_callback = False
    if resolve_ticker is not None and broker_ticker and not has_verified_canonical:
        resolved_tick = resolve_ticker(broker_ticker)
        if resolved_tick:
            ticker = resolved_tick
            ticker_resolved_by_callback = _normalise_symbol(resolved_tick) != _normalise_symbol(broker_ticker)
    exchange = as_text(issuer.get("exchange"))
    if not exchange:
        listings = issuer.get("listings") if isinstance(issuer.get("listings"), list) else []
        exchange = next((as_text(item.get("exchange")) for item in listings if isinstance(item, dict) and as_text(item.get("exchange"))), None)
    if analysis is None and not force_refresh:
        fallback_analysis, cached_path = _analysis_from_cache_root(cache_root, ticker, library=library)
        if fallback_analysis is not None:
            # The indexed library already covers the cache root; this fallback only adds
            # value for a ticker produced by resolve_ticker above.
            analysis = fallback_analysis
            source = cached_path
            if cache_match_basis is None or ticker != as_text(issuer.get("ticker") or issuer.get("symbol")):
                cache_match_basis = cache_match_basis or "ticker"
            schema_status = schema_status or _analysis_schema_status(analysis)[0]
            analysis_as_of = analysis_as_of or _analysis_as_of_text(analysis)
            limitation = None
            rejection_reason = None
    cache_diagnostics = {
        "cache_match_basis": cache_match_basis,
        "schema_status": schema_status,
        "analysis_as_of": analysis_as_of,
        "rejection_reason": rejection_reason,
        "cache_candidates": lookup.get("candidates") or [],
    }
    # Snapshot before any force-refresh / point-in-time clearing below, so the
    # persistence guard can still refuse to overwrite a newer cached analysis.
    cached_candidate = analysis
    if force_refresh and (analysis is not None or lookup.get("matched")):
        # Explicit refresh (WP4): never silently re-serve the cached document.
        limitation = "force_refresh: cached analysis bypassed for the requested refresh."
        analysis = None
        cache_diagnostics["rejection_reason"] = "force_refresh"
    if analysis is not None and _analysis_is_current(analysis, as_of_dt):
        governance = _governance_block(issuer, analysis, cache_root, as_of_text, skip_governance, offline)
        return {"analysis": analysis, "source": str(source) if source else None, "auto_analyzed": False, "governance": governance, "limitation": None, **cache_diagnostics}
    if analysis is not None:
        limitation = f"point_in_time_refused: cached analysis dated {analysis.get('as_of')} is later than the requested as-of {as_of_text}; point-in-time reuse refused."
        analysis = None
        cache_diagnostics["rejection_reason"] = "point_in_time_refused"
    if offline:
        note = "offline mode: no current cached company analysis was available."
        return {"analysis": None, "source": None, "auto_analyzed": False, "governance": None, "limitation": f"{note} {limitation}" if limitation else note, **cache_diagnostics}

    primary_ticker = ticker if _looks_like_ticker(ticker) else None
    errors: list[str] = []

    # 1. Statements-only acquisition first: it is keyless (SEC 10-K/20-F), works for foreign
    #    private issuers and broker "other/real_asset" companies, needs no valuation, and is
    #    resilient to a rate-limited FMP/EODHD. A company with valid statements gets all
    #    applicable deterministic diagnostics (partial reuse).
    if issuer_resolver is not None:
        resolved = issuer_resolver.resolve(
            issuer.get("issuer_id") or ticker,
            name=issuer.get("name"),
            symbol=issuer.get("ticker") or (primary_ticker or ticker),
            isin=issuer.get("isin"),
            exchange=exchange or issuer.get("exchange"),
        )
        if resolved.get("resolved") and resolved.get("cik"):
            from .international_acquisition import acquire_statements_only

            acq_ticker = resolved.get("ticker") or primary_ticker or ticker
            acq = acquire_statements_only(
                acq_ticker,
                cik=resolved["cik"],
                identity_name=resolved.get("name") or issuer.get("name") or ticker,
                http=_issuer_http(cache_root),
                as_of=as_of_dt,
                cache_root=Path(cache_root) / acq_ticker.casefold(),
            )
            if acq.get("analysis"):
                note = f"statements-only acquisition ({resolved.get('source')}); deterministic financial diagnostics; valuation/peers/governance not acquired."
                return {
                    "analysis": acq["analysis"],
                    "source": acq.get("source"),
                    "auto_analyzed": True,
                    "acquisition_kind": "statements_only",
                    "research_depth": None,
                    "governance": None,
                    "ticker": acq_ticker,
                    "limitation": _join_note(note, limitation),
                    **cache_diagnostics,
                }
            errors.append(f"statements-only: {acq.get('error')}")
        else:
            errors.append("identifier not resolved to a verified SEC filer")

    # 2. Full unified analysis (adds valuation/peers/governance when an SEC ticker is usable).
    # An unqualified SEC ticker must not route paid research for a held listing
    # whose identity is unresolved: a non-US venue (per the existing venue
    # compatibility contract) with a ticker-only name and no corroborating
    # identifier or venue-backed verified mapping stays unresolved here. The
    # identifier-resolver step above may still resolve it first; US/unknown
    # venues, distinct legal names and callback-resolved tickers are unaffected.
    held_facts = _held_listing_facts(issuer)
    folded_held_symbols = {str(symbol).casefold() for symbol in held_facts["symbols"]}
    distinct_held_name = any(name and name.casefold() not in folded_held_symbols for name in held_facts["names"])
    sec_route_corroborated = bool(
        ticker_resolved_by_callback
        or distinct_held_name
        or _listing_identity_corroborated(held_facts)
        or _venue_compatible(
            {"exchange": exchange, "name": issuer.get("name"), "issuer_name": issuer.get("issuer_name")},
            {"basis": "sec_ticker"},
        )
    )
    if primary_ticker and not sec_route_corroborated:
        errors.append(
            f"listing identity unresolved: unqualified SEC ticker '{primary_ticker}' for the held listing "
            f"(exchange={exchange or 'unknown'}) is not routed to paid acquisition without a corroborating "
            "identifier or verified issuer mapping"
        )
    elif primary_ticker:
        try:
            from ..analysis.orchestrator import analyze_ticker

            target = Path(cache_root) / primary_ticker.casefold()
            target.mkdir(parents=True, exist_ok=True)
            analysis = analyze_ticker(
                primary_ticker.upper(),
                exchange=exchange,
                as_of=as_of_dt,
                cache_dir=target,
                ai_client=ai_client,
                budget_eur=float(budget_eur or 0.0),
                research_depth=effective_research_depth,
            )
            # Persist the raw full analysis atomically so subsequent plans detect it as
            # cached/current and can reuse it instead of re-running AI research. A
            # persistence failure must not discard a completed live analysis.
            persist_limitation = _persist_analysis_atomic(target, analysis, cached_candidate=cached_candidate)
            governance = _governance_block(issuer, analysis, cache_root, as_of_text, skip_governance, offline)
            effective_limitation = _join_note(persist_limitation, limitation) if persist_limitation else limitation
            return {
                "analysis": analysis,
                "source": "live_analysis",
                "auto_analyzed": True,
                "governance": governance,
                "ticker": primary_ticker.upper(),
                "limitation": effective_limitation,
                "research_depth": effective_research_depth,
                **cache_diagnostics,
            }
        except Exception as exc:  # pylint: disable=broad-except
            errors.append(f"{type(exc).__name__}: {exc}")
    else:
        errors.append(f"no SEC-usable ticker for '{issuer.get('issuer_id')}'")
    # 3. Verified non-SEC / primary-report fallback. Preserve useful statements and the exact
    # acquisition gap instead of losing the issuer behind one generic SEC failure.
    if issuer.get("canonical_ticker") or issuer.get("canonical_cik") or isinstance(issuer.get("resolved_identity"), dict):
        try:
            from .international_acquisition import acquire_financial_statements

            fallback_ticker = ticker or primary_ticker or as_text(issuer.get("issuer_id"))
            if fallback_ticker:
                acquired = acquire_financial_statements(
                    {**issuer, "ticker": ticker, "symbol": as_text(issuer.get("symbol") or issuer.get("ticker"))},
                    ticker=fallback_ticker,
                    http=_issuer_http(cache_root),
                    as_of=as_of_dt,
                    cache_root=Path(cache_root) / fallback_ticker.casefold(),
                )
                if acquired.get("analysis"):
                    return {
                        "analysis": acquired["analysis"],
                        "source": acquired.get("source"),
                        "auto_analyzed": True,
                        "acquisition_kind": "statements_only",
                        "research_depth": None,
                        "governance": None,
                        "ticker": acquired.get("ticker") or fallback_ticker,
                        "limitation": _join_note(acquired.get("limitation"), limitation),
                        **cache_diagnostics,
                    }
                errors.append("primary-report statements: " + str(acquired.get("error") or acquired.get("root_cause") or acquired.get("status") or "unavailable"))
        except Exception as exc:  # pylint: disable=broad-except
            errors.append(f"primary-report statements: {type(exc).__name__}: {exc}")
    note = "automatic acquisition failed (" + "; ".join(errors) + "); issuer is unassessed, not healthy."
    return {"analysis": None, "source": None, "auto_analyzed": False, "governance": None, "limitation": f"{note} {limitation}" if limitation else note, **cache_diagnostics}


def _acquire_analyses(
    issuers: list[dict],
    *,
    analyses_dir: Path,
    cache_root: Path,
    as_of_text: str,
    offline: bool,
    ai_client,
    budget_eur: float,
    skip_governance: bool,
    max_workers: int,
    resolve_ticker=None,
    issuer_resolver=None,
    force_refresh: bool = False,
    research_depth: str = "standard",
    library: _AnalysisLibrary | None = None,
) -> dict[str, dict]:
    """Acquire analyses for ``issuers``.

    ``library`` is an optional prebuilt shared :class:`_AnalysisLibrary`:
    pass one instance (built for the same ``analyses_dir``/``cache_root``) to
    reuse its metadata index and bounded body cache across every issuer and
    per-issuer call, instead of constructing a fresh corpus library per call.
    When omitted, one library is built for this call (previous behaviour).
    A supplied library is used as-is and never rebuilt here.
    """
    if library is None:
        library = _AnalysisLibrary(analyses_dir, cache_root=cache_root)
    as_of_dt = _as_datetime(as_of_text)

    def acquire(issuer: dict) -> dict:
        return _acquire_one(
            issuer,
            library=library,
            cache_root=cache_root,
            as_of_dt=as_of_dt,
            as_of_text=as_of_text,
            offline=offline,
            ai_client=ai_client,
            budget_eur=budget_eur,
            skip_governance=skip_governance,
            resolve_ticker=resolve_ticker,
            issuer_resolver=issuer_resolver,
            force_refresh=force_refresh,
            research_depth=research_depth,
        )

    def acquire_isolated(issuer: dict) -> dict:
        try:
            return acquire(issuer)
        except Exception as exc:  # per-issuer isolation: one failure never discards others
            return {
                "analysis": None,
                "source": None,
                "auto_analyzed": False,
                "governance": None,
                "cache_match_basis": None,
                "schema_status": None,
                "analysis_as_of": None,
                "rejection_reason": "acquisition_failed",
                "cache_candidates": [],
                "limitation": f"company analysis acquisition failed ({type(exc).__name__}: {exc}); issuer is unassessed, not healthy.",
            }

    workers = max(1, int(max_workers or 1))
    if workers == 1 or len(issuers) <= 1:
        return {issuer["issuer_id"]: acquire_isolated(issuer) for issuer in issuers}
    results: dict[str, dict] = {}
    with ThreadPoolExecutor(max_workers=min(workers, len(issuers))) as pool:
        futures = [(issuer["issuer_id"], pool.submit(acquire, issuer)) for issuer in issuers]
        for issuer_id, future in futures:
            try:
                results[issuer_id] = future.result()
            except Exception as exc:  # pragma: no cover - defensive
                results[issuer_id] = {
                    "analysis": None,
                    "source": None,
                    "auto_analyzed": False,
                    "governance": None,
                    "limitation": f"company analysis worker failed ({type(exc).__name__}: {exc}); issuer is unassessed, not healthy.",
                }
    return results


# --------------------------------------------------------------------------------------
# issuer assessment and portfolio aggregation
# --------------------------------------------------------------------------------------


def _finding_row(finding) -> dict:
    return {
        "rule_id": _enum_value(getattr(finding, "rule_id", None)),
        "category": _enum_value(getattr(finding, "category", None)),
        "status": _enum_value(getattr(finding, "status", None)),
        "severity": _enum_value(getattr(finding, "severity", None)),
        "confidence": _enum_value(getattr(finding, "confidence", None)),
        "materiality": _enum_value(getattr(finding, "materiality", None)),
        "lifecycle": _enum_value(getattr(finding, "lifecycle", None)),
        "statement": getattr(finding, "statement", None),
        "recommended_investigation": list(getattr(finding, "recommended_investigation", None) or [])[:3],
    }


def _unassessed_item(issuer: dict, outcome: dict) -> tuple[dict, list]:
    limitation = outcome.get("limitation") or "no current company analysis was available; issuer is unassessed, not healthy."
    item = {
        "issuer_id": issuer["issuer_id"],
        "ticker": issuer.get("ticker"),
        "name": issuer.get("name"),
        "asset_class": issuer.get("asset_class"),
        "nav": issuer.get("nav"),
        "research_eligible": True,
        "analysis_available": False,
        "analysis_ticker": None,
        "analysis_source": None,
        "auto_analyzed": False,
        "limitations": [limitation],
        "findings": [],
        "summary": {"total": 0, "by_status": {}, "actionable_count": 0, "highest_severity": "none", "unknown_count": 0},
        "assessment": {"covered": False, "unassessed": True, "highest_severity": None, "actionable_count": 0, "purchase_eligibility": "unassessed", "note": limitation},
        "coverage": None,
        "coverage_gaps": [],
        "ledger": None,
        "thesis": None,
    }
    return item, []


def _append_thesis_finding(result: dict, payload: dict, assessment: dict) -> None:
    """Attach the thesis assessment as a finding without relying on the buggy payload path.

    ``service._thesis_findings`` passes non-Finding keys (material_changes/origin) into
    ``Finding.from_dict``, which raises.  Building the finding here also lets us carry the
    thesis evolution in ``lifecycle`` so portfolio aggregation can see invalidated theses.
    """
    state = as_text(assessment.get("evolution")) or "insufficient_evidence"
    row = thesis_finding(payload.get("issuer_id") or result.get("issuer_id"), assessment)
    finding = Finding(
        finding_id=row["finding_id"],
        issuer_id=row["issuer_id"],
        rule_id=row["rule_id"],
        rule_version="1",
        category=row["category"],
        subcategory=row["subcategory"],
        segment=None,
        detection="deterministic_rule",
        status=Status(row["status"]),
        severity=Severity(row["severity"]),
        confidence=Confidence(row["confidence"]),
        materiality=Materiality(row["materiality"]),
        claim_category=ClaimCategory(row["claim_category"]),
        lifecycle=state,
        statement=row["statement"],
        valuation_impact=EligibilityEffect.NONE,
        observation_date=payload.get("period_end"),
        availability_date=payload.get("as_of"),
        first_detected=payload.get("as_of"),
        last_verified=payload.get("as_of"),
    )
    result["all_findings"].append(finding)
    if result.get("findings") is not result["all_findings"]:
        result["findings"].append(finding)
    result.setdefault("findings_dict", []).append(finding.to_dict())
    result["summary"] = summarise(result["all_findings"])
    result["assessment"] = issuer_assessment(result["all_findings"], covered=True, coverage=result.get("coverage"))
    result["consequence"] = consequence_model(result["all_findings"])
    result["thesis"] = assessment


def _assess_issuer(issuer: dict, outcome: dict, *, as_of_text: str, thesis_store: Path | None, ai_client) -> tuple[dict, list]:
    analysis = outcome.get("analysis")
    if analysis is None:
        return _unassessed_item(issuer, outcome)
    try:
        payload = build_payload_from_analysis(analysis, as_of=as_of_text)
        if outcome.get("governance"):
            _apply_governance_block(payload, outcome["governance"])
        result = run_red_flags(payload)
    except Exception as exc:
        note = f"cached company analysis could not be evaluated ({type(exc).__name__}: {exc}); issuer is unassessed, not healthy."
        return _unassessed_item(issuer, {"limitation": f"{note} {outcome['limitation']}" if outcome.get("limitation") else note})
    thesis_result = None
    thesis_error = None
    if thesis_store is not None:
        try:
            thesis_result = auto_create_and_assess(thesis_store, payload, result["all_findings"], as_of=as_of_text, ai_client=ai_client)
        except Exception as exc:
            thesis_error = f"{type(exc).__name__}: {exc}"
            thesis_result = {"error": thesis_error}
        assessment = (thesis_result or {}).get("assessment") if isinstance(thesis_result, dict) else None
        if assessment:
            try:
                _append_thesis_finding(result, payload, assessment)
            except Exception as exc:
                thesis_error = f"thesis finding attachment failed: {type(exc).__name__}: {exc}"
    limitations = list((payload.get("extra") or {}).get("limitations") or [])
    if outcome.get("limitation"):
        limitations.append(outcome["limitation"])
    if thesis_error:
        limitations.append(f"thesis automation failed: {thesis_error}")
    item = {
        "issuer_id": issuer["issuer_id"],
        "ticker": issuer.get("ticker"),
        "name": issuer.get("name"),
        "asset_class": issuer.get("asset_class"),
        "nav": issuer.get("nav"),
        "research_eligible": True,
        "analysis_available": True,
        "analysis_ticker": payload.get("issuer_id"),
        "analysis_source": outcome.get("source"),
        "auto_analyzed": bool(outcome.get("auto_analyzed")),
        "limitations": limitations,
        "findings": [_finding_row(finding) for finding in result["all_findings"]],
        "summary": result["summary"],
        "assessment": result["assessment"],
        "coverage": result["coverage"],
        "coverage_gaps": result["coverage_gaps"],
        "ledger": result.get("ledger"),
        "thesis": thesis_result,
    }
    return item, list(result["all_findings"])


def _category_coverage(issuers: list[dict], per_issuer: dict[str, dict], eligible_nav: float) -> dict:
    categories: set[str] = set()
    for issuer in issuers:
        coverage = (per_issuer.get(issuer["issuer_id"]) or {}).get("coverage") or {}
        categories.update((coverage.get("categories") or {}).keys())
    if not categories:
        categories = set(CATEGORY_LABELS)
    rows = {}
    for category in sorted(categories):
        assessed = 0
        assessed_nav = 0.0
        for issuer in issuers:
            item = per_issuer.get(issuer["issuer_id"]) or {}
            coverage = item.get("coverage") or {}
            detail = (coverage.get("categories") or {}).get(category) or {}
            if detail.get("state") in (FULLY_ASSESSED, PARTIALLY_ASSESSED):
                assessed += 1
                assessed_nav += float(item.get("nav") or 0.0)
        rows[category] = {
            "label": CATEGORY_LABELS.get(category, category),
            "issuers": len(issuers),
            "assessed_issuers": assessed,
            "nav": round(eligible_nav, 2),
            "assessed_nav": round(assessed_nav, 2),
            "assessed_nav_fraction": round(assessed_nav / eligible_nav, 4) if eligible_nav else None,
        }
    return rows


def _management_summary(issuers: list[dict], per_issuer: dict[str, dict]) -> dict:
    rows = []
    assessed_issuers = 0
    assessed_nav = 0.0
    unassessed: list[str] = []
    finding_count = 0
    for issuer in issuers:
        item = per_issuer.get(issuer["issuer_id"]) or {}
        coverage = item.get("coverage") or {}
        detail = (coverage.get("categories") or {}).get("management_and_governance") or {}
        state = detail.get("state") or (coverage.get("overall") if coverage else "unassessed")
        gov_findings = [row for row in (item.get("findings") or []) if as_text(row.get("rule_id")).startswith("GOV_")]
        finding_count += len(gov_findings)
        if state in (FULLY_ASSESSED, PARTIALLY_ASSESSED):
            assessed_issuers += 1
            assessed_nav += float(item.get("nav") or 0.0)
        else:
            unassessed.append(issuer["issuer_id"])
        rows.append(
            {
                "issuer_id": issuer["issuer_id"],
                "ticker": issuer.get("ticker"),
                "nav": issuer.get("nav"),
                "state": state,
                "assessed_fraction": detail.get("assessed_fraction"),
                "evidence_sources": coverage.get("evidence_sources") or {},
                "findings": gov_findings,
            }
        )
    return {
        "category": "management_and_governance",
        "issuers": rows,
        "assessed_issuers": assessed_issuers,
        "assessed_nav": round(assessed_nav, 2),
        "unassessed_issuers": unassessed,
        "finding_count": finding_count,
    }


def _guidance_summary(issuers: list[dict], per_issuer: dict[str, dict]) -> dict:
    rows = []
    commitment_count = 0
    evaluated_count = 0
    hit_count = 0
    finding_count = 0
    for issuer in issuers:
        item = per_issuer.get(issuer["issuer_id"]) or {}
        ledger = item.get("ledger")
        counts = (ledger or {}).get("counts") or {}
        guide_findings = [row for row in (item.get("findings") or []) if as_text(row.get("rule_id")).startswith("GUIDE_")]
        finding_count += len(guide_findings)
        commitment_count += int(counts.get("total") or 0)
        evaluated_count += int(counts.get("evaluated") or 0)
        hit_count += int(counts.get("hits") or 0)
        rows.append(
            {
                "issuer_id": issuer["issuer_id"],
                "ticker": issuer.get("ticker"),
                "nav": issuer.get("nav"),
                "available": ledger is not None,
                "commitments": int(counts.get("total") or 0),
                "evaluated": int(counts.get("evaluated") or 0),
                "hits": int(counts.get("hits") or 0),
                "hit_rate": (ledger or {}).get("hit_rate"),
                "directional_accuracy": (ledger or {}).get("directional_accuracy"),
                "optimism_rate": (ledger or {}).get("optimism_rate"),
                "counts": counts,
                "findings": guide_findings,
            }
        )
    return {
        "issuers": rows,
        "commitment_count": commitment_count,
        "evaluated_count": evaluated_count,
        "hit_rate": round(hit_count / evaluated_count, 4) if evaluated_count else None,
        "issuers_with_guidance": sum(1 for row in rows if row["commitments"] > 0),
        "issuers_without_guidance": sum(1 for row in rows if row["commitments"] == 0),
        "finding_count": finding_count,
    }


def _thesis_dates(thesis_store: Path | None, issuer: str | None) -> tuple[str | None, str | None]:
    if thesis_store is None or not issuer:
        return None, None
    history = thesis_history(thesis_store, issuer)
    dates = sorted(str(revision.get("as_of")) for revision in history if revision.get("as_of"))
    user_dates = sorted(str(revision.get("as_of")) for revision in history if revision.get("origin") == "user" and revision.get("as_of"))
    return (dates[0] if dates else None, user_dates[0] if user_dates else None)


def _thesis_changes(issuers: list[dict], per_issuer: dict[str, dict], thesis_store: Path | None) -> list[dict]:
    rows = []
    for issuer in issuers:
        item = per_issuer.get(issuer["issuer_id"]) or {}
        thesis = item.get("thesis") or {}
        assessment = thesis.get("assessment") if isinstance(thesis, dict) else None
        thesis_key = item.get("analysis_ticker") or issuer.get("ticker") or issuer["issuer_id"]
        original_as_of, user_original_as_of = _thesis_dates(thesis_store, thesis_key)
        if not original_as_of:
            original_as_of, user_original_as_of = _thesis_dates(thesis_store, issuer["issuer_id"])
        if assessment:
            user_assessment = thesis.get("user_assessment") if isinstance(thesis, dict) else None
            rows.append(
                {
                    "issuer_id": issuer["issuer_id"],
                    "ticker": item.get("analysis_ticker") or issuer.get("ticker"),
                    "evolution": assessment.get("evolution"),
                    "price_vs_fundamentals": assessment.get("price_vs_fundamentals"),
                    "material_changes": list(assessment.get("material_changes") or []),
                    "original_as_of": original_as_of or thesis.get("original_as_of"),
                    "assessed_original_as_of": thesis.get("original_as_of"),
                    "user_original_as_of": user_original_as_of,
                    "created": bool(thesis.get("created")),
                    "assessed": True,
                    "user_evolution": (user_assessment or {}).get("evolution"),
                }
            )
            continue
        if thesis_store is None:
            continue
        history = thesis_history(thesis_store, thesis_key)
        if not history:
            history = thesis_history(thesis_store, issuer["issuer_id"])
        if history:
            rows.append(
                {
                    "issuer_id": issuer["issuer_id"],
                    "ticker": item.get("analysis_ticker") or issuer.get("ticker"),
                    "evolution": "insufficient_evidence",
                    "price_vs_fundamentals": None,
                    "material_changes": ["No current company analysis is available; the stored thesis could not be re-assessed."],
                    "original_as_of": original_as_of or history[0].get("as_of"),
                    "assessed_original_as_of": None,
                    "user_original_as_of": user_original_as_of,
                    "created": False,
                    "assessed": False,
                    "user_evolution": None,
                }
            )
    return rows


def _merge_invalidated_theses(summary: dict, thesis_changes: list[dict]) -> None:
    bucket = summary.setdefault("invalidated_theses", [])
    known = {as_text(row.get("issuer_id")) for row in bucket}
    for row in thesis_changes:
        if row.get("evolution") in ("partially_invalidated", "invalidated") and row.get("issuer_id") not in known:
            bucket.append(
                {
                    "issuer_id": row.get("issuer_id"),
                    "rule_id": "THESIS_MONITORING",
                    "state": row.get("evolution"),
                    "statement": "; ".join(row.get("material_changes") or []) or "Investment thesis materially changed.",
                }
            )
            known.add(row.get("issuer_id"))


def _build_issuer_resolver(offline: bool, resolve_ticker=None):
    """Create a shared, cached issuer resolver for statement acquisition (network unless offline)."""
    if offline:
        return None
    try:
        from .international_acquisition import IssuerResolver

        return IssuerResolver(http=identification_http(DEFAULT_CACHE_DIR), external_resolver=resolve_ticker)
    except Exception:  # pylint: disable=broad-except
        return None


def _reconcile_nav(stated_total, resolved_nav: float, portfolio: dict) -> tuple[float, dict]:
    """Return (authoritative_total, reconciliation_block) without silently swapping totals.

    Rules: use the authoritative accounting total when present; never replace it with a larger
    reconstructed sum. Report the signed difference, the source, and any residual/unallocated
    exposure explicitly rather than absorbing it.
    """
    totals = portfolio.get("totals") or {}
    if stated_total is None:
        return resolved_nav, {
            "authoritative_source": "reconstructed_positions",
            "authoritative_nav": resolved_nav,
            "reconstructed_nav": resolved_nav,
            "difference": 0.0,
            "note": "no stated accounting total in the document; the reconstructed sum is authoritative.",
        }
    stated = round(float(stated_total), 2)
    difference = round(stated - resolved_nav, 2)
    # Fund look-through rows are excluded from invested value to avoid double counting; the stated
    # total may therefore exceed the resolved non-look-through sum without error.
    lookthrough_excluded = round(float(totals.get("lookthrough_excluded_value") or 0.0), 2)
    return stated, {
        "authoritative_source": "portfolio_accounting_total_net_assets",
        "authoritative_nav": stated,
        "reconstructed_positions_nav": resolved_nav,
        "difference": difference,
        "difference_fraction": round(difference / stated, 6) if stated else None,
        "lookthrough_excluded_value": lookthrough_excluded,
        "residual_or_unallocated": abs(difference) > max(1.0, 0.001 * stated),
        "note": (
            "Total NAV is the authoritative accounting total; the reconstructed position sum is "
            "reported for reconciliation and never substituted even when it is larger. A residual "
            "is preserved (not absorbed) when the two differ by more than 0.1% or EUR 1."
        ),
    }


def build_portfolio_report(
    portfolio: dict,
    *,
    analyses_dir: str | Path | None = DEFAULT_ANALYSES_DIR,
    cache: str | Path | None = None,
    thesis_store: str | Path | None = None,
    as_of: str | None = None,
    ai_client=None,
    budget_eur: float = 0.0,
    skip_governance: bool = False,
    offline: bool = False,
    max_workers: int = 1,
    resolve_ticker=None,
    preacquired_outcomes: dict | None = None,
    analysis_library: _AnalysisLibrary | None = None,
) -> dict:
    """Build the private portfolio red-flag report.

    Existing analyses under ``analyses_dir`` (and the per-issuer acquisition cache) are
    reused when current for the requested point-in-time cutoff.  ``offline`` disables
    automatic company/governance acquisition entirely, so missing issuers are reported
    as unassessed rather than treated as healthy. ``resolve_ticker`` optionally maps a broker's
    local symbol to an analyzable public ticker (e.g. ``NVD`` -> ``NVDA``); resolution uses
    public instrument identifiers only.
    """
    portfolio = portfolio or {}
    as_of_text = _date_text(as_of) or _date_text(portfolio.get("as_of")) or datetime.now(UTC).date().isoformat()
    cache_root = Path(cache) if cache else DEFAULT_CACHE_DIR
    analyses_root = Path(analyses_dir) if analyses_dir else DEFAULT_ANALYSES_DIR
    thesis_path = Path(thesis_store) if thesis_store else None
    resolved = resolve_positions(portfolio)
    eligible = [row for row in resolved if row.get("research_eligible")]
    resolved_nav = round(sum(float(row.get("nav") or 0.0) for row in resolved), 2)
    research_nav = round(sum(float(row.get("nav") or 0.0) for row in eligible), 2)
    stated_total = to_float((portfolio.get("totals") or {}).get("total_net_assets"))
    # The authoritative accounting total (``compute_portfolio``/``nav-bridge``) is never silently
    # replaced by a larger reconstructed sum. The resolved rows can legitimately be smaller (e.g.
    # fund look-through rows are excluded to avoid double counting) or, on a stale/enriched
    # document, larger. We keep the stated total and report any difference explicitly, preserving
    # unresolved exposure so it is never hidden.
    total_nav, nav_reconciliation = _reconcile_nav(stated_total, resolved_nav, portfolio)
    if preacquired_outcomes is not None:
        # The unified research orchestrator already applied depth, budget and per-issuer
        # isolation; reuse its outcomes rather than acquiring a second time.
        outcomes = {
            issuer["issuer_id"]: dict(preacquired_outcomes.get(issuer["issuer_id"]) or {"analysis": None, "limitation": "research plan returned no analysis for this issuer."}) for issuer in eligible
        }
    else:
        outcomes = _acquire_analyses(
            eligible,
            analyses_dir=analyses_root,
            cache_root=cache_root,
            as_of_text=as_of_text,
            offline=offline,
            ai_client=ai_client,
            budget_eur=budget_eur,
            skip_governance=skip_governance,
            max_workers=max_workers,
            resolve_ticker=resolve_ticker,
            issuer_resolver=_build_issuer_resolver(offline, resolve_ticker),
            library=analysis_library,
        )
    per_issuer: dict[str, dict] = {}
    raw_findings: dict[str, list] = {}
    holdings = []
    for issuer in eligible:
        outcome = outcomes.get(issuer["issuer_id"]) or {"analysis": None, "limitation": "company analysis was not attempted."}
        item, findings = _assess_issuer(issuer, outcome, as_of_text=as_of_text, thesis_store=thesis_path, ai_client=ai_client)
        per_issuer[issuer["issuer_id"]] = item
        raw_findings[issuer["issuer_id"]] = findings
        holdings.append(
            {
                "issuer_id": issuer["issuer_id"],
                "nav": issuer.get("nav"),
                "research_eligible": True,
                "covered": not bool((item.get("assessment") or {}).get("unassessed")),
                "coverage": item.get("coverage"),
                "findings": findings,
            }
        )
    # Only issuers that actually produced an analysis have a verified resolvable identifier; a
    # broker code with no verified mapping stays unresolved so the funnel is honest.
    resolved_tickers = {iid: item.get("analysis_ticker") for iid, item in per_issuer.items() if item.get("analysis_available")}
    assessed_ids = {iid for iid, item in per_issuer.items() if item.get("analysis_available")}
    funnel = research_funnel(
        resolved,
        resolved_tickers=resolved_tickers,
        assessed=assessed_ids,
    )
    summary = portfolio_red_flag_summary(holdings)
    summary["research_funnel"] = funnel
    summary["total_nav"] = total_nav
    summary["nav_reconciliation"] = nav_reconciliation
    summary["research_eligible_nav"] = research_nav
    summary["non_research_eligible_nav"] = round(total_nav - research_nav, 2)
    summary["affected_nav_fraction"] = round(float(summary.get("affected_nav") or 0.0) / total_nav, 4) if total_nav else None
    summary["category_coverage"] = _category_coverage(eligible, per_issuer, research_nav)
    summary["unassessed_nav"] = round(sum(float(row.get("nav") or 0.0) for row in summary.get("unassessed") or []), 2)
    summary["finding_count"] = sum(len(item.get("findings") or []) for item in per_issuer.values())
    summary["actionable_issuer_count"] = len(summary.get("highest_severity_findings") or [])
    highest_rows = summary.get("highest_severity_findings") or []
    summary["highest_severity"] = highest_rows[0].get("highest_severity") if highest_rows else "none"
    thesis_changes = _thesis_changes(eligible, per_issuer, thesis_path)
    _merge_invalidated_theses(summary, thesis_changes)
    management = _management_summary(eligible, per_issuer)
    guidance = _guidance_summary(eligible, per_issuer)
    limitations: list[str] = []
    if offline:
        limitations.append("offline mode: only current cached company analyses were used; automatic investigation and governance acquisition were disabled.")
    if skip_governance:
        limitations.append("governance acquisition skipped: management/governance coverage is unknown, not clear.")
    if thesis_path is None:
        limitations.append("no thesis store supplied: thesis changes were not assessed.")
    unassessed_count = len(summary.get("unassessed") or [])
    if unassessed_count:
        limitations.append(f"{unassessed_count} research-eligible issuer(s) are unassessed; their NAV is reported as unassessed exposure, not as covered research.")
    missing_values = sum(1 for row in resolved if row.get("value_missing"))
    if missing_values:
        limitations.append(f"{missing_values} resolved issuer(s) have positions without a base-currency market value; they contribute zero to NAV.")
    if nav_reconciliation.get("residual_or_unallocated"):
        limitations.append(
            f"NAV reconciliation: authoritative total {nav_reconciliation['authoritative_nav']:,.2f} vs reconstructed "
            f"position sum {nav_reconciliation['reconstructed_positions_nav']:,.2f} (difference {nav_reconciliation['difference']:,.2f}); "
            "the authoritative total is used and the residual is preserved, never substituted."
        )
    return {
        "schema": "7.2E-portfolio-redflags",
        "portfolio_id": portfolio.get("portfolio_id") or "default",
        "as_of": as_of_text,
        "base_currency": portfolio.get("base_currency") or "EUR",
        "issuers": resolved,
        "issuer_count": len(resolved),
        "research_eligible_issuer_count": len(eligible),
        "total_nav": total_nav,
        "nav_reconciliation": nav_reconciliation,
        "research_eligible_nav": research_nav,
        "non_research_eligible_nav": round(total_nav - research_nav, 2),
        "summary": summary,
        "portfolio_red_flag_summary": summary,
        "coverage_by_category": summary["category_coverage"],
        "per_issuer": per_issuer,
        "thesis_changes": thesis_changes,
        "management": management,
        "guidance_history": guidance,
        "unassessed": summary.get("unassessed") or [],
        "unassessed_nav": summary["unassessed_nav"],
        "limitations": limitations,
        "inputs": {
            "analyses_dir": str(analyses_root),
            "cache_dir": str(cache_root),
            "thesis_store": str(thesis_path) if thesis_path else None,
            "offline": offline,
            "governance": not skip_governance,
            "max_workers": max(1, int(max_workers or 1)),
        },
        "privacy": "Private: contains portfolio NAV values; keep this report in the private report directory.",
    }


# --------------------------------------------------------------------------------------
# rendering and writing
# --------------------------------------------------------------------------------------


def _strip_private(value):
    if isinstance(value, dict):
        return {key: _strip_private(item) for key, item in value.items() if key not in _PRIVATE_FIELDS}
    if isinstance(value, list):
        return [_strip_private(item) for item in value]
    return value


def public_report(report: dict) -> dict:
    """Return a sanitized copy without portfolio NAV/balance/quantity fields."""
    sanitized = _strip_private(report)
    sanitized["privacy"] = "Sanitized: portfolio NAV/balance/quantity fields removed; company findings and coverage retained."
    return sanitized


def _nav_text(value) -> str:
    number = to_float(value)
    return "n/a" if number is None else f"{number:,.2f}"


def _finding_line(row: dict) -> str:
    return f"{row.get('rule_id')} [{row.get('severity')}/{row.get('status')}] {row.get('statement') or ''}".strip()


def _text_redflags(report: dict, summary: dict) -> list[str]:
    lines = []
    highest = summary.get("highest_severity_findings") or []
    lines.append(f"Highest-severity findings: {len(highest)}")
    for row in highest[:20]:
        detail = row.get("statement") or ", ".join(row.get("causes") or [])
        severity = row.get("severity") or row.get("highest_severity") or ""
        status = row.get("status") or "actionable"
        lines.append(f"  - {row.get('issuer_id')} ({_nav_text(row.get('nav'))}): {row.get('rule_id') or 'multiple'} {severity}/{status}; {detail}")
    for key, label in (("newly_emerging", "Newly emerging"), ("worsening", "Worsening"), ("resolved", "Resolved")):
        rows = summary.get(key) or []
        lines.append(f"{label}: {len(rows)}")
        for row in rows[:10]:
            lines.append(f"  - {row.get('issuer_id')}: {row.get('rule_id')} {row.get('severity')}/{row.get('status')}")
    invalidated = summary.get("invalidated_theses") or []
    lines.append(f"Invalidated/partially invalidated theses: {len(invalidated)}")
    for row in invalidated[:10]:
        lines.append(f"  - {row.get('issuer_id')}: {row.get('state')}; {row.get('statement') or ''}")
    manual = summary.get("manual_review") or []
    lines.append(f"Manual-review holdings: {len(manual)}")
    for row in manual[:15]:
        lines.append(f"  - {row.get('issuer_id')}: {row.get('purchase_eligibility') or row.get('eligibility') or row.get('reason') or 'manual review'}")
    overlapping = summary.get("overlapping_causes") or {}
    if overlapping:
        lines.append("Overlapping economic causes:")
        for cause, rows in overlapping.items():
            issuers = [row.get("issuer_id") if isinstance(row, dict) else row for row in rows] if isinstance(rows, list) else [rows]
            lines.append(f"  - {cause}: {', '.join(str(issuer) for issuer in issuers)}")
    coverage = summary.get("category_coverage") or {}
    lines.append("Research coverage by category:")
    for row in coverage.values():
        fraction = row.get("assessed_nav_fraction")
        assessed = _nav_text(row.get("assessed_nav")) if "assessed_nav" in row else "n/a"
        suffix = "" if fraction is None else f" ({fraction:.0%})"
        lines.append(f"  - {row.get('label')}: {row.get('assessed_issuers')}/{row.get('issuers')} issuers, NAV coverage {assessed}{suffix}")
    unassessed = summary.get("unassessed") or []
    lines.append(f"Unassessed research-eligible issuers: {len(unassessed)}")
    for row in unassessed[:25]:
        lines.append(f"  - {row.get('issuer_id')} ({_nav_text(row.get('nav'))}): {row.get('reason') or 'no current analysis'}")
    actionable = []
    for issuer_id, item in sorted((report.get("per_issuer") or {}).items()):
        for row in item.get("findings") or []:
            if row.get("status") in ("warning", "serious", "critical"):
                actionable.append((issuer_id, row))
    lines.append(f"Actionable findings (top 30 of {len(actionable)}):")
    for issuer_id, row in actionable[:30]:
        lines.append(f"  - {issuer_id}: {_finding_line(row)}")
    return lines


def _text_thesis(report: dict) -> list[str]:
    rows = report.get("thesis_changes") or []
    lines = [f"Thesis changes: {len(rows)}"]
    for row in rows:
        changes = "; ".join(row.get("material_changes") or []) or "none"
        lines.append(f"  - {row.get('issuer_id')}: {row.get('evolution')} (original {row.get('original_as_of') or 'unknown'}); {changes}")
    return lines


def _text_management(report: dict) -> list[str]:
    management = report.get("management") or {}
    rows = management.get("issuers") or []
    lines = [f"Governance coverage: {management.get('assessed_issuers', 0)}/{len(rows)} issuers assessed; {management.get('finding_count', 0)} GOV findings"]
    for row in rows:
        findings = row.get("findings") or []
        lines.append(f"  - {row.get('issuer_id')}: {row.get('state')} ({row.get('assessed_fraction')}); {len(findings)} GOV findings")
        for finding in findings[:5]:
            lines.append(f"      {_finding_line(finding)}")
    return lines


def _text_guidance(report: dict) -> list[str]:
    guidance = report.get("guidance_history") or {}
    rows = guidance.get("issuers") or []
    lines = [f"Guidance ledger: {guidance.get('commitment_count', 0)} commitments, {guidance.get('evaluated_count', 0)} evaluated, portfolio hit rate {guidance.get('hit_rate')}"]
    for row in rows:
        lines.append(
            f"  - {row.get('issuer_id')}: commitments {row.get('commitments')}, evaluated {row.get('evaluated')}, "
            f"hit rate {row.get('hit_rate')}, directional {row.get('directional_accuracy')}, optimism {row.get('optimism_rate')}"
        )
    return lines


def render_portfolio_text(report: dict, *, view: str = "red-flags") -> str:
    """Render a concise operator view (safe for sanitized console output)."""
    summary = report.get("summary") or {}
    lines = [f"Portfolio red flags — {report.get('portfolio_id') or 'default'} (as of {report.get('as_of') or 'unknown'}, {report.get('base_currency') or 'EUR'})"]
    lines.append(
        f"Issuers: {report.get('issuer_count', 0)} unique, {report.get('research_eligible_issuer_count', 0)} research-eligible; "
        f"findings {summary.get('finding_count', 0)}, actionable issuers {summary.get('actionable_issuer_count', 0)}; "
        f"highest severity {summary.get('highest_severity') or 'none'}."
    )
    if "total_nav" in report:
        lines.append(
            f"NAV: total {_nav_text(report.get('total_nav'))}, research-eligible {_nav_text(report.get('research_eligible_nav'))}, "
            f"non-research {_nav_text(report.get('non_research_eligible_nav'))}; affected (research-eligible) {_nav_text(summary.get('affected_research_eligible_nav'))}."
        )
        lines.append(f"Research coverage: {summary.get('research_coverage')}; unassessed exposure {_nav_text(report.get('unassessed_nav'))}.")
    else:
        lines.append("Portfolio NAV amounts are redacted from this view; see the private report for monetary values.")
    if view == "thesis-changes":
        lines.extend(_text_thesis(report))
    elif view == "management":
        lines.extend(_text_management(report))
    elif view == "guidance-history":
        lines.extend(_text_guidance(report))
    else:
        lines.extend(_text_redflags(report, summary))
    if report.get("limitations"):
        lines.append("Limitations:")
        lines.extend(f"  - {item}" for item in report["limitations"])
    return "\n".join(lines) + "\n"


def _md_table(headers: list[str], rows: list[list]) -> list[str]:
    return markdown_table(headers, rows, formatter=as_text, pipe_replacement="\\|")


def render_portfolio_markdown(report: dict, *, view: str = "red-flags") -> str:
    """Render the full private Markdown report."""
    _ = view  # the private Markdown keeps every section; ``view`` only shapes the console text
    summary = report.get("summary") or {}
    lines = [
        f"# Portfolio red flags — {report.get('portfolio_id') or 'default'}",
        "",
        f"- As of: **{report.get('as_of') or 'unknown'}**",
        f"- Base currency: **{report.get('base_currency') or 'EUR'}**",
        f"- Unique issuers: **{report.get('issuer_count', 0)}** ({report.get('research_eligible_issuer_count', 0)} research-eligible)",
        (
            f"- Total NAV: **{_nav_text(report.get('total_nav'))}**; "
            f"research-eligible NAV: **{_nav_text(report.get('research_eligible_nav'))}**; "
            f"non-research: **{_nav_text(report.get('non_research_eligible_nav'))}**"
        ),
        f"- Affected research-eligible NAV: **{_nav_text(summary.get('affected_research_eligible_nav'))}**; research coverage: **{summary.get('research_coverage')}**",
        f"- Unassessed research-eligible exposure: **{_nav_text(report.get('unassessed_nav'))}**",
        "",
        "## Highest-severity findings",
        "",
    ]
    highest = summary.get("highest_severity_findings") or []
    lines.extend(
        _md_table(
            ["Issuer", "NAV", "Rule", "Severity", "Status", "Actionable", "Statement"],
            [[row.get("issuer_id"), _nav_text(row.get("nav")), row.get("rule_id"), row.get("severity"), row.get("status"), row.get("actionable_count"), row.get("statement")] for row in highest[:50]],
        )
        if highest
        else ["No actionable findings."]
    )
    for key, title in (("newly_emerging", "Newly emerging"), ("worsening", "Worsening"), ("resolved", "Resolved"), ("manual_review", "Manual review"), ("invalidated_theses", "Invalidated theses")):
        rows = summary.get(key) or []
        lines.extend(["", f"## {title}", ""])
        if not rows:
            lines.append("None.")
            continue
        lines.extend(
            _md_table(
                ["Issuer", "Detail"],
                [[row.get("issuer_id"), row.get("statement") or row.get("state") or row.get("purchase_eligibility") or row.get("eligibility") or row.get("reason")] for row in rows[:100]],
            )
        )
    lines.extend(["", "## Research coverage by category", ""])
    coverage_rows = [
        [row.get("label"), row.get("issuers"), row.get("assessed_issuers"), _nav_text(row.get("nav")), _nav_text(row.get("assessed_nav")), row.get("assessed_nav_fraction")]
        for row in (summary.get("category_coverage") or {}).values()
    ]
    lines.extend(_md_table(["Category", "Issuers", "Assessed", "NAV", "Assessed NAV", "Assessed fraction"], coverage_rows) if coverage_rows else ["No category coverage available."])
    funnel = summary.get("research_funnel") or {}
    if funnel:
        lines.extend(["", "## Instrument-level coverage funnel", ""])
        stage_rows = [[stage, row.get("count"), _nav_text(row.get("nav"))] for stage, row in (funnel.get("stages") or {}).items()]
        lines.extend(_md_table(["Stage", "Issuers", "NAV"], stage_rows))
        lines.extend(["", "### Excluded instruments (not single operating companies)", ""])
        excluded = funnel.get("excluded") or []
        lines.extend(_md_table(["Issuer", "NAV", "Kind", "Reason"], [[r.get("issuer_id"), _nav_text(r.get("nav")), r.get("kind"), r.get("reason")] for r in excluded]) if excluded else ["None."])
        if funnel.get("eligible_but_unresolved"):
            lines.extend(["", "### Research-eligible but unresolved (unassessed, not healthy)", ""])
            lines.extend(_md_table(["Issuer", "NAV", "Reason"], [[r.get("issuer_id"), _nav_text(r.get("nav")), r.get("reason")] for r in funnel["eligible_but_unresolved"]]))
        if funnel.get("eligible_acquisition_failed"):
            lines.extend(["", "### Research-eligible but acquisition failed", ""])
            lines.extend(
                _md_table(["Issuer", "Ticker", "NAV", "Reason"], [[r.get("issuer_id"), r.get("ticker"), _nav_text(r.get("nav")), r.get("reason")] for r in funnel["eligible_acquisition_failed"]])
            )
    lines.extend(["", "## Unassessed exposure", ""])
    unassessed = summary.get("unassessed") or []
    lines.extend(
        _md_table(["Issuer", "NAV", "Reason"], [[row.get("issuer_id"), _nav_text(row.get("nav")), row.get("reason") or "no current analysis"] for row in unassessed]) if unassessed else ["None."]
    )
    lines.extend(["", "## Thesis changes", ""])
    thesis = report.get("thesis_changes") or []
    lines.extend(
        _md_table(
            ["Issuer", "Evolution", "Original as-of", "Assessed", "Material changes"],
            [[row.get("issuer_id"), row.get("evolution"), row.get("original_as_of"), row.get("assessed"), "; ".join(row.get("material_changes") or [])] for row in thesis],
        )
        if thesis
        else ["None."]
    )
    lines.extend(["", "## Management and governance", ""])
    management = report.get("management") or {}
    management_rows = [[row.get("issuer_id"), _nav_text(row.get("nav")), row.get("state"), row.get("assessed_fraction"), len(row.get("findings") or [])] for row in management.get("issuers") or []]
    lines.extend(_md_table(["Issuer", "NAV", "Coverage state", "Assessed fraction", "GOV findings"], management_rows) if management_rows else ["No governance coverage available."])
    lines.extend(["", "## Guidance history", ""])
    guidance = report.get("guidance_history") or {}
    guidance_rows = [
        [row.get("issuer_id"), _nav_text(row.get("nav")), row.get("commitments"), row.get("evaluated"), row.get("hit_rate"), row.get("directional_accuracy"), row.get("optimism_rate")]
        for row in guidance.get("issuers") or []
    ]
    lines.extend(_md_table(["Issuer", "NAV", "Commitments", "Evaluated", "Hit rate", "Directional", "Optimism"], guidance_rows) if guidance_rows else ["No guidance coverage available."])
    lines.extend(["", "## Actionable findings", ""])
    actionable = []
    for issuer_id, item in sorted((report.get("per_issuer") or {}).items()):
        for row in item.get("findings") or []:
            if row.get("status") in ("warning", "serious", "critical"):
                actionable.append([issuer_id, _nav_text(item.get("nav")), row.get("rule_id"), row.get("severity"), row.get("status"), row.get("category"), row.get("statement")])
    lines.extend(_md_table(["Issuer", "NAV", "Rule", "Severity", "Status", "Category", "Statement"], actionable[:250]) if actionable else ["None."])
    if report.get("limitations"):
        lines.extend(["", "## Limitations", ""])
        lines.extend(f"- {item}" for item in report["limitations"])
    lines.extend(["", f"<!-- {report.get('privacy') or 'Private portfolio report.'} -->", ""])
    return "\n".join(lines)


def _workbook_sheets(report: dict) -> list[dict]:
    summary = report.get("summary") or {}
    summary_rows = [
        ["Metric", "Value"],
        ["Portfolio", report.get("portfolio_id")],
        ["As of", report.get("as_of")],
        ["Base currency", report.get("base_currency")],
        ["Total NAV", report.get("total_nav")],
        ["Research-eligible NAV", report.get("research_eligible_nav")],
        ["Non-research eligible NAV", report.get("non_research_eligible_nav")],
        ["Affected research-eligible NAV", summary.get("affected_research_eligible_nav")],
        ["Research coverage", summary.get("research_coverage")],
        ["Unassessed NAV", report.get("unassessed_nav")],
        ["Unique issuers", report.get("issuer_count")],
        ["Research-eligible issuers", report.get("research_eligible_issuer_count")],
        ["Findings", summary.get("finding_count")],
        ["Highest severity", summary.get("highest_severity")],
    ]
    finding_rows = [["Issuer", "NAV", "Rule", "Category", "Status", "Severity", "Confidence", "Materiality", "Lifecycle", "Statement"]]
    for issuer_id, item in sorted((report.get("per_issuer") or {}).items()):
        for row in item.get("findings") or []:
            finding_rows.append(
                [
                    issuer_id,
                    item.get("nav"),
                    row.get("rule_id"),
                    row.get("category"),
                    row.get("status"),
                    row.get("severity"),
                    row.get("confidence"),
                    row.get("materiality"),
                    row.get("lifecycle"),
                    row.get("statement"),
                ]
            )
    coverage_rows = [["Issuer", "NAV", "Overall", "Assessed fraction", "Category", "Category state", "Category assessed fraction", "Applicable rules", "Actionable findings"]]
    for issuer_id, item in sorted((report.get("per_issuer") or {}).items()):
        coverage = item.get("coverage") or {}
        if not coverage:
            coverage_rows.append([issuer_id, item.get("nav"), "unassessed", None, "all", "unassessed", None, None, None])
            continue
        for category, detail in (coverage.get("categories") or {}).items():
            coverage_rows.append(
                [
                    issuer_id,
                    item.get("nav"),
                    coverage.get("overall"),
                    coverage.get("assessed_fraction"),
                    category,
                    detail.get("state"),
                    detail.get("assessed_fraction"),
                    detail.get("applicable_rules"),
                    detail.get("actionable_findings"),
                ]
            )
    thesis_rows = [["Issuer", "Ticker", "Evolution", "Price vs fundamentals", "Original as-of", "Assessed", "Material changes"]]
    for row in report.get("thesis_changes") or []:
        thesis_rows.append(
            [
                row.get("issuer_id"),
                row.get("ticker"),
                row.get("evolution"),
                row.get("price_vs_fundamentals"),
                row.get("original_as_of"),
                row.get("assessed"),
                "; ".join(row.get("material_changes") or []),
            ]
        )
    management_rows = [["Issuer", "NAV", "Coverage state", "Assessed fraction", "GOV findings", "GOV rules"]]
    for row in (report.get("management") or {}).get("issuers") or []:
        management_rows.append(
            [
                row.get("issuer_id"),
                row.get("nav"),
                row.get("state"),
                row.get("assessed_fraction"),
                len(row.get("findings") or []),
                ", ".join(as_text(finding.get("rule_id")) for finding in row.get("findings") or []),
            ]
        )
    guidance_rows = [["Issuer", "NAV", "Commitments", "Evaluated", "Hits", "Hit rate", "Directional accuracy", "Optimism rate", "Deadline slips", "Definition changes", "Abandoned"]]
    for row in (report.get("guidance_history") or {}).get("issuers") or []:
        counts = row.get("counts") or {}
        guidance_rows.append(
            [
                row.get("issuer_id"),
                row.get("nav"),
                row.get("commitments"),
                row.get("evaluated"),
                row.get("hits"),
                row.get("hit_rate"),
                row.get("directional_accuracy"),
                row.get("optimism_rate"),
                counts.get("deadline_slips"),
                counts.get("definition_changes"),
                counts.get("abandoned"),
            ]
        )
    return [
        {"name": "Summary", "rows": summary_rows},
        {"name": "Findings", "rows": finding_rows},
        {"name": "Coverage", "rows": coverage_rows},
        {"name": "Thesis", "rows": thesis_rows},
        {"name": "Management", "rows": management_rows},
        {"name": "Guidance", "rows": guidance_rows},
    ]


def write_portfolio_xlsx(report: dict, path: str | Path) -> Path:
    """Write the private multi-sheet Excel workbook."""
    target = Path(path)
    write_xlsx(_workbook_sheets(report), target)
    return target


def write_portfolio_reports(report: dict, *, out_dir: str | Path = DEFAULT_OUT_DIR, formats: tuple[str, ...] = ("md", "json", "xlsx")) -> dict[str, str]:
    """Write private Markdown/JSON/Excel reports under ``out_dir`` and return their paths."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    command = as_text(report.get("command") or report.get("view") or "report").casefold().replace(" ", "-") or "report"
    base = f"portfolio-{command}"
    paths: dict[str, str] = {}
    for output_format in formats:
        if output_format == "md":
            path = out / f"{base}.md"
            path.write_text(render_portfolio_markdown(report), encoding="utf-8")
        elif output_format == "json":
            path = out / f"{base}.json"
            path.write_text(report_to_json(report), encoding="utf-8")
        elif output_format == "xlsx":
            path = out / f"{base}.xlsx"
            write_portfolio_xlsx(report, path)
        else:
            raise ValueError(f"unknown portfolio report format: {output_format}")
        paths[output_format] = str(path)
    return paths


__all__ = [
    "DEFAULT_ANALYSES_DIR",
    "DEFAULT_CACHE_DIR",
    "DEFAULT_OUT_DIR",
    "DEFAULT_THESIS_FILE",
    "build_portfolio_report",
    "public_report",
    "render_portfolio_markdown",
    "render_portfolio_text",
    "resolve_positions",
    "write_portfolio_reports",
    "write_portfolio_xlsx",
]
