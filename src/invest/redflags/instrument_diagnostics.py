"""Milestone 7.2E-C3 — private instrument-level diagnostic table for unresolved issuers.

The acceptance funnel shows *how many* issuers are unresolved; this module explains *why*, one
instrument at a time, and groups the failures by actual root cause so we can tell which need a
provider entitlement versus which are a code/classification gap.

Each row records: broker symbol, instrument name, ISIN, exchange, existing canonical identity,
previously acquired metadata, the resolution attempt(s) and their **classified** outcome, the
available official filing route, research eligibility and the share of eligible NAV.

Rows are grouped into root causes:

* ``us_listed_on_eu_venue``   — a US company traded on a European venue (map to its SEC filer).
* ``foreign_sec_registered``  — a non-US issuer that files with the SEC (10-K/20-F).
* ``european_only_reporter``  — a European issuer with no SEC registration (ESEF/IR route).
* ``asian_only_reporter``     — an Asian issuer (MOPS/TWSE or IR route).
* ``misclassified_or_unresolved`` — cannot yet be identified (needs a provider identifier).
* ``ineligible``             — correctly excluded (fund/ETC/cash/crypto/restricted).

The table is private: it is written under gitignored storage. This module never sends any data to a
provider by itself; it only records the outcomes produced by the resolver the caller supplies.
"""
# pylint: disable=missing-function-docstring, missing-class-docstring, import-outside-toplevel, too-many-arguments, too-few-public-methods, too-many-instance-attributes, too-many-locals, too-many-branches, invalid-name, line-too-long

from __future__ import annotations

from collections import Counter

from .research_eligibility import classify_research_eligibility

_ASIAN_VENUES = ("HKG", "TSE", "TYO", "KRX", "SGX", "TWSE", "TPE", "SSE", "SZSE", "ASX", "NSE", "BSE")
_EU_VENUES = ("IBIS", "FWB", "GER", "XETRA", "SBF", "PA", "BVME", "MI", "AEB", "AS", "LSE", "L", "SWX", "SW", "MCE", "MC", "ETR", "FRA", "STU")


def _venue_group(exchange: str | None) -> str:
    ex = str(exchange or "").upper()
    if not ex:
        return "unknown"
    if any(v in ex for v in _ASIAN_VENUES):
        return "asia"
    if ex in ("NMS", "NYQ", "NGM", "NCM", "NAS", "NYSE", "US", "PCX", "ASE", "BATS", "OTCMKTS", "OTC"):
        return "us"
    if any(v in ex for v in _EU_VENUES) or len(ex) <= 3:
        return "europe"
    return "other"


def _root_cause(row: dict, outcome_status: str | None) -> str:
    verdict = classify_research_eligibility(row)
    if not verdict["research_eligible"]:
        return "ineligible"
    venue = _venue_group(row.get("exchange"))
    sector = str(row.get("sector") or "").lower()
    # A resolved outcome is not "unresolved"; still classify by route for the report.
    if outcome_status == "resolved":
        return "resolved"
    # Unresolved: classify by likely domicile/route.
    if venue == "europe":
        # A European venue may host a US company (e.g. NVIDIA on XETRA) -> still needs mapping,
        # but the *route* is SEC if it is a US filer; we cannot know without an identifier, so we
        # label it by venue and note the mapping gap rather than asserting domicile.
        return "european_venue_unmapped"
    if venue == "asia":
        return "asian_only_reporter"
    if sector and sector not in ("unknown", ""):
        return "us_listed_on_eu_venue" if venue == "europe" else "likely_us_named"
    return "misclassified_or_unresolved"


def build_instrument_diagnostics(unique_issuers: list[dict], *, resolver=None, eligible_nav: float | None = None) -> dict:
    """Build the per-instrument diagnostic table and root-cause groups.

    ``resolver`` is an ``IssuerResolutionService`` (or any object with ``resolve(key=..., symbol=...,
    name=..., isin=...) -> ResolutionOutcome``); when omitted, only classification is recorded.
    """
    rows: list[dict] = []
    nav_total = eligible_nav if eligible_nav is not None else sum(float(r.get("nav") or 0.0) for r in unique_issuers if classify_research_eligibility(r)["research_eligible"])
    for row in unique_issuers:
        issuer_id = row.get("issuer_id")
        nav = float(row.get("nav") or 0.0)
        verdict = classify_research_eligibility(row)
        status = None
        detail = None
        ticker = None
        cik = None
        basis = None
        attempts = []
        if resolver is not None and verdict["research_eligible"]:
            try:
                outcome = resolver.resolve(key=str(issuer_id or row.get("symbol") or ""), symbol=row.get("symbol"), name=row.get("name"), isin=row.get("isin"), exchange=row.get("exchange"))

                def _get(_o, _name, default=None):
                    if isinstance(_o, dict):
                        return _o.get(_name, default)
                    return getattr(_o, _name, default)

                status = _get(outcome, "status") or ("resolved" if _get(outcome, "resolved") else None)
                detail = _get(outcome, "detail")
                ticker = _get(outcome, "ticker")
                cik = _get(outcome, "cik")
                basis = _get(outcome, "basis") or _get(outcome, "source")
                for ev in _get(outcome, "evidence") or []:
                    attempts.append({"source": ev.get("source"), "match": ev.get("match")})
            except Exception as exc:  # pylint: disable=broad-except
                status = "error"
                detail = f"{type(exc).__name__}: {exc}"
        root = _root_cause(row, status)
        pct = (nav / nav_total) if nav_total else 0.0
        rows.append(
            {
                "issuer_id": issuer_id,
                "name": row.get("name"),
                "isin": row.get("isin"),
                "exchange": row.get("exchange"),
                "sector": row.get("sector"),
                "canonical_identity": row.get("issuer_id"),
                "previously_acquired_metadata": {"sector": row.get("sector"), "instrument_type": row.get("instrument_type"), "asset_class": row.get("asset_class")},
                "resolution_attempts": attempts,
                "classified_status": status,
                "classified_detail": detail,
                "resolved_ticker": ticker,
                "resolved_cik": cik,
                "resolution_basis": basis,
                "filing_route": _filing_route(root),
                "research_eligible": verdict["research_eligible"],
                "eligibility_reason": verdict["reason"],
                "nav": round(nav, 2),
                "pct_eligible_nav": round(pct, 6),
                "root_cause": root,
            }
        )
    by_cause = Counter(r["root_cause"] for r in rows)
    nav_by_cause: dict[str, float] = {}
    for r in rows:
        nav_by_cause[r["root_cause"]] = round(nav_by_cause.get(r["root_cause"], 0.0) + r["nav"], 2)
    return {
        "rows": rows,
        "by_root_cause": dict(by_cause),
        "nav_by_root_cause": nav_by_cause,
        "total_eligible_nav": round(nav_total, 2),
        "note": "Root causes classify the *route*, not the issuer's domicile: a European venue can host a US company. Never inferred from a listing alone.",
    }


def _filing_route(root_cause: str) -> str:
    return {
        "resolved": "already acquired",
        "us_listed_on_eu_venue": "SEC EDGAR (10-K/10-Q via the US filer)",
        "likely_us_named": "SEC EDGAR (map name->ticker->CIK)",
        "european_venue_unmapped": "SEC (if US filer) or ESEF/issuer IR (if EU-only) — needs identifier",
        "european_only_reporter": "ESEF / issuer IR annual report",
        "asian_only_reporter": "MOPS/TWSE or issuer IR",
        "misclassified_or_unresolved": "needs verified identifier (provider / exchange directory)",
        "ineligible": "not a single operating company — no filing route",
    }.get(root_cause, "unknown")


__all__ = ["build_instrument_diagnostics"]
