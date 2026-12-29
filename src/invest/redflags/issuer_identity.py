"""Verified issuer identity enrichment for portfolio research reuse (Milestone 7.5.2 WP5).

The resolver stores verified broker-listing → issuer mappings separately from failed attempts in
``.cache/redflags/issuer_identities.json``.  This module applies those verified mappings to
resolved portfolio rows so that:

* a German/European broker code (WKN-like symbol) can reuse cached company research filed under
  the canonical issuer ticker (e.g. ``MSF`` → ``MSFT``, ``A58`` → ``ELV``);
* multiple listings/accounts of the same economic issuer are grouped once for acquisition while
  their listing-specific values and currencies remain independent;
* verified fund/ETF identities are recognised as non-company holdings instead of company
  research candidates;
* fuzzy name matches are re-validated and collisions (e.g. ``LEONARDO SPA`` vs ``Leonardo DRS``)
  are rejected rather than reused.

The cache is private (gitignored).  No network access is performed here.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..coercion import as_text_or_empty as as_text
from .issuer_resolution import _distinctive_tokens
from .resolution_outcomes import VERIFIED_STORE, normalise_name

_FUND_BASES = {"finnhub_fund_listed"}
_NON_COMPANY_PATTERNS = re.compile(r"\b(bitcoin|ethereum|crypto|gold trust|physical gold|etf|ucits|fund)\b", re.IGNORECASE)


def normalise_symbol(value: Any) -> str:
    return re.sub(r"[^A-Z0-9]", "", as_text(value).upper())


def _fresh(record: dict, now: datetime | None = None) -> bool:
    expires = record.get("expires_at")
    if not expires:
        return True
    try:
        return datetime.fromisoformat(str(expires)) > (now or datetime.now(UTC))
    except ValueError:
        return False


def _evidence_description(entry: dict) -> str:
    for row in entry.get("evidence") or []:
        if isinstance(row, dict) and as_text(row.get("description")):
            return as_text(row.get("description"))
    return ""


def _matched_name(entry: dict) -> str:
    identifiers = (entry.get("identifiers") or {}).get("identifiers") if isinstance(entry.get("identifiers"), dict) else {}
    identifiers = identifiers if isinstance(identifiers, dict) else {}
    for key in ("issuer", "ticker"):
        value = (identifiers.get(key) or {}).get("value")
        if as_text(value):
            return as_text(value)
    return ""


def _fuzzy_match_is_plausible(entry: dict) -> tuple[bool, str]:
    """Reject provider fuzzy-name matches that equate different companies.

    A fuzzy SEC name match is accepted only when the distinctive issuer tokens agree, or when
    the provider description explicitly marks a depositary receipt (`ADR`/`ADS`/`sponsored ADR`)
    and its tokens are a prefix subset of the registered issuer name (e.g. TSMC ADR).  A company
    whose provider name is a shorter prefix of a different company (Leonardo SPA → Leonardo DRS)
    is rejected because the matched issuer has an extra distinctive token (`DRS`).
    """
    basis = as_text(entry.get("basis")).casefold()
    if "sec_fuzzy_name" not in basis:
        return True, ""
    description = _evidence_description(entry)
    matched = _matched_name(entry)
    query_tokens = _distinctive_tokens(description)
    matched_tokens = _distinctive_tokens(matched)
    if not query_tokens or not matched_tokens:
        return False, "fuzzy SEC name match has no comparable issuer name tokens"
    if query_tokens == matched_tokens:
        return True, ""
    if query_tokens < matched_tokens and re.search(r"\b(ADR|ADS|DEPOSITARY|SP\s+ADR)\b", description.upper()):
        return True, ""
    return False, f"fuzzy SEC name collision: '{description}' does not identify '{matched}'"


def _entry_non_company(entry: dict) -> str | None:
    basis = as_text(entry.get("basis")).casefold()
    detail = as_text(entry.get("detail")).casefold()
    description = _evidence_description(entry)
    matched = _matched_name(entry)
    combined = " ".join([description, matched, detail])
    if basis in _FUND_BASES or "fund/etf" in detail:
        return "fund"
    if re.search(r"\b(bitcoin|ethereum|crypto)\b", combined, re.IGNORECASE):
        return "crypto"
    if _NON_COMPANY_PATTERNS.search(description) and not entry.get("cik"):
        return "fund"
    return None


def _identity_record(key: str, entry: dict) -> dict:
    identifiers = (entry.get("identifiers") or {}).get("identifiers") if isinstance(entry.get("identifiers"), dict) else {}
    identifiers = identifiers if isinstance(identifiers, dict) else {}

    def identifier(field: str) -> str | None:
        value = (identifiers.get(field) or {}).get("value")
        return as_text(value) or None

    venue_info = {}
    for row in entry.get("evidence") or []:
        if isinstance(row, dict) and isinstance(row.get("venue"), dict):
            venue_info = row["venue"]
            break
    adr = bool((entry.get("identifiers") or {}).get("adr")) if isinstance(entry.get("identifiers"), dict) else False
    adr_ratio = (entry.get("identifiers") or {}).get("adr_ratio") if isinstance(entry.get("identifiers"), dict) else None
    plausible, reason = _fuzzy_match_is_plausible(entry)
    non_company = _entry_non_company(entry)
    cik = as_text(entry.get("cik")) or None
    ticker = identifier("ticker") or as_text(entry.get("ticker")) or None
    issuer_name = identifier("issuer") or as_text(entry.get("name")) or None
    if non_company in {"fund", "crypto"}:
        return {
            "key": key,
            "status": "resolved_non_company",
            "non_company_kind": non_company,
            "research_eligible": False,
            "canonical_ticker": None,
            "canonical_cik": None,
            "canonical_name": issuer_name or _evidence_description(entry) or key,
            "exchange": as_text(entry.get("exchange")) or venue_info.get("venue"),
            "mic": identifier("mic") or venue_info.get("mic"),
            "country_hint": venue_info.get("country"),
            "basis": entry.get("basis"),
            "detail": entry.get("detail"),
            "evidence_validated": plausible,
            "validation_reason": reason or None,
        }
    if not plausible:
        return {
            "key": key,
            "status": "collision_rejected",
            "non_company_kind": None,
            "research_eligible": True,
            "canonical_ticker": None,
            "canonical_cik": None,
            "canonical_name": _evidence_description(entry) or issuer_name or key,
            "exchange": as_text(entry.get("exchange")) or venue_info.get("venue"),
            "mic": identifier("mic") or venue_info.get("mic"),
            "country_hint": venue_info.get("country"),
            "basis": entry.get("basis"),
            "detail": entry.get("detail"),
            "evidence_validated": False,
            "validation_reason": reason,
            "rejected_sec_ticker": ticker,
            "rejected_sec_cik": cik,
        }
    return {
        "key": key,
        "status": "verified",
        "non_company_kind": None,
        "research_eligible": True,
        "canonical_ticker": ticker,
        "canonical_cik": cik,
        "canonical_name": issuer_name,
        "exchange": as_text(entry.get("exchange")) or venue_info.get("venue"),
        "mic": identifier("mic") or venue_info.get("mic"),
        "country_hint": venue_info.get("country"),
        "listing_symbol": identifier("symbol"),
        "adr": adr,
        "adr_ratio": adr_ratio,
        "basis": entry.get("basis"),
        "detail": entry.get("detail"),
        "evidence_validated": True,
        "validation_reason": None,
    }


def load_verified_identities(path: str | Path | None = None, *, now: datetime | None = None) -> dict[str, dict]:
    """Load and validate verified identities keyed by original symbol/name plus normalized keys."""
    store_path = Path(path) if path else VERIFIED_STORE
    try:
        raw = json.loads(store_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    identities: dict[str, dict] = {}
    for key, entry in raw.items():
        if not isinstance(entry, dict) or not _fresh(entry, now):
            continue
        record = _identity_record(str(key), entry)
        identities[str(key).casefold()] = record
        symbol = normalise_symbol(key)
        if symbol:
            identities.setdefault(f"sym:{symbol}", record)
        name = normalise_name(key)
        if name:
            identities.setdefault(f"name:{name}", record)
        canonical = record.get("canonical_ticker")
        if canonical:
            identities.setdefault(f"sym:{normalise_symbol(canonical)}", record)
        for field, prefix in (("canonical_cik", "cik"), ("isin", "isin")):
            value = normalise_symbol(record.get(field))
            if value:
                identities.setdefault(f"{prefix}:{value}", record)
    return identities


def _venue_compatible(issuer: dict, record: dict) -> bool:
    """Reject a bare-symbol SEC fallback when it contradicts a non-US broker venue."""
    requested = as_text(issuer.get("exchange"))
    if not requested:
        return True
    try:
        from .issuer_resolution import normalise_venue_to_mic

        requested_mic = normalise_venue_to_mic(requested)
        record_mic = as_text(record.get("mic")) or normalise_venue_to_mic(record.get("exchange"))
    except Exception:
        requested_mic = record_mic = None
    if record_mic:
        return requested_mic is None or requested_mic == record_mic
    # A bare SEC ticker/name lookup without venue evidence must not capture a broker code
    # listed on a non-US venue (for example MC on SBF vs Moelis & Co's US ticker).
    basis = as_text(record.get("basis")).casefold()
    if requested_mic and requested_mic not in {"XNYS", "XNAS", "XASE", "ARCX", "BATS", "IEXG"} and basis in {"sec_ticker", "sec_name_match"}:
        # Cross-listings can legitimately map a local symbol to a US ADR ticker, but only
        # when the verified record names the same company. A bare symbol collision does not.
        issuer_tokens = _distinctive_tokens(as_text(issuer.get("name") or issuer.get("issuer_name")))
        record_tokens = _distinctive_tokens(as_text(record.get("canonical_name")))
        if issuer_tokens and record_tokens:
            overlap = len(issuer_tokens & record_tokens) / min(len(issuer_tokens), len(record_tokens))
            if overlap >= 0.5:
                return True
        return False
    return True


def _identity_candidate_keys(issuer: dict) -> list[str]:
    candidates: list[str] = []
    for field, prefix in (("isin", "isin"), ("cik", "cik"), ("canonical_cik", "cik")):
        value = normalise_symbol(issuer.get(field))
        if value:
            candidates.append(f"{prefix}:{value}")
    for field in ("symbol", "ticker", "issuer_id"):
        value = as_text(issuer.get(field))
        if value:
            candidates.append(value.casefold())
            candidates.append(f"sym:{normalise_symbol(value)}")
    for field in ("name", "issuer_name"):
        value = as_text(issuer.get(field))
        if value:
            candidates.append(value.casefold())
            name = normalise_name(value)
            if name:
                candidates.append(f"name:{name}")
    resolved = issuer.get("resolved_identity") if isinstance(issuer.get("resolved_identity"), dict) else {}
    for field in ("canonical_ticker", "listing_symbol", "key"):
        value = as_text(resolved.get(field))
        if value:
            candidates.append(value.casefold())
            candidates.append(f"sym:{normalise_symbol(value)}")
    return list(dict.fromkeys(candidates))


def _identity_candidates(issuer: dict, identities: dict[str, dict]) -> list[dict]:
    return [identities[key] for key in _identity_candidate_keys(issuer) if key in identities]


def lookup_verified_identity(issuer: dict, identities: dict[str, dict] | None = None) -> dict | None:
    """Find a venue-compatible verified identity for a broker/resolved issuer row."""
    if identities is None:
        identities = load_verified_identities()
    if not identities or not isinstance(issuer, dict):
        return None
    seen: set[str] = set()
    for record in _identity_candidates(issuer, identities):
        marker = str(record.get("key") or record.get("canonical_ticker") or id(record))
        if marker in seen:
            continue
        seen.add(marker)
        if _venue_compatible(issuer, record):
            return record
    return None


def enrich_issuer_identity(issuer: dict, identities: dict[str, dict] | None = None) -> dict:
    """Return a copy of an issuer row enriched with verified canonical identity information."""
    if not isinstance(issuer, dict):
        return issuer
    records = _identity_candidates(issuer, identities if identities is not None else load_verified_identities())
    record = lookup_verified_identity(issuer, identities)
    updated = dict(issuer)
    if record is None or record.get("evidence_validated") is not True or record.get("status") == "collision_rejected":
        rejected = record or next((item for item in records if item.get("evidence_validated") is not True or item.get("status") == "collision_rejected"), None)
        if rejected is not None:
            detail = rejected.get("validation_reason") or rejected.get("detail") or "candidate identity was rejected by venue/name validation"
            updated["identity_conflict"] = {
                "code": "verified_identity_conflict",
                "detail": f"identity_conflict: {detail}; cache reuse and paid acquisition blocked until confirmed",
                "candidate_ticker": rejected.get("canonical_ticker"),
                "candidate_cik": rejected.get("canonical_cik"),
                "required_confirmation": "confirm the issuer identity and canonical research ticker/CIK for this broker listing",
            }
            updated["identity_status"] = "conflict"
        updated.setdefault("resolved_identity", None)
        return updated
    updated["resolved_identity"] = record
    if record.get("status") == "resolved_non_company" or record.get("non_company_kind"):
        updated["research_eligible"] = False
        updated["fund_like"] = True
        updated["non_research_reason"] = f"verified identity is a {record.get('non_company_kind') or 'non-company'} instrument"
        return updated
    if record.get("canonical_ticker"):
        updated["canonical_ticker"] = record.get("canonical_ticker")
        updated.setdefault("ticker", record.get("canonical_ticker"))
        updated.setdefault("symbol", record.get("canonical_ticker"))
    if record.get("canonical_cik"):
        updated["canonical_cik"] = record.get("canonical_cik")
        updated.setdefault("cik", record.get("canonical_cik"))
    if record.get("canonical_name"):
        updated["canonical_name"] = record.get("canonical_name")
    updated["issuer_identifiers"] = {
        "ticker": record.get("canonical_ticker"),
        "cik": record.get("canonical_cik"),
        "name": record.get("canonical_name"),
        "isin": issuer.get("isin"),
        "venue": record.get("exchange"),
        "mic": record.get("mic"),
        "country_hint": record.get("country_hint"),
        "adr": record.get("adr"),
        "adr_ratio": record.get("adr_ratio"),
        "basis": record.get("basis"),
        "evidence_validated": record.get("evidence_validated"),
    }
    updated["issuer_aliases"] = sorted(
        {
            value
            for value in (
                as_text(issuer.get("symbol")),
                as_text(issuer.get("ticker")),
                as_text(record.get("canonical_ticker")),
                as_text(record.get("canonical_name")),
            )
            if value
        }
    )
    return updated
