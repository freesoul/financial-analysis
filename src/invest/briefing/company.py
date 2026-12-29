"""Milestone 7.6 — compact company research extraction for the daily briefing.

This module is the briefing layer's *research inventory* reader.  It looks up
already-computed company analyses by targeted ticker-derived paths only (it
never scans or revalidates every JSON file under a cache root), extracts a
small deterministic summary from each compatible, point-in-time-valid
analysis, caches that extraction by file fingerprint so unchanged multi-MB
analyses are not re-parsed on every daily run, and compares successive
summaries to detect material company developments, thesis evolution and
valuation movement.

No number is invented here: missing evidence is reported as
``unavailable`` with an explicit reason, withheld (diagnostic-only)
valuations are never exposed as authoritative values, and price movement
alone never invalidates or validates a thesis.
"""

# pylint: disable=too-many-lines,too-many-branches,too-many-statements,too-many-locals,too-many-return-statements,too-many-arguments,broad-exception-caught

from __future__ import annotations

import hashlib
import json
import re
from datetime import timedelta
from pathlib import Path
from typing import Any

from ..redflags.portfolio_service import (  # pylint: disable=import-error
    _analysis_as_of_text,
    _analysis_is_current,
    _analysis_schema_status,
    _analysis_ticker_of,
    _unwrap_analysis_document,
)
from .contracts import (
    THESIS_STATE_ALIASES,
    THESIS_STATES,
    as_dict,
    as_list,
    as_of_text,
    bounded_text,
    compact_value,
    first_present,
    iso_utc,
    make_development,
    parse_datetime,
    relative_change,
    round_or_none,
    rounded_number,
    sha256_json,
    short_hash,
)

__all__ = [
    "assess_theses",
    "attribute_valuation_change",
    "build_company_state_payload",
    "build_research_inventory",
    "compare_valuations",
    "detect_company_developments",
    "extract_company_summary",
]

_ANALYSIS_SCHEMA = "m7_6_company_research_inventory_v1"
_STATE_SCHEMA = "m7_6_company_state_v1"

_MAX_LIST = 12


def _normalise_key(value: Any) -> str:
    """Normalise a ticker/name/CIK value for identity comparison."""
    return re.sub(r"[^a-z0-9]", "", str(value or "").casefold())


def _fingerprint(payload: Any) -> str:
    """Return the deterministic fingerprint of a normalised substructure."""
    return sha256_json(compact_value(payload, depth=0, limit=_MAX_LIST))


def _evidence_ids(*candidates: Any, limit: int = 20) -> list[str]:
    """Collect bounded evidence identifiers from nested candidates."""
    found: list[str] = []
    seen: set[str] = set()

    def _walk(value: Any, depth: int) -> None:
        if depth > 3 or len(found) >= limit:
            return
        if isinstance(value, str):
            lowered = value.casefold()
            if ("evidence" in lowered or (len(value) >= 6 and value[:2].isalpha())) and value not in seen:
                seen.add(value)
                found.append(value)
        elif isinstance(value, dict):
            for key in ("evidence_id", "evidence_ids", "id", "source_id"):
                raw = value.get(key)
                if isinstance(raw, list):
                    for item in raw:
                        _walk(item, depth + 1)
                elif raw is not None:
                    _walk(raw, depth + 1)
            for item in value.values():
                _walk(item, depth + 1)
        elif isinstance(value, list):
            for item in value:
                _walk(item, depth + 1)

    for candidate in candidates:
        _walk(candidate, 0)
    return found[:limit]


# ---------------------------------------------------------------------------
# Targeted lookup (never a full-library scan)
# ---------------------------------------------------------------------------


def _ticker_candidates(issuer: dict) -> list[str]:
    """Return ordered unique ticker/symbol candidates for one issuer."""
    raw: list[Any] = []
    for key in ("ticker", "symbol", "analysis_ticker", "canonical_ticker", "listing_symbol"):
        if issuer.get(key):
            raw.append(issuer.get(key))
    identity = as_dict(issuer.get("resolved_identity"))
    for key in ("canonical_ticker", "listing_symbol", "ticker", "symbol"):
        if identity.get(key):
            raw.append(identity.get(key))
    tickers = issuer.get("tickers") or issuer.get("symbols") or []
    if isinstance(tickers, list):
        raw.extend(tickers)
    elif tickers:
        raw.append(tickers)
    listings = issuer.get("listings") or []
    if isinstance(listings, list):
        for listing in listings:
            if isinstance(listing, dict):
                raw.append(listing.get("symbol") or listing.get("ticker"))
    issuer_id = issuer.get("issuer_id")
    if issuer_id and _normalise_key(issuer_id) and " " not in str(issuer_id):
        raw.append(issuer_id)
    result: list[str] = []
    seen: set[str] = set()
    for value in raw:
        text = bounded_text(value, limit=20)
        if text and text.casefold() not in seen:
            seen.add(text.casefold())
            result.append(text)
    return result


def _candidate_paths(issuer: dict, analyses_dir: str, cache_root: str) -> list[Path]:
    """Return the bounded targeted candidate paths for one issuer."""
    paths: list[Path] = []
    seen: set[str] = set()

    def _add(path: Path) -> None:
        key = str(path)
        if key not in seen:
            seen.add(key)
            paths.append(path)

    for key in ("source_path", "analysis_path", "path", "analysis_file"):
        explicit = issuer.get(key)
        if explicit:
            _add(Path(str(explicit)))
    analyses = Path(analyses_dir)
    cache = Path(cache_root)
    for ticker in _ticker_candidates(issuer):
        for variant in dict.fromkeys((ticker, ticker.upper(), ticker.lower(), ticker.casefold())):
            _add(analyses / f"{variant}.json")
            _add(analyses / variant / "analysis.json")
        _add(cache / ticker.casefold() / "analysis.json")
        _add(cache / ticker.lower() / "analysis.json")
        _add(cache / ticker.upper() / "analysis.json")
        _add(cache / f"{ticker}.json")
    return paths


def _file_fingerprint(path: Path) -> dict:
    """Return a cheap deterministic file fingerprint (size + mtime + path)."""
    stat = path.stat()
    return {
        "path": str(path),
        "size": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
        "fingerprint": f"{path}|{stat.st_size}|{stat.st_mtime_ns}",
    }


def _previous_cache_entries(previous_state: dict | None, extraction_cache: dict | None) -> dict[str, dict]:
    """Index reusable extractions from an explicit cache and/or previous state."""
    entries: dict[str, dict] = {}

    def _index(key: Any, entry: Any) -> None:
        if not isinstance(entry, dict) or not isinstance(entry.get("summary"), dict):
            return
        text_key = str(key)
        entries[text_key] = entry
        source = as_dict(entry.get("source"))
        for alias in (source.get("path"), source.get("fingerprint")):
            if alias:
                entries[str(alias)] = entry

    def _index_mapping(mapping: Any) -> None:
        if isinstance(mapping, dict):
            for key, entry in mapping.items():
                _index(key, entry)

    _index_mapping(extraction_cache)
    if isinstance(previous_state, dict):
        _index_mapping(previous_state.get("extraction_cache"))
        nested_payload = as_dict(previous_state.get("state_payload"))
        if nested_payload:
            _index_mapping(nested_payload.get("extraction_cache"))
            companies_nested = _companies_from_state(nested_payload)
            for company in companies_nested.values():
                summary = company.get("summary") or company.get("cached_summary")
                source = as_dict(company.get("source"))
                if isinstance(summary, dict) and source.get("fingerprint"):
                    _index(source.get("fingerprint"), {"summary": summary, "source": source})
        companies = _companies_from_state(previous_state)
        for company in companies.values():
            if not isinstance(company, dict):
                continue
            source = as_dict(company.get("source"))
            summary = company.get("summary") or company.get("cached_summary")
            if isinstance(summary, dict):
                entry = {"summary": summary, "source": source}
                if source.get("fingerprint"):
                    _index(source.get("fingerprint"), entry)
                if source.get("path"):
                    _index(source.get("path"), entry)
    return entries


def _cache_hit(fingerprint_info: dict, entries: dict[str, dict]) -> dict | None:
    """Return a reusable extraction entry for a fingerprint, if present."""
    for key in (fingerprint_info.get("fingerprint"), fingerprint_info.get("path")):
        entry = entries.get(str(key)) if key else None
        if entry is None:
            continue
        source = as_dict(entry.get("source"))
        # A path-only hit still requires a matching size/mtime fingerprint.
        if source.get("fingerprint") and source.get("fingerprint") != fingerprint_info.get("fingerprint"):
            continue
        if source.get("size") is not None and source.get("size") != fingerprint_info.get("size"):
            continue
        if source.get("mtime_ns") is not None and source.get("mtime_ns") != fingerprint_info.get("mtime_ns"):
            continue
        return entry
    return None


def _identity_matches(analysis: dict, issuer: dict) -> bool:
    """Return whether an analysis verifiably matches the requested issuer."""
    tickers = {_normalise_key(t) for t in _ticker_candidates(issuer) if _normalise_key(t)}
    cik = _normalise_key(
        first_present(
            as_dict(analysis.get("identity")),
            "cik",
            default=first_present(as_dict(analysis.get("profile")), "cik"),
        )
    )
    issuer_cik = _normalise_key(first_present(issuer, "cik", "CIK"))
    analysis_ticker = _normalise_key(_analysis_ticker_of(analysis))
    identity_tickers = set()
    for container in (analysis.get("identity"), analysis.get("profile"), analysis.get("market")):
        block = as_dict(container)
        for value in as_list(block.get("tickers")):
            identity_tickers.add(_normalise_key(value))
    if tickers and (analysis_ticker in tickers or identity_tickers & tickers):
        return True
    if cik and issuer_cik and cik.lstrip("0") == issuer_cik.lstrip("0"):
        return True
    issuer_name = _normalise_key(first_present(issuer, "name", "issuer_name"))
    analysis_name = _normalise_key(first_present(as_dict(analysis.get("identity")), "name", default=first_present(as_dict(analysis.get("profile")), "name")))
    if issuer_name and analysis_name and issuer_name == analysis_name:
        return True
    return not tickers and not cik and not issuer_name


def _select_analysis(document: Any, issuer: dict) -> dict | None:
    """Select the matching full analysis from a (possibly wrapped) document."""
    if not isinstance(document, dict):
        return None
    candidates: list[dict] = []

    def _collect(doc: Any) -> None:
        unwrapped = _unwrap_analysis_document(doc)
        if unwrapped is not None:
            candidates.append(unwrapped)
        if isinstance(doc, dict):
            for item in as_list(doc.get("results")):
                _collect(item)
            embedded = doc.get("analysis")
            if isinstance(embedded, dict):
                _collect(embedded)

    _collect(document)
    if not candidates:
        return None
    for candidate in candidates:
        if _identity_matches(candidate, issuer):
            return candidate
    return candidates[0] if len(candidates) == 1 and not _ticker_candidates(issuer) else None


def _load_document(path: Path) -> tuple[Any, str]:
    """Load a JSON document and return it with its content SHA-256."""
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    return json.loads(raw.decode("utf-8")), digest


# ---------------------------------------------------------------------------
# Compact summary extraction
# ---------------------------------------------------------------------------


def _period_rows(analysis: dict) -> list[dict]:
    """Find and merge financial period rows from known analysis locations."""
    package = as_dict(analysis.get("financial_package"))
    locations: list[Any] = [
        package.get("statements"),
        package.get("statement_rows"),
        package.get("periods"),
        package.get("financials"),
        as_dict(package.get("company_inputs")).get("statements"),
        as_dict(package.get("company_inputs")).get("financials"),
        as_dict(package.get("company_inputs")).get("periods"),
        analysis.get("financials"),
        analysis.get("fundamentals"),
        analysis.get("statements"),
        analysis.get("financial_periods"),
    ]
    merged: dict[str, dict] = {}
    loose_rows: list[dict] = []
    for location in locations:
        if isinstance(location, list):
            loose_rows.extend(row for row in location if isinstance(row, dict))
        elif isinstance(location, dict):
            # Either statement-type -> rows, or period -> row mapping.
            nested = [v for v in location.values() if isinstance(v, list)]
            if nested:
                for rows in nested:
                    loose_rows.extend(row for row in rows if isinstance(row, dict))
            else:
                loose_rows.append(location)
    for row in loose_rows:
        key = bounded_text(first_present(row, "period_end", "period", "end_date", "date", "fiscal_period_end"), limit=20) or ""
        target = merged.setdefault(key, {})
        for field, value in row.items():
            target.setdefault(field, value)
    rows = list(merged.values()) if merged else loose_rows
    rows.sort(key=lambda row: str(first_present(row, "period_end", "period", "end_date", "date") or ""), reverse=True)
    return rows[:4]


def _row_metric(row: dict, *keys: str) -> float | None:
    """Return the first numeric metric among ``keys`` in a period row."""
    for key in keys:
        value = rounded_number(row.get(key))
        if value is not None:
            return value
    return None


def _fundamentals_block(analysis: dict) -> dict:
    """Build the compact latest/prior fundamentals snapshot."""
    rows = _period_rows(analysis)
    periods: list[dict] = []
    for row in rows[:2]:
        revenue = _row_metric(row, "revenue", "total_revenue", "net_revenue", "sales", "total_sales", "operating_revenue")
        operating_income = _row_metric(row, "operating_income", "operating_profit", "operating_result", "ebit")
        ocf = _row_metric(row, "operating_cash_flow", "cash_flow_from_operations", "ocf", "net_cash_from_operating_activities", "cash_from_operations")
        capex = _row_metric(row, "capex", "capital_expenditures", "capital_expenditure")
        if capex is None:
            capex = _row_metric(row, "purchases_of_property_and_equipment", "purchase_of_property_plant_and_equipment")
        fcf = _row_metric(row, "free_cash_flow", "fcf")
        if fcf is None and ocf is not None and capex is not None:
            fcf = round_or_none(ocf - capex if capex >= 0 else ocf + capex, 6)
        cash = _row_metric(row, "cash", "cash_and_equivalents", "cash_and_cash_equivalents", "cash_and_short_term_investments")
        debt = _row_metric(row, "debt_and_leases", "total_debt_and_leases", "total_debt", "debt", "borrowings")
        net_debt = _row_metric(row, "net_debt")
        if net_debt is None and debt is not None and cash is not None:
            net_debt = round_or_none(debt - cash, 6)
        ebitda = _row_metric(row, "ebitda", "operating_ebitda")
        net_debt_ebitda = _row_metric(row, "net_debt_ebitda", "net_debt_to_ebitda")
        if net_debt_ebitda is None and net_debt is not None and ebitda not in (None, 0):
            net_debt_ebitda = round_or_none(net_debt / ebitda, 6)
        margin = _row_metric(row, "operating_margin", "operating_income_margin")
        if margin is None and operating_income is not None and revenue not in (None, 0):
            margin = round_or_none(operating_income / revenue, 6)
        periods.append(
            {
                "period_end": bounded_text(first_present(row, "period_end", "period", "end_date", "date", "fiscal_period_end"), limit=20),
                "period_label": bounded_text(first_present(row, "period_label", "fiscal_period", "label"), limit=40),
                "currency": bounded_text(first_present(row, "currency", "reporting_currency"), limit=10),
                "revenue": revenue,
                "revenue_growth": _row_metric(row, "revenue_growth", "revenue_growth_pct"),
                "operating_income": operating_income,
                "operating_margin": margin,
                "net_income": _row_metric(row, "net_income", "net_earnings", "net_profit", "profit_after_tax"),
                "operating_cash_flow": ocf,
                "capex": capex,
                "depreciation_amortization": _row_metric(row, "depreciation_amortization", "depreciation_and_amortization", "depreciation"),
                "free_cash_flow": fcf,
                "cash": cash,
                "debt": debt,
                "leases": _row_metric(row, "lease_liabilities", "operating_lease_liabilities", "finance_lease_liabilities"),
                "net_debt": net_debt,
                "ebitda": ebitda,
                "net_debt_ebitda": net_debt_ebitda,
                "diluted_shares": _row_metric(row, "diluted_shares", "weighted_average_diluted_shares", "shares_diluted"),
            }
        )
    # Fill revenue growth only from adjacent stored periods (definitional).
    if len(periods) == 2 and periods[0]["revenue_growth"] is None:
        periods[0]["revenue_growth"] = relative_change(periods[0]["revenue"], periods[1]["revenue"])
    segment = first_present(analysis, "segments", "segment_summary", "geography", "geographic_breakdown")
    segment_items = []
    if isinstance(segment, list):
        for item in segment[:_MAX_LIST]:
            if isinstance(item, dict):
                segment_items.append(
                    {
                        "name": bounded_text(first_present(item, "name", "segment", "geography", "region"), limit=80),
                        "revenue": _row_metric(item, "revenue", "sales"),
                        "share": _row_metric(item, "share", "revenue_share", "pct_of_revenue"),
                    }
                )
    elif isinstance(segment, dict):
        segment_items = [{"name": bounded_text(key, limit=80), "revenue": None, "share": rounded_number(val)} for key, val in list(segment.items())[:_MAX_LIST]]
    return {
        "available": bool(periods),
        "periods": periods,
        "latest": periods[0] if periods else None,
        "prior": periods[1] if len(periods) > 1 else None,
        "segment_geography": segment_items,
        "fingerprint": _fingerprint(periods),
    }


def _valuation_block(analysis: dict) -> dict:
    """Build the compact valuation block honouring the publication gate."""
    valuation = as_dict(analysis.get("valuation"))
    diagnostic = as_dict(analysis.get("diagnostic_valuation"))
    try:
        from ..portfolio.expected_returns import valuation_publication  # pylint: disable=import-outside-toplevel

        publication = valuation_publication(analysis)
    except Exception:  # pragma: no cover - publication helper must exist in-tree
        publication = {"status": "unavailable", "publishable": False, "withheld": False, "reason": "publication_unavailable"}
    withheld = bool(publication.get("withheld"))
    raw_base = rounded_number(valuation.get("base_value_per_share"))
    if raw_base is None:
        raw_base = rounded_number(analysis.get("base_value_per_share_published"))
    diagnostic_base = rounded_number(diagnostic.get("base_value_per_share")) or (raw_base if withheld else None)
    base_value = None if withheld else raw_base
    market = as_dict(analysis.get("market"))
    price = rounded_number(first_present(valuation, "price", default=first_present(market, "price")))
    upside = None
    if base_value is not None and price not in (None, 0):
        upside = round_or_none(base_value / price - 1.0, 6)
    cost_capital = as_dict(valuation.get("cost_of_capital"))
    methods = as_list(valuation.get("methods"))
    first_method = as_dict(methods[0]) if methods else {}
    forecast_rows = as_list(as_dict(valuation.get("forecast")).get("rows"))
    forecast_summary = {
        "row_count": len(forecast_rows),
        "rows": [
            {
                "year": first_present(row, "year", "period", "fiscal_year"),
                "revenue": _row_metric(row, "revenue", "total_revenue"),
                "fcff": _row_metric(row, "fcff"),
                "operating_income": _row_metric(row, "operating_income"),
            }
            if isinstance(row, dict)
            else {}
            for row in forecast_rows[:5]
        ],
    }
    ranges = first_present(valuation, "scenarios", "ranges", "valuation_ranges", "sensitivity")
    return {
        "status": bounded_text(valuation.get("valuation_status", ""), limit=80),
        "method": bounded_text(first_present(valuation, "method", "methodology", default=first_present(first_method, "method", "template_id")), limit=120),
        "template": bounded_text(first_present(valuation, "template", "template_id", default=first_present(first_method, "template_id")), limit=120),
        "base_value_per_share": base_value,
        "diagnostic_value_per_share": diagnostic_base if withheld else None,
        "diagnostic_only": withheld,
        "market_price": price,
        "valuation_currency": bounded_text(first_present(valuation, "valuation_currency", "currency"), limit=10),
        "upside_downside": upside,
        "scenarios": compact_value(ranges, limit=6) if ranges is not None else None,
        "cost_of_capital": rounded_number(first_present(cost_capital, "wacc", default=first_present(valuation, "wacc", "cost_of_capital_value"))),
        "wacc": rounded_number(first_present(cost_capital, "wacc", default=first_present(valuation, "wacc", "discount_rate"))),
        "terminal_growth": rounded_number(first_present(cost_capital, "terminal_growth", default=first_present(valuation, "terminal_growth"))),
        "assumptions": compact_value(as_dict(valuation.get("assumptions")), limit=10),
        "base_forecast": forecast_summary,
        "missing_information": compact_value(as_list(valuation.get("missing_information")), limit=10),
        "data_gaps": compact_value(as_list(valuation.get("data_gaps")), limit=10),
        "unresolved_claims": compact_value(valuation.get("unresolved_claims"), limit=10),
        "refusal_reasons": compact_value(first_present(valuation, "refusal_reasons", "refusal_reason", default=first_present(analysis, "refusal_reasons", "refusal_reason")), limit=10),
        "publication": {
            "status": bounded_text(publication.get("status"), limit=80),
            "publishable": bool(publication.get("publishable")),
            "withheld": withheld,
            "diagnostic_only": bool(publication.get("diagnostic_only", withheld)),
            "reason": bounded_text(publication.get("reason"), limit=200),
            # WP0: typed blockers + resolution route; calculation is
            # independent of publication (diagnostic != published).
            "calculation_status": bounded_text(publication.get("calculation_status"), limit=40),
            "typed_reasons": compact_value(as_list(publication.get("typed_reasons")), limit=10),
            "publication_blockers": [
                {
                    "code": bounded_text(row.get("code"), limit=120),
                    "category": bounded_text(row.get("category"), limit=80),
                    "minimum_additional_evidence": compact_value(as_list(row.get("minimum_additional_evidence")), limit=4),
                }
                for row in as_list(publication.get("publication_blockers"))[:10]
                if isinstance(row, dict)
            ],
            "bounded_range": compact_value(publication.get("bounded_range"), limit=6),
            "bounded_range_supported": bool(publication.get("bounded_range_supported")),
        },
        "calculation_status": bounded_text(publication.get("calculation_status"), limit=40),
        "publication_typed_reasons": compact_value(as_list(publication.get("typed_reasons")), limit=10),
        "bounded_range": compact_value(publication.get("bounded_range"), limit=6),
        "publishable": bool(publication.get("publishable")),
        "methodology_fingerprint": bounded_text(valuation.get("methodology_fingerprint") or valuation.get("fingerprint"), limit=80),
        "key_driver_contributions": compact_value(first_present(valuation, "key_driver_contributions", "driver_contributions", "attribution"), limit=10),
    }


def _eligibility_block(analysis: dict, valuation: dict) -> dict:
    """Build compact eligibility flags preserving allocation gates."""
    eligibility = as_dict(analysis.get("eligibility"))
    blockers = []
    for item in as_list(eligibility.get("blocker_explanations"))[:_MAX_LIST]:
        if isinstance(item, dict):
            blockers.append(
                {
                    "code": bounded_text(item.get("code"), limit=80),
                    "summary": bounded_text(item.get("summary"), limit=200),
                    "minimum_additional_evidence": compact_value(as_list(item.get("minimum_additional_evidence")), limit=4),
                }
            )
        else:
            blockers.append({"code": bounded_text(item, limit=80), "summary": None, "minimum_additional_evidence": []})
    return {
        "flags": compact_value(as_list(eligibility.get("flags")), limit=10),
        "publishable": bool(valuation.get("publication", {}).get("publishable")),
        "point_estimate_publishable": bool(valuation.get("publication", {}).get("publishable")),
        "calculation_status": bounded_text(valuation.get("calculation_status") or (valuation.get("publication") or {}).get("calculation_status"), limit=40),
        "publication_typed_reasons": valuation.get("publication_typed_reasons") or (valuation.get("publication") or {}).get("typed_reasons") or [],
        "valuation_available": bool(eligibility.get("valuation_available")) or valuation.get("base_value_per_share") is not None,
        "allocation_eligible": eligibility.get("eligible_for_valuation_driven_allocation"),
        "eligible_for_portfolio_risk_analysis": eligibility.get("eligible_for_portfolio_risk_analysis"),
        "manual_review_required": eligibility.get("manual_review_required"),
        "conditional": bool(eligibility.get("conditional_valuation")),
        "blockers": blockers,
        "minimum_additional_evidence": compact_value(as_list(eligibility.get("minimum_additional_evidence") or valuation.get("missing_information")), limit=10),
    }


def _guidance_block(analysis: dict) -> dict:
    """Build the compact guidance block (rows, revisions, withdrawals)."""
    research = as_dict(analysis.get("research"))
    sources = [
        as_dict(analysis.get("management_guidance")),
        as_dict(analysis.get("guidance")),
        as_dict(research.get("management_guidance_and_accuracy")),
        as_dict(as_dict(analysis.get("financial_package")).get("guidance")),
    ]
    block: dict = {}
    for source in sources:
        if source:
            block = source
            break
    rows_raw = first_present(block, "rows", "commitments", "guidance", "guidance_rows", default=[])
    rows = []
    for item in as_list(rows_raw)[:_MAX_LIST]:
        if not isinstance(item, dict):
            continue
        rows.append(
            {
                "metric": bounded_text(first_present(item, "metric", "name", "item"), limit=80),
                "value": compact_value(first_present(item, "value", "guidance_value"), limit=3),
                "low": _row_metric(item, "guidance_low", "low", "min"),
                "high": _row_metric(item, "guidance_high", "high", "max"),
                "period": bounded_text(first_present(item, "period", "fiscal_period"), limit=40),
                "status": bounded_text(first_present(item, "status", "state"), limit=40),
            }
        )
    revisions = compact_value(as_list(first_present(block, "revisions", "revision_history", default=[])), limit=6)
    withdrawals = compact_value(as_list(first_present(block, "withdrawals", "withdrawn", default=[])), limit=6)
    credibility = compact_value(
        first_present(block, "credibility", "management_quality", "track_record", "historical_accuracy", default=first_present(block, "management_track_record")) or {},
        limit=6,
    )
    return {
        "available": bool(block or rows),
        "rows": rows,
        "revisions": revisions,
        "withdrawals": withdrawals,
        "credibility": credibility,
        "guidance_evidence_ids": _evidence_ids(block.get("guidance_evidence_ids"), block),
        "fiscal_calendar": compact_value(as_dict(first_present(block, "fiscal_calendar")), limit=6),
        "fingerprint": _fingerprint({"rows": rows, "revisions": revisions, "withdrawals": withdrawals}),
    }


def _redflags_block(analysis: dict) -> list[dict]:
    """Build the compact red-flag list from known analysis locations."""
    candidates: list[Any] = [
        analysis.get("red_flags"),
        analysis.get("redflags"),
        analysis.get("red_flag_findings"),
        as_dict(analysis.get("redflags_summary")).get("findings"),
        as_dict(analysis.get("red_flag_summary")).get("findings"),
    ]
    items: list[dict] = []
    for candidate in candidates:
        rows: list[Any] = []
        if isinstance(candidate, list):
            rows = candidate
        elif isinstance(candidate, dict):
            rows = as_list(candidate.get("findings") or candidate.get("items") or candidate.get("flags"))
            if not rows and candidate:
                rows = list(candidate.values())
        for item in rows[:_MAX_LIST]:
            if not isinstance(item, dict):
                continue
            items.append(
                {
                    "id": bounded_text(first_present(item, "finding_id", "id", "rule_id"), limit=80),
                    "category": bounded_text(item.get("category"), limit=80),
                    "rule": bounded_text(first_present(item, "rule_id", "rule"), limit=80),
                    "status": bounded_text(item.get("status"), limit=40),
                    "severity": bounded_text(item.get("severity"), limit=40),
                    "materiality": bounded_text(item.get("materiality"), limit=40),
                    "statement": bounded_text(first_present(item, "statement", "summary", "description"), limit=300),
                    "evidence_ids": _evidence_ids(item.get("evidence_ids"), item.get("evidence_id")),
                    "as_of": bounded_text(item.get("as_of"), limit=30),
                    "origin": bounded_text(item.get("origin"), limit=40),
                }
            )
        if items:
            break
    return items


def _thesis_block(analysis: dict) -> dict:
    """Build the compact stored-thesis block (basis + recent revisions)."""
    thesis = as_dict(analysis.get("thesis") or analysis.get("investment_thesis"))
    revisions_raw = as_list(thesis.get("revisions"))
    revisions = []
    for item in revisions_raw[-3:]:
        if isinstance(item, dict):
            revisions.append(
                {
                    "as_of": bounded_text(item.get("as_of"), limit=30),
                    "origin": bounded_text(item.get("origin"), limit=20),
                    "rationale": bounded_text(item.get("rationale"), limit=300),
                    "falsifiable_assumptions": compact_value(as_list(item.get("falsifiable_assumptions")), limit=5),
                    "invalidation_conditions": compact_value(as_list(item.get("invalidation_conditions")), limit=5),
                }
            )
    return {
        "available": bool(thesis),
        "evidence_basis": compact_value(thesis.get("evidence_basis") or {}, limit=8),
        "recent_revisions": revisions,
        "fingerprint": _fingerprint({"basis": thesis.get("evidence_basis"), "revisions": revisions}),
    }


def _news_block(analysis: dict) -> list[dict]:
    """Build compact news/material-development items."""
    event_intel = as_dict(analysis.get("event_intelligence"))
    candidates: list[Any] = [
        analysis.get("news"),
        analysis.get("material_developments"),
        analysis.get("developments"),
        analysis.get("news_items"),
        event_intel.get("developments"),
        event_intel.get("items"),
        event_intel.get("events"),
        analysis.get("events"),
    ]
    items: list[dict] = []
    for candidate in candidates:
        if not isinstance(candidate, list):
            continue
        for item in candidate[:_MAX_LIST]:
            if not isinstance(item, dict):
                continue
            source = item.get("source")
            items.append(
                {
                    "title": bounded_text(first_present(item, "title", "headline", "name"), limit=200),
                    "date": bounded_text(first_present(item, "date", "published_at", "as_of", "available_at"), limit=30),
                    "source": bounded_text(source, limit=120) if isinstance(source, str) else bounded_text(as_dict(source).get("name"), limit=120),
                    "url": bounded_text(first_present(item, "url", "link"), limit=300),
                    "evidence_id": bounded_text(first_present(item, "evidence_id", "id", "event_id"), limit=80),
                    "verification": bounded_text(first_present(item, "verification", "verified"), limit=60),
                    "lifecycle": bounded_text(first_present(item, "lifecycle", "lifecycle_status", "status", "state"), limit=60),
                    "category": bounded_text(item.get("category"), limit=80),
                    "summary": bounded_text(first_present(item, "summary", "description"), limit=300),
                }
            )
        if items:
            break
    return items


def _dependencies_block(analysis: dict) -> list[dict]:
    """Build compact economic dependency edges."""
    candidates: list[Any] = [
        analysis.get("dependencies"),
        analysis.get("dependency_edges"),
        analysis.get("economic_dependencies"),
        as_dict(analysis.get("dependency_graph")).get("edges"),
        as_dict(analysis.get("economic_profile")).get("dependencies"),
    ]
    items: list[dict] = []
    for candidate in candidates:
        rows = candidate if isinstance(candidate, list) else as_list(as_dict(candidate).get("edges"))
        for item in rows[:_MAX_LIST]:
            if not isinstance(item, dict):
                continue
            raw_direction = item.get("direction")
            compact_entry = {
                **{key: value for key, value in item.items() if key != "direction"},
                "factor_id": bounded_text(first_present(item, "factor_id", "factor", "cause_id", "id"), limit=80),
                "factor_label": bounded_text(first_present(item, "factor_label", "label", "name", "mechanism"), limit=120),
                "direction": raw_direction if raw_direction is not None else bounded_text(raw_direction, limit=40),
                "basis": bounded_text(first_present(item, "basis", "evidence_basis", "basis_grade", "estimation_method"), limit=40),
                "basis_label": bounded_text(item.get("basis_label"), limit=80),
                "magnitude": compact_value(first_present(item, "magnitude", "sensitivity"), limit=3),
                "unit": bounded_text(first_present(item, "unit", "factor_unit"), limit=40),
                "timing": bounded_text(item.get("timing"), limit=80),
                "evidence_ids": _evidence_ids(item.get("evidence_ids"), item.get("evidence_id"), item.get("supporting_evidence_ids")),
                "affected_share": _row_metric(item, "affected_share", "share_of_profit", "exposure_share"),
            }
            items.append(compact_entry)
        if items:
            break
    return items


def _distributions_block(analysis: dict) -> dict:
    """Build the compact distributions/dividend block from stored evidence."""
    block = as_dict(first_present(analysis, "distributions", "dividends", "dividend", default=as_dict(analysis.get("distribution_evidence"))))
    rows = block or {}
    if isinstance(analysis.get("dividends"), list) and analysis.get("dividends"):
        rows = as_dict(analysis["dividends"][0])
    return {
        "available": bool(rows),
        "dps": _row_metric(rows, "dps", "dividend_per_share", "dividends_per_share"),
        "cadence": bounded_text(first_present(rows, "cadence", "frequency", "payment_frequency"), limit=40),
        "ex_date": bounded_text(first_present(rows, "ex_date", "ex_dividend_date"), limit=30),
        "pay_date": bounded_text(first_present(rows, "pay_date", "payment_date"), limit=30),
        "payer_state": bounded_text(first_present(rows, "payer_state", "status", "state"), limit=60),
        "fingerprint": _fingerprint(rows) if rows else None,
    }


def _debt_maturities_block(analysis: dict) -> list[dict]:
    """Build compact debt maturity rows when stored."""
    candidate = first_present(analysis, "debt_maturities", "maturities", default=as_dict(analysis.get("debt_schedule")).get("maturities"))
    items = []
    for item in as_list(candidate)[:_MAX_LIST]:
        if isinstance(item, dict):
            items.append(
                {
                    "year": bounded_text(first_present(item, "year", "maturity_year", "period"), limit=20),
                    "amount": _row_metric(item, "amount", "principal", "value"),
                    "currency": bounded_text(item.get("currency"), limit=10),
                }
            )
    return items


def extract_company_summary(analysis: dict) -> dict:
    """Extract a compact deterministic summary from one full company analysis.

    The summary is JSON-serializable and modest in size: huge evidence dumps
    are bounded, valuations honour the publication gate (withheld values are
    labelled diagnostic only), and expected returns are copied only when
    already present in the analysis — never recomputed here.
    """
    unwrapped = _unwrap_analysis_document(analysis) if isinstance(analysis, dict) else None
    analysis = unwrapped if isinstance(unwrapped, dict) else (as_dict(analysis))
    identity = as_dict(analysis.get("identity"))
    profile = as_dict(analysis.get("profile"))
    market = as_dict(analysis.get("market"))
    schema_status, schema_reason = _analysis_schema_status(analysis)
    valuation = _valuation_block(analysis)
    fundamentals = _fundamentals_block(analysis)
    guidance = _guidance_block(analysis)
    red_flags = _redflags_block(analysis)
    thesis = _thesis_block(analysis)
    news = _news_block(analysis)
    dependencies = _dependencies_block(analysis)
    eligibility = _eligibility_block(analysis, valuation)
    stored_expected = first_present(analysis, "expected_returns", "expected_return", default=as_dict(analysis.get("valuation")).get("expected_returns"))
    expected_block: dict
    if isinstance(stored_expected, dict) and stored_expected:
        expected_block = {
            "available": bool(stored_expected.get("available", True)),
            "status": bounded_text(stored_expected.get("status"), limit=60),
            "expected_return_annual": _row_metric(stored_expected, "expected_return_annual", "expected_return", "central"),
            "diagnostic_only": bool(stored_expected.get("diagnostic_only") or valuation.get("diagnostic_only")),
            "source": "stored_in_analysis",
        }
    else:
        expected_block = {"available": False, "status": "unavailable", "reason": "not_present_in_analysis", "source": None}
    event_intel = as_dict(analysis.get("event_intelligence"))
    _identity_status = bounded_text(
        first_present(analysis, "identity_status", default=first_present(identity, "identity_status")), limit=40
    )
    _identity_conflict = first_present(analysis, "identity_conflict", default=first_present(identity, "identity_conflict"))
    identity_block = {
        "ticker": bounded_text(_analysis_ticker_of(analysis), limit=20),
        "name": bounded_text(first_present(identity, "name", default=first_present(profile, "name", "company_name")), limit=160),
        "cik": bounded_text(first_present(identity, "cik", default=first_present(profile, "cik")), limit=30),
        "sector": bounded_text(first_present(identity, "sector", default=first_present(profile, "sector")), limit=80),
        "country": bounded_text(first_present(identity, "country", default=first_present(profile, "country")), limit=80),
        "issuer_id": bounded_text(first_present(analysis, "issuer_id", default=identity.get("issuer_id")), limit=80),
        # WP0: structured identity signals only (no prose inference).
        "identity_status": _identity_status or None,
        "identity_quarantined": bool(_identity_status == "conflict" or (isinstance(_identity_conflict, dict) and _identity_conflict)),
    }
    core = {
        "identity": identity_block,
        "as_of": _analysis_as_of_text(analysis),
        "mode": bounded_text(first_present(analysis, "mode", "research_mode", "analysis_mode"), limit=60),
        "schema_status": schema_status,
        "schema_reason": bounded_text(schema_reason, limit=300),
        "market": {
            "price": _row_metric(market, "price") or _row_metric(profile, "price"),
            "currency": bounded_text(first_present(market, "price_currency", "currency", default=first_present(profile, "currency")), limit=10),
            "price_date": bounded_text(first_present(market, "price_date", "date"), limit=30),
            "provider": bounded_text(first_present(market, "provider", "source"), limit=80),
            "beta": _row_metric(market, "beta"),
            "market_cap": _row_metric(market, "market_cap", "market_capitalization"),
        },
        "valuation": valuation,
        "eligibility": eligibility,
        "expected_returns": expected_block,
        "fundamentals": fundamentals,
        "guidance": guidance,
        "red_flags": red_flags,
        "management_governance": compact_value(first_present(analysis, "management_governance", default=first_present(analysis, "governance", default=analysis.get("management"))), limit=8),
        "thesis": thesis,
        "news": news,
        "dependencies": dependencies,
        "event_intelligence": compact_value(event_intel, limit=6),
        "distributions": _distributions_block(analysis),
        "debt_maturities": _debt_maturities_block(analysis),
        "limitations": compact_value(as_list(first_present(analysis, "limitations", "unknowns", default=[])), limit=8),
        "data_gaps": compact_value(as_list(first_present(analysis, "data_gaps", default=[])), limit=8),
    }
    fingerprints = {
        "valuation": _fingerprint(valuation),
        "fundamentals": fundamentals.get("fingerprint"),
        "guidance": guidance.get("fingerprint"),
        "red_flags": _fingerprint(red_flags),
        "events": _fingerprint(news),
        "thesis": thesis.get("fingerprint"),
        "research": _fingerprint(
            {
                "identity": identity_block,
                "as_of": core["as_of"],
                "valuation": valuation,
                "fundamentals": fundamentals.get("fingerprint"),
                "guidance": guidance.get("fingerprint"),
                "red_flags": red_flags,
            }
        ),
    }
    core["fingerprints"] = fingerprints
    core["sources"] = {
        "evidence_ids": _evidence_ids(analysis.get("evidence_ids"), analysis.get("sources"), red_flags, news, dependencies),
        "schema_status": schema_status,
    }
    return core


# ---------------------------------------------------------------------------
# Research inventory
# ---------------------------------------------------------------------------


def _normalise_issuers(issuers: Any) -> list[dict]:
    """Normalise issuer inputs (list, or mapping of issuer_id -> issuer)."""
    if isinstance(issuers, dict):
        rows = []
        for key, value in issuers.items():
            if isinstance(value, dict):
                row = dict(value)
                row.setdefault("issuer_id", key)
                rows.append(row)
        return rows
    return [dict(row) for row in as_list(issuers) if isinstance(row, dict)]


def _watchlist_issuers(watchlist: list | None) -> list[dict]:
    """Normalise user-managed watchlist entries into issuer rows."""
    rows: list[dict] = []
    for entry in as_list(watchlist):
        if isinstance(entry, str):
            rows.append({"ticker": entry, "issuer_id": entry, "source_kind": "watchlist"})
        elif isinstance(entry, dict):
            row = dict(entry)
            row.setdefault("source_kind", "watchlist")
            if not row.get("issuer_id") and row.get("ticker"):
                row["issuer_id"] = row.get("ticker")
            rows.append(row)
    return rows


def build_research_inventory(
    issuers: list[dict],
    *,
    analyses_dir=".cache/reports/research",
    cache_root=".cache/invest/analyze",
    as_of=None,
    extraction_cache: dict | None = None,
    previous_state: dict | None = None,
    watchlist: list | None = None,
    include_watchlist: bool = True,
) -> dict:
    """Build a targeted research inventory for resolved issuers and watchlist.

    Lookup is by explicit ticker-derived paths only — the cache roots are
    never scanned.  Point-in-time-invalid analyses (after ``as_of``) and
    schema-incompatible documents are refused with explicit reasons.
    Extraction is reused by file fingerprint from ``extraction_cache`` /
    ``previous_state`` so unchanged analyses are not re-parsed.
    """
    as_of_dt = parse_datetime(as_of) if as_of is not None else None
    issuer_rows = _normalise_issuers(issuers)
    if include_watchlist and watchlist:
        known = {_normalise_key(row.get("issuer_id")) or _normalise_key(row.get("ticker")) for row in issuer_rows if _normalise_key(row.get("issuer_id")) or _normalise_key(row.get("ticker"))}
        for entry in _watchlist_issuers(watchlist):
            key = _normalise_key(entry.get("issuer_id")) or _normalise_key(entry.get("ticker"))
            if key and key not in known:
                issuer_rows.append(entry)
                known.add(key)
    elif watchlist and not include_watchlist:
        pass
    cache_entries = _previous_cache_entries(previous_state, extraction_cache)
    # Mutable copy so callers can thread the updated cache to the next run.
    updated_cache: dict[str, dict] = dict(extraction_cache) if isinstance(extraction_cache, dict) else {}
    companies: dict[str, dict] = {}
    company_list: list[dict] = []
    sources: list[dict] = []
    missing: list[dict] = []
    stats = {"files_loaded": 0, "cache_hits": 0, "reused": 0, "bytes_skipped": 0}
    for issuer in issuer_rows:
        issuer_id = bounded_text(issuer.get("issuer_id"), limit=80)
        ticker_candidates = _ticker_candidates(issuer)
        primary_ticker = ticker_candidates[0] if ticker_candidates else issuer_id
        resolved_id = issuer_id or primary_ticker or bounded_text(issuer.get("name"), limit=80) or "unknown"
        entry: dict | None = None
        refusal: dict | None = None
        for path in _candidate_paths(issuer, str(analyses_dir), str(cache_root)):
            if not path.is_file():
                continue
            try:
                fingerprint_info = _file_fingerprint(path)
            except OSError:
                continue
            hit = _cache_hit(fingerprint_info, cache_entries)
            if hit is not None and isinstance(hit.get("summary"), dict):
                summary = hit["summary"]
                # Re-verify point-in-time against *this* run's cutoff.
                summary_as_of = parse_datetime(summary.get("as_of"))
                if as_of_dt is not None and summary_as_of is not None and not _analysis_is_current({"as_of": summary.get("as_of")}, as_of_dt):
                    refusal = {
                        "issuer_id": resolved_id,
                        "ticker": primary_ticker,
                        "status": "unavailable",
                        "reason": "point_in_time_refused: cached analysis is later than the requested as_of cutoff",
                        "path": str(path),
                    }
                    continue
                stats["cache_hits"] += 1
                stats["reused"] += 1
                stats["bytes_skipped"] += int(fingerprint_info.get("size") or 0)
                source = {
                    "path": str(path),
                    "sha256": as_dict(hit.get("source")).get("sha256"),
                    "as_of": summary.get("as_of"),
                    "schema_status": summary.get("schema_status"),
                    "size": fingerprint_info.get("size"),
                    "mtime_ns": fingerprint_info.get("mtime_ns"),
                    "fingerprint": fingerprint_info.get("fingerprint"),
                    "cache": "hit",
                }
                entry = {"issuer_id": resolved_id, "ticker": primary_ticker, "issuer": issuer, "summary": summary, "source": source, "status": "available"}
                break
            try:
                document, digest = _load_document(path)
            except (OSError, ValueError, UnicodeDecodeError) as exc:
                refusal = {
                    "issuer_id": resolved_id,
                    "ticker": primary_ticker,
                    "status": "unavailable",
                    "reason": f"unavailable: could not load analysis file {path}: {type(exc).__name__}",
                    "path": str(path),
                }
                continue
            stats["files_loaded"] += 1
            analysis = _select_analysis(document, issuer)
            if analysis is None:
                refusal = {
                    "issuer_id": resolved_id,
                    "ticker": primary_ticker,
                    "status": "unavailable",
                    "reason": "unavailable: no analysis in document verifiably matches this issuer identity",
                    "path": str(path),
                }
                continue
            schema_status, schema_reason = _analysis_schema_status(analysis)
            source = {
                "path": str(path),
                "sha256": digest,
                "as_of": _analysis_as_of_text(analysis),
                "schema_status": schema_status,
                "size": fingerprint_info.get("size"),
                "mtime_ns": fingerprint_info.get("mtime_ns"),
                "fingerprint": fingerprint_info.get("fingerprint"),
                "cache": "miss",
            }
            if schema_status != "compatible":
                refusal = {
                    "issuer_id": resolved_id,
                    "ticker": primary_ticker,
                    "status": "unavailable",
                    "reason": schema_reason or "incompatible_schema: cached analysis is not a compatible current analysis",
                    "path": str(path),
                    "schema_status": schema_status,
                }
                continue
            if as_of_dt is not None and not _analysis_is_current(analysis, as_of_dt):
                refusal = {
                    "issuer_id": resolved_id,
                    "ticker": primary_ticker,
                    "status": "unavailable",
                    "reason": "point_in_time_refused: analysis as_of is later than the requested as_of cutoff",
                    "path": str(path),
                    "schema_status": schema_status,
                    "as_of": source["as_of"],
                }
                continue
            summary = extract_company_summary(analysis)
            # Preserve the issuer_id from the resolved portfolio identity.
            if not as_dict(summary.get("identity")).get("issuer_id"):
                summary["identity"]["issuer_id"] = resolved_id
            updated_cache[str(fingerprint_info.get("fingerprint"))] = {"summary": summary, "source": source}
            cache_entries[str(fingerprint_info.get("fingerprint"))] = {"summary": summary, "source": source}
            entry = {"issuer_id": resolved_id, "ticker": primary_ticker, "issuer": issuer, "summary": summary, "source": source, "status": "available"}
            break
        if entry is not None:
            companies[resolved_id] = entry["summary"]
            # Also index by ticker for callers that key by symbol.
            if primary_ticker and primary_ticker not in companies:
                companies[primary_ticker] = entry["summary"]
            company_list.append(
                {
                    "issuer_id": resolved_id,
                    "ticker": primary_ticker,
                    "name": (as_dict(entry["summary"].get("identity"))).get("name") or issuer.get("name"),
                    "status": "available",
                    "as_of": entry["source"].get("as_of"),
                    "source": entry["source"],
                    "summary": entry["summary"],
                    # WP0: position-level identity quarantine is surfaced on
                    # the inventory row; company research remains available
                    # at company level but is not position coverage.
                    "identity_status": bounded_text(issuer.get("identity_status"), limit=40) or None,
                    "identity_quarantined": bool(
                        issuer.get("identity_status") == "conflict"
                        or (isinstance(issuer.get("identity_conflict"), dict) and issuer.get("identity_conflict"))
                        or (as_dict(entry["summary"].get("identity"))).get("identity_quarantined")
                    ),
                }
            )
            sources.append(entry["source"])
        else:
            reason_entry = refusal or {
                "issuer_id": resolved_id,
                "ticker": primary_ticker,
                "status": "unavailable",
                "reason": "unavailable: no targeted analysis file found for this issuer",
            }
            reason_entry.setdefault("source_kind", issuer.get("source_kind") or "holding")
            if issuer.get("notes"):
                reason_entry["notes"] = bounded_text(issuer.get("notes"), limit=200)
            missing.append(reason_entry)
            company_list.append(
                {
                    "issuer_id": resolved_id,
                    "ticker": primary_ticker,
                    "name": issuer.get("name"),
                    "status": "unavailable",
                    "reason": reason_entry.get("reason"),
                    "source": {"path": None, "sha256": None, "as_of": None, "schema_status": None},
                    "summary": None,
                }
            )
    return {
        "schema": _ANALYSIS_SCHEMA,
        "as_of": as_of_dt.date().isoformat() if as_of_dt else None,
        "companies": companies,
        "issuers": company_list,
        "summaries": [row["summary"] for row in company_list if row.get("summary")],
        "sources": sources,
        "missing": missing,
        "unavailable": missing,
        "watchlist": _watchlist_issuers(watchlist) if include_watchlist else [],
        "cache_stats": stats,
        "extraction_cache": updated_cache,
    }


def _companies_from_state(state: Any) -> dict[str, dict]:
    """Return previous/current company states keyed by issuer_id and ticker."""
    result: dict[str, dict] = {}
    if not isinstance(state, dict):
        return result
    if not state.get("companies") and isinstance(state.get("state_payload"), dict):
        return _companies_from_state(state["state_payload"])
    companies = state.get("companies")
    rows: list[Any] = []
    if isinstance(companies, dict):
        for key, value in companies.items():
            if isinstance(value, dict):
                row = dict(value)
                # A bare summary stored directly under companies is honoured.
                if "summary" not in row and "identity" in row:
                    row = {"summary": value, "issuer_id": key}
                row.setdefault("issuer_id", key)
                rows.append(row)
    elif isinstance(companies, list):
        rows = [row for row in companies if isinstance(row, dict)]
    elif isinstance(state.get("issuers"), list):
        rows = [row for row in state["issuers"] if isinstance(row, dict)]
    elif isinstance(state.get("summaries"), list):
        rows = [{"summary": row, "issuer_id": as_dict(row.get("identity")).get("issuer_id")} for row in state["summaries"] if isinstance(row, dict)]
    for row in rows:
        summary = row.get("summary") if isinstance(row.get("summary"), dict) else row.get("cached_summary") if isinstance(row.get("cached_summary"), dict) else None
        issuer_id = bounded_text(row.get("issuer_id") or (summary or {}).get("issuer_id") or as_dict((summary or {}).get("identity")).get("issuer_id"), limit=80)
        ticker = bounded_text(row.get("ticker") or as_dict((summary or {}).get("identity")).get("ticker"), limit=20)
        state_row = dict(row)
        if summary is not None:
            state_row.setdefault("summary", summary)
        for key in (issuer_id, ticker):
            if key and key not in result:
                result[key] = state_row
        if issuer_id:
            result[issuer_id] = state_row
    return result


def _previous_summary(state_row: dict | None) -> dict | None:
    """Return the previous compact summary carried by a state row, if any."""
    if not isinstance(state_row, dict):
        return None
    for key in ("summary", "cached_summary"):
        if isinstance(state_row.get(key), dict):
            return state_row[key]
    if isinstance(state_row.get("identity"), dict) and "valuation" in state_row:
        return state_row
    # Reconstruct a minimal summary-like view from compact state fields.
    if any(key in state_row for key in ("valuation", "fundamentals", "guidance")):
        return {
            "identity": {"issuer_id": state_row.get("issuer_id"), "ticker": state_row.get("ticker")},
            "valuation": state_row.get("valuation") or {},
            "fundamentals": state_row.get("fundamentals") or {},
            "guidance": state_row.get("guidance") or {},
            "red_flags": state_row.get("red_flags") or [],
            "thesis": state_row.get("thesis") or {},
            "news": state_row.get("news") or [],
            "distributions": state_row.get("distributions") or {},
            "fingerprints": state_row.get("fingerprints") or {},
        }
    return None


def _current_summaries(inventory: Any) -> dict[str, dict]:
    """Return current summaries keyed by issuer_id (and ticker aliases)."""
    result: dict[str, dict] = {}
    if not isinstance(inventory, dict):
        return result
    for key, state_row in _companies_from_state(inventory).items():
        summary = _previous_summary(state_row)
        if summary is not None:
            result[key] = summary
    companies = inventory.get("companies")
    if isinstance(companies, dict):
        for key, value in companies.items():
            if isinstance(value, dict) and "identity" in value:
                result.setdefault(key, value)
                issuer_id = as_dict(value.get("identity")).get("issuer_id")
                if issuer_id:
                    result.setdefault(str(issuer_id), value)
    return result


def build_company_state_payload(inventory: dict) -> dict:
    """Build the compact per-issuer company state persisted between briefings.

    Each issuer carries its source fingerprint, valuation assumptions and
    publication state, fundamentals/guidance snapshots, red-flag keys,
    thesis state, seen-event keys and missing evidence.  The compact
    extracted summary is retained as ``summary`` so the next run can reuse
    unchanged extractions by fingerprint without re-parsing large files.
    """
    current = _current_summaries(inventory)
    sources_by_path = {}
    if isinstance(inventory, dict):
        for source in as_list(inventory.get("sources")):
            if isinstance(source, dict) and source.get("path"):
                sources_by_path[str(source.get("path"))] = source
        for row in as_list(inventory.get("issuers")):
            if isinstance(row, dict) and isinstance(row.get("source"), dict) and row["source"].get("path"):
                sources_by_path[str(row["source"].get("path"))] = row["source"]
    companies: dict[str, dict] = {}
    extraction_cache: dict[str, dict] = as_dict(inventory.get("extraction_cache")) if isinstance(inventory, dict) else {}
    seen_ids: set[str] = set()
    for key, summary in current.items():
        identity = as_dict(summary.get("identity"))
        issuer_id = bounded_text(identity.get("issuer_id") or key, limit=80) or key
        if issuer_id in seen_ids:
            continue
        seen_ids.add(issuer_id)
        valuation = as_dict(summary.get("valuation"))
        fundamentals = as_dict(summary.get("fundamentals"))
        guidance = as_dict(summary.get("guidance"))
        red_flag_keys = []
        for flag in as_list(summary.get("red_flags")):
            if isinstance(flag, dict):
                red_flag_keys.append({"key": f"{flag.get('id') or flag.get('rule') or 'red_flag'}:{flag.get('status')}", "status": flag.get("status")})
        event_keys = []
        event_statuses: dict[str, Any] = {}
        for item in as_list(summary.get("news")):
            if isinstance(item, dict):
                event_key = bounded_text(item.get("evidence_id") or item.get("title"), limit=120)
                if event_key:
                    event_keys.append(event_key)
                    event_statuses[event_key] = item.get("lifecycle") or item.get("status")
        source = sources_by_path.get("", {})
        matched_source = source
        if isinstance(inventory, dict):
            for row in as_list(inventory.get("issuers")):
                if isinstance(row, dict) and (row.get("issuer_id") == issuer_id or row.get("ticker") == identity.get("ticker")):
                    matched_source = as_dict(row.get("source"))
                    break
        companies[issuer_id] = {
            "issuer_id": issuer_id,
            "ticker": identity.get("ticker"),
            "name": identity.get("name"),
            "source": matched_source,
            "as_of": summary.get("as_of"),
            "fingerprints": summary.get("fingerprints") or {},
            "valuation": {
                "assumptions": valuation.get("assumptions"),
                "base_value_per_share": valuation.get("base_value_per_share"),
                "range": valuation.get("scenarios"),
                "gap": valuation.get("upside_downside"),
                "publication": valuation.get("publication"),
                "calculation_status": valuation.get("calculation_status") or as_dict(valuation.get("publication")).get("calculation_status"),
                "publication_typed_reasons": valuation.get("publication_typed_reasons") or as_dict(valuation.get("publication")).get("typed_reasons") or [],
                "bounded_range": valuation.get("bounded_range"),
                "method": valuation.get("method"),
                "template": valuation.get("template"),
                "methodology_fingerprint": valuation.get("methodology_fingerprint"),
                "wacc": valuation.get("wacc"),
                "terminal_growth": valuation.get("terminal_growth"),
                "currency": valuation.get("valuation_currency"),
                "market_price": valuation.get("market_price"),
            },
            "fundamentals": fundamentals.get("latest"),
            "guidance": {"rows": guidance.get("rows"), "fingerprint": guidance.get("fingerprint"), "withdrawals": guidance.get("withdrawals")},
            "red_flag_keys": red_flag_keys,
            "red_flags": summary.get("red_flags"),
            "thesis": {"fingerprint": as_dict(summary.get("thesis")).get("fingerprint"), "evidence_basis": as_dict(summary.get("thesis")).get("evidence_basis")},
            "events_seen_keys": event_keys,
            "events": event_statuses,
            "news": summary.get("news"),
            "distributions": summary.get("distributions"),
            "missing_evidence": compact_value(as_list(as_dict(summary.get("eligibility")).get("minimum_additional_evidence")) + as_list(valuation.get("missing_information")), limit=10),
            "research_attempt_keys": [f"{issuer_id}:{as_dict(summary.get('fingerprints')).get('research', '')}"],
            "summary": summary,
            "cached_summary": summary,
        }
        fingerprint = as_dict(matched_source).get("fingerprint")
        if fingerprint and matched_source.get("path"):
            extraction_cache[str(fingerprint)] = {"summary": summary, "source": matched_source}
    return {
        "schema": _STATE_SCHEMA,
        "schema_version": _STATE_SCHEMA,
        "companies": companies,
        "extraction_cache": extraction_cache,
        "as_of": inventory.get("as_of") if isinstance(inventory, dict) else None,
    }


# ---------------------------------------------------------------------------
# Change detection
# ---------------------------------------------------------------------------


def _changes_helpers() -> dict:
    """Import Agent A's change helpers when available (inside-function import)."""
    try:
        from . import changes  # pylint: disable=import-outside-toplevel,import-error

        return {
            "classify_transition": getattr(changes, "classify_transition", None),
            "assess_materiality": getattr(changes, "assess_materiality", None),
            "group_shared_developments": getattr(changes, "group_shared_developments", None),
        }
    except Exception:  # pragma: no cover - changes module owned by another agent
        return {"classify_transition": None, "assess_materiality": None, "group_shared_developments": None}


def _fallback_materiality(*, relative: float | None = None, absolute_pp: float | None = None, exposure: float | None = None) -> dict:
    """Fallback materiality when ``changes.assess_materiality`` is unavailable."""
    reasons: list[str] = []
    level = "informational"
    if relative is not None and abs(relative) >= 0.20:
        level = "high"
        reasons.append(f"relative change {relative:.1%}")
    elif relative is not None and abs(relative) >= 0.05:
        level = "medium"
        reasons.append(f"relative change {relative:.1%}")
    if absolute_pp is not None and abs(absolute_pp) >= 0.05:
        level = "high"
        reasons.append(f"absolute change {absolute_pp:.1%}")
    elif absolute_pp is not None and abs(absolute_pp) >= 0.02:
        level = "medium"
        reasons.append(f"absolute change {absolute_pp:.1%}")
    if exposure is not None and exposure >= 0.10 and level in ("medium", "high"):
        reasons.append(f"portfolio exposure {exposure:.1%}")
    return {"level": level, "reasons": reasons, "rules": ["fallback_materiality"]}


def _materiality_for(helpers: dict, payload: dict, *, relative=None, absolute_pp=None, exposure=None) -> dict:
    """Assess materiality via ``changes`` when available, else the fallback."""
    assess = helpers.get("assess_materiality")
    if callable(assess):
        try:
            severity = str(payload.get("severity") or payload.get("priority") or "medium")
            if relative is not None and abs(relative) >= 0.20:
                severity = "high"
            elif relative is not None and abs(relative) >= 0.05 and severity == "informational":
                severity = "medium"
            development_like = {
                "category": payload.get("category", "company_development"),
                "severity": severity,
                "portfolio_exposure": {"weight": exposure} if exposure is not None else {},
                "payload": {"quantified": relative is not None or absolute_pp is not None, "severity": severity},
            }
            try:
                result = assess(development_like, portfolio_weight=exposure, severity=severity)
            except TypeError:
                result = assess(development_like)
            if isinstance(result, dict):
                level = result.get("level") or result.get("materiality") or payload.get("priority") or "informational"
                return {"level": str(level), "reasons": as_list(result.get("reasons")), "rules": as_list(result.get("rules")), "raw": compact_value(result, limit=6)}
        except Exception:  # pragma: no cover - defensive against sibling API drift
            pass
    return _fallback_materiality(relative=relative, absolute_pp=absolute_pp, exposure=exposure)


def _transition_status(helpers: dict, previous: Any, current: Any, *, default: str = "revised") -> str:
    """Classify a transition via ``changes`` when available, else ``default``."""
    classify = helpers.get("classify_transition")
    if callable(classify):
        try:
            try:
                result = classify(previous, current)
            except TypeError:
                result = classify({"previous": previous, "current": current})
            text = result if isinstance(result, str) else as_dict(result).get("status") or as_dict(result).get("transition")
            if text:
                return str(text)
        except Exception:  # pragma: no cover - defensive against sibling API drift
            pass
    return default


def _exposure_for(issuer_id: str | None, ticker: str | None, portfolio_exposure: dict | None) -> dict:
    """Return portfolio exposure info for an issuer from flexible inputs."""
    if not isinstance(portfolio_exposure, dict) or not portfolio_exposure:
        return {}
    for key in (issuer_id, ticker):
        if key and isinstance(portfolio_exposure.get(key), dict):
            return dict(portfolio_exposure[key])
        if key and rounded_number(portfolio_exposure.get(key)) is not None:
            return {"value": portfolio_exposure.get(key)}
    if issuer_id and rounded_number(portfolio_exposure.get("weight")) is not None and "issuer_id" in portfolio_exposure:
        return dict(portfolio_exposure) if str(portfolio_exposure.get("issuer_id")) == str(issuer_id) else {}
    return {}


def _exposure_weight(exposure: dict) -> float | None:
    """Return an exposure weight fraction when available."""
    for key in ("weight", "weight_fraction", "pct_of_nav"):
        value = rounded_number(exposure.get(key))
        if value is not None:
            return value / 100.0 if key == "pct_of_nav" and value > 1 else value
    return None


_EVENT_KEYWORDS: tuple[tuple[str, str, str], ...] = (
    ("management", "departure|resign|ceo|chief executive|appoint|cfo", "management_change"),
    ("insider", "insider|director.*(buy|sell|purchase|sale)|shareholding change", "insider_transaction"),
    ("merger", "merger|acquisition|takeover|disposal|divest", "m_and_a"),
    ("litigation", "litigation|lawsuit|court|regulatory action|penalty|fine", "litigation"),
    ("accounting", "accounting|restatement|audit|internal control|material weakness", "accounting_control"),
    ("buyback", "buyback|share repurchase", "buyback"),
    ("dividend", "dividend", "dividend"),
    ("competitive", "competitor|market share|product launch|customer loss|contract loss|supplier", "competitive_product"),
    ("debt", "refinanc|debt offering|credit facility|loan amendment", "debt_refinancing"),
)


def _classify_event_text(text: str) -> tuple[str, str]:
    """Classify an event/news title into (category, subcategory)."""
    lowered = text.casefold()
    for category, pattern, subcategory in _EVENT_KEYWORDS:
        if re.search(pattern, lowered):
            return category, subcategory
    return "company_event", "material_development"


def _development(
    *,
    category: str,
    subcategory: str,
    title: str,
    what_happened: str,
    issuer_id: str | None,
    ticker: str | None,
    issuer_name: str | None,
    available_at: str | None,
    source: dict,
    previous_expectation: str,
    what_changed: str,
    financial_significance: str,
    thesis_implication: str,
    uncertainty: str,
    monitor_next: list,
    priority: str,
    status: str,
    exposure: dict,
    materiality: dict,
    payload: dict,
    evidence_basis: str = "verified_numeric",
    dedup_group: str | None = None,
) -> dict:
    """Build one fully-populated development via the shared contract."""
    level = str(materiality.get("level") or priority)
    if level not in ("critical", "high", "medium", "informational"):
        level = priority
    return make_development(
        category=category,
        subcategory=subcategory,
        title=title,
        what_happened=what_happened,
        status=status
        if status in ("newly_observed", "newly_published", "newly_verified", "revised", "improved", "deteriorated", "resolved", "superseded", "persistent", "unchanged", "unavailable", "recovered")
        else "newly_observed",
        priority=level,
        issuer_id=issuer_id,
        ticker=ticker,
        issuer_name=issuer_name,
        available_at=available_at,
        source=source,
        previous_expectation=previous_expectation,
        what_changed=what_changed,
        financial_significance=financial_significance,
        thesis_implication=thesis_implication,
        confidence="medium" if evidence_basis == "verified_numeric" else "low",
        uncertainty=uncertainty,
        monitor_next=monitor_next,
        dedup_group=dedup_group or f"{category}:{issuer_id or ticker or ''}:{short_hash(title)[:10]}",
        evidence_basis=evidence_basis,
        portfolio_exposure=exposure,
        materiality=materiality,
        payload=payload,
        source_ids=_evidence_ids(source, payload),
    )


def detect_company_developments(
    previous_state: dict | None,
    inventory: dict,
    *,
    events: list[dict] | None = None,
    conditions: dict | None = None,
    portfolio_exposure: dict | None = None,
    baseline: bool | None = None,
    as_of=None,
) -> list[dict]:
    """Detect material company developments versus the previous briefing state.

    Every finding is built with :func:`contracts.make_development` and
    carries what happened, when it became available, its source, the
    previous expectation, what changed, financial significance, thesis
    implications, confidence/uncertainty and what to monitor next.  Genuine
    surprise is distinguished from previously announced developments when
    evidence permits; “priced in” is never asserted without
    market-expectation evidence.  On a first (baseline) briefing no existing
    condition is claimed as new.
    """
    helpers = _changes_helpers()
    previous = _companies_from_state(previous_state) if isinstance(previous_state, dict) else {}
    is_baseline = bool(baseline) or not previous
    if is_baseline:
        return []
    current = _current_summaries(inventory)
    developments: list[dict] = []
    seen_current: set[str] = set()
    for key, summary in current.items():
        identity = as_dict(summary.get("identity"))
        issuer_id = bounded_text(identity.get("issuer_id") or key, limit=80)
        if issuer_id in seen_current:
            continue
        seen_current.add(issuer_id)
        prev_row = previous.get(issuer_id) or previous.get(identity.get("ticker") or "") or previous.get(key)
        prev_summary = _previous_summary(prev_row)
        if prev_summary is None:
            continue
        ticker = bounded_text(identity.get("ticker"), limit=20)
        issuer_name = bounded_text(identity.get("name"), limit=160)
        exposure = _exposure_for(issuer_id, ticker, portfolio_exposure)
        weight = _exposure_weight(exposure)
        source = {"source_kind": "company_research", "as_of": summary.get("as_of"), "fingerprints": summary.get("fingerprints")}
        available_at = bounded_text(summary.get("as_of"), limit=30) or as_of_text(as_of)

        # --- new financial results / material fundamentals -------------------
        prev_latest = as_dict(as_dict(prev_summary.get("fundamentals")).get("latest"))
        curr_latest = as_dict(as_dict(summary.get("fundamentals")).get("latest"))
        prev_fp = as_dict(prev_summary.get("fundamentals")).get("fingerprint")
        curr_fp = as_dict(summary.get("fundamentals")).get("fingerprint")
        # Fingerprint fallbacks for hand-built previous summaries/states.
        if prev_fp is None:
            prev_fp = _fingerprint(prev_latest)
        if curr_fp is None:
            curr_fp = _fingerprint(curr_latest)
        new_period = bool(curr_latest.get("period_end")) and curr_latest.get("period_end") != prev_latest.get("period_end")
        metric_changes: list[str] = []
        worst_relative: float | None = None
        for field in ("revenue", "operating_income", "net_income", "operating_cash_flow", "free_cash_flow", "debt", "diluted_shares"):
            change = relative_change(curr_latest.get(field), prev_latest.get(field))
            if change is not None and abs(change) >= 0.05:
                metric_changes.append(f"{field} {change:+.1%}")
                if worst_relative is None or abs(change) > abs(worst_relative):
                    worst_relative = change
        margin_change = None
        if curr_latest.get("operating_margin") is not None and prev_latest.get("operating_margin") is not None:
            margin_change = round_or_none(curr_latest["operating_margin"] - prev_latest["operating_margin"], 6)
            if margin_change is not None and abs(margin_change) >= 0.02:
                metric_changes.append(f"operating margin {margin_change:+.1%}pts")
        if new_period and (curr_fp != prev_fp or metric_changes):
            materiality = _materiality_for(helpers, {"priority": "high", "exposure": weight}, relative=worst_relative, absolute_pp=margin_change, exposure=weight)
            status = _transition_status(helpers, prev_latest.get("period_end"), curr_latest.get("period_end"), default="newly_published")
            prev_guidance = as_dict(prev_summary.get("guidance"))
            prev_expectation = (
                f"Previous guidance rows: {compact_value(as_list(prev_guidance.get('rows')), limit=3)}" if prev_guidance.get("rows") else "unavailable: no previous guidance expectation recorded"
            )
            developments.append(
                _development(
                    category="financial_results",
                    subcategory="quarterly_earnings" if curr_latest.get("period_label") else "new_financial_results",
                    title=f"{ticker or issuer_id} reports new period ending {curr_latest.get('period_end')}",
                    what_happened=f"New financial period {curr_latest.get('period_end')} became available in current research "
                    f"(revenue {curr_latest.get('revenue')}, operating income {curr_latest.get('operating_income')}).",
                    issuer_id=issuer_id,
                    ticker=ticker,
                    issuer_name=issuer_name,
                    available_at=available_at,
                    source=source,
                    previous_expectation=bounded_text(prev_expectation, limit=400) or "unavailable",
                    what_changed="; ".join(metric_changes) if metric_changes else f"new period {prev_latest.get('period_end')} -> {curr_latest.get('period_end')}",
                    financial_significance=f"Latest fundamentals changed on new period evidence ({', '.join(metric_changes) or 'no metric moved >=5%'})",
                    thesis_implication="Reassess thesis against the new period evidence; price movement alone does not change the assessment.",
                    uncertainty="unavailable: market-expectation evidence not supplied; surprise versus expectations cannot be priced-in assessed",
                    monitor_next=["Compare next period results against current guidance", "Check for guidance revision following results"],
                    priority="high" if materiality.get("level") in ("high", "critical") else "medium",
                    status=status,
                    exposure=exposure,
                    materiality=materiality,
                    payload={"previous_period": prev_latest, "current_period": curr_latest, "conditions": compact_value(conditions or {}, limit=4)},
                    evidence_basis="verified_numeric",
                )
            )
        elif metric_changes and curr_fp != prev_fp:
            materiality = _materiality_for(helpers, {"priority": "medium", "exposure": weight}, relative=worst_relative, absolute_pp=margin_change, exposure=weight)
            if materiality.get("level") in ("medium", "high", "critical"):
                developments.append(
                    _development(
                        category="financial_results",
                        subcategory="material_financial_change",
                        title=f"{ticker or issuer_id} material KPI movement in period {curr_latest.get('period_end')}",
                        what_happened=f"Material financial movement(s) in the same period: {', '.join(metric_changes)}.",
                        issuer_id=issuer_id,
                        ticker=ticker,
                        issuer_name=issuer_name,
                        available_at=available_at,
                        source=source,
                        previous_expectation=f"Previous period values: {compact_value({k: prev_latest.get(k) for k in ('revenue', 'operating_income', 'operating_cash_flow', 'debt')}, limit=5)}",
                        what_changed="; ".join(metric_changes),
                        financial_significance="Movement meets the briefing materiality threshold for KPI/margin/cash-flow/debt change",
                        thesis_implication="Monitor whether the movement is temporary or structural before changing thesis conviction",
                        uncertainty="unavailable: cause of movement not evidenced in current research",
                        monitor_next=["Monitor next period for persistence of the change", "Check refinancing/debt schedule if debt moved materially"],
                        priority=str(materiality.get("level")),
                        status="revised",
                        exposure=exposure,
                        materiality=materiality,
                        payload={"previous_period": prev_latest, "current_period": curr_latest},
                        evidence_basis="verified_numeric",
                    )
                )

        # --- guidance revisions / withdrawals -------------------------------
        prev_guidance = as_dict(prev_summary.get("guidance"))
        curr_guidance = as_dict(summary.get("guidance"))
        prev_rows = {(row.get("metric"), row.get("period")): row for row in as_list(prev_guidance.get("rows")) if isinstance(row, dict)}
        curr_rows = {(row.get("metric"), row.get("period")): row for row in as_list(curr_guidance.get("rows")) if isinstance(row, dict)}
        for row_key, row in curr_rows.items():
            if row_key not in prev_rows:
                materiality = _materiality_for(helpers, {"priority": "medium"}, exposure=weight)
                developments.append(
                    _development(
                        category="guidance",
                        subcategory="new_guidance",
                        title=f"{ticker or issuer_id} issues {row.get('metric')} guidance for {row.get('period')}",
                        what_happened=f"New guidance {row.get('metric')} {row.get('low')}-{row.get('high')} {row.get('value') or ''} for {row.get('period')}.",
                        issuer_id=issuer_id,
                        ticker=ticker,
                        issuer_name=issuer_name,
                        available_at=available_at,
                        source=source,
                        previous_expectation="unavailable: no previous guidance for this metric/period recorded",
                        what_changed=f"metric/period {row_key} newly present",
                        financial_significance="New management guidance sets an expectation against which future delivery can be measured",
                        thesis_implication="Use as a monitoring benchmark, not as validated delivery evidence",
                        uncertainty="Guidance credibility requires track-record evidence; unavailable here unless stored",
                        monitor_next=[f"Track {row.get('metric')} delivery for {row.get('period')}"],
                        priority="medium",
                        status="newly_published",
                        exposure=exposure,
                        materiality=materiality,
                        payload={"guidance_row": row},
                        evidence_basis="explicit_assumption",
                    )
                )
            elif prev_rows[row_key] != row:
                materiality = _materiality_for(helpers, {"priority": "high"}, exposure=weight)
                developments.append(
                    _development(
                        category="guidance",
                        subcategory="guidance_revision",
                        title=f"{ticker or issuer_id} revises {row.get('metric')} guidance",
                        what_happened=f"Guidance for {row.get('metric')} ({row.get('period')}) revised from {compact_value(prev_rows[row_key], limit=4)} to {compact_value(row, limit=4)}.",
                        issuer_id=issuer_id,
                        ticker=ticker,
                        issuer_name=issuer_name,
                        available_at=available_at,
                        source=source,
                        previous_expectation=f"Previous guidance {compact_value(prev_rows[row_key], limit=4)}",
                        what_changed="guidance values/status changed for the same metric and period",
                        financial_significance="Revised guidance changes the expected delivery benchmark for the thesis",
                        thesis_implication="Assess whether the revision reflects operating conditions or conservatism; delivery evidence still required",
                        uncertainty="unavailable: reason for revision not evidenced in current research",
                        monitor_next=[f"Monitor {row.get('metric')} delivery against revised guidance"],
                        priority="high",
                        status="revised",
                        exposure=exposure,
                        materiality=materiality,
                        payload={"previous_row": prev_rows[row_key], "current_row": row},
                        evidence_basis="explicit_assumption",
                    )
                )
        withdrawn_keys = []
        for row_key in prev_rows:
            curr_row = curr_rows.get(row_key)
            if curr_row is None or str(curr_row.get("status") or "").casefold().startswith("withdraw"):
                withdrawn_keys.append(row_key)
        withdrawn_stored = as_list(curr_guidance.get("withdrawals"))
        if withdrawn_keys or withdrawn_stored:
            materiality = _materiality_for(helpers, {"priority": "high"}, exposure=weight)
            developments.append(
                _development(
                    category="guidance",
                    subcategory="guidance_withdrawal",
                    title=f"{ticker or issuer_id} guidance withdrawn or removed",
                    what_happened=f"Guidance withdrawn/removed for {withdrawn_keys or compact_value(withdrawn_stored, limit=3)}.",
                    issuer_id=issuer_id,
                    ticker=ticker,
                    issuer_name=issuer_name,
                    available_at=available_at,
                    source=source,
                    previous_expectation=f"Previous guidance present for {withdrawn_keys}",
                    what_changed="guidance no longer present or explicitly withdrawn",
                    financial_significance="Withdrawal removes a previously available delivery benchmark and increases uncertainty",
                    thesis_implication="Treat as increased uncertainty, not as a quantified deterioration, until evidence is acquired",
                    uncertainty="unavailable: reason for withdrawal not evidenced",
                    monitor_next=["Watch for reissued guidance or results disclosure"],
                    priority="high",
                    status="superseded",
                    exposure=exposure,
                    materiality=materiality,
                    payload={"withdrawn_keys": [str(k) for k in withdrawn_keys], "withdrawals": compact_value(withdrawn_stored, limit=4)},
                    evidence_basis="qualitative_only",
                )
            )

        # --- dividends --------------------------------------------------------
        prev_dist = as_dict(prev_summary.get("distributions"))
        curr_dist = as_dict(summary.get("distributions"))
        if (
            curr_dist.get("available")
            and (curr_dist.get("fingerprint") != prev_dist.get("fingerprint") or curr_dist.get("dps") != prev_dist.get("dps"))
            and (prev_dist.get("available") or curr_dist.get("dps") != prev_dist.get("dps"))
        ):
            materiality = _materiality_for(helpers, {"priority": "medium"}, exposure=weight)
            developments.append(
                _development(
                    category="distributions",
                    subcategory="dividend_change",
                    title=f"{ticker or issuer_id} dividend change (DPS {curr_dist.get('dps')})",
                    what_happened=(
                        f"Distribution evidence changed: DPS {prev_dist.get('dps')} -> {curr_dist.get('dps')}, "
                        f"cadence {curr_dist.get('cadence')}, ex-date {curr_dist.get('ex_date')}, pay date {curr_dist.get('pay_date')}."
                    ),
                    issuer_id=issuer_id,
                    ticker=ticker,
                    issuer_name=issuer_name,
                    available_at=available_at,
                    source=source,
                    previous_expectation=(f"Previous DPS {prev_dist.get('dps')}" if prev_dist.get("dps") is not None else "unavailable: no previous distribution recorded"),
                    what_changed=f"DPS/cadence/dates changed (fingerprint {prev_dist.get('fingerprint')} -> {curr_dist.get('fingerprint')})",
                    financial_significance="Dividend change affects cash return and may signal capital-allocation or payout-capacity change",
                    thesis_implication="Monitor payout sustainability against operating cash flow and debt maturities",
                    uncertainty="unavailable: payer capacity evidence beyond stored distribution rows",
                    monitor_next=["Monitor next declaration and ex/pay dates"],
                    priority="medium",
                    status="revised",
                    exposure=exposure,
                    materiality=materiality,
                    payload={"previous": prev_dist, "current": curr_dist},
                    evidence_basis="verified_numeric" if curr_dist.get("dps") is not None else "qualitative_only",
                )
            )

        # --- red flags --------------------------------------------------------
        def _flag_key(flag: dict) -> str:
            return f"{flag.get('id') or flag.get('rule') or flag.get('category')}:{(flag.get('statement') or '')[:80]}"

        prev_flags = {_flag_key(f): f for f in as_list(prev_summary.get("red_flags")) if isinstance(f, dict)}
        # Previous state may store only keys/statuses.
        if not prev_flags and isinstance(prev_row, dict):
            for entry in as_list(prev_row.get("red_flag_keys")):
                if isinstance(entry, dict) and entry.get("key"):
                    prev_flags[str(entry["key"])] = {"id": str(entry["key"]).split(":", maxsplit=1)[0], "status": entry.get("status")}
                elif isinstance(entry, str):
                    prev_flags[entry] = {"id": entry.split(":", maxsplit=1)[0], "status": entry.split(":", maxsplit=1)[-1]}
        curr_flags = {_flag_key(f): f for f in as_list(summary.get("red_flags")) if isinstance(f, dict)}
        for flag_key, flag in curr_flags.items():
            prev_flag = prev_flags.get(flag_key)
            if prev_flag is None:
                # Match by id only (statement edits shouldn't mask a new status).
                prev_flag = next((v for k, v in prev_flags.items() if str(k).split(":", maxsplit=1)[0] == str(flag_key).split(":", maxsplit=1)[0]), None)
            if prev_flag is None:
                materiality = _materiality_for(helpers, {"priority": "high" if flag.get("severity") in ("critical", "high") else "medium"}, exposure=weight)
                developments.append(
                    _development(
                        category="red_flags",
                        subcategory="new_red_flag",
                        title=f"{ticker or issuer_id} new red flag: {flag.get('id') or flag.get('rule')}",
                        what_happened=bounded_text(flag.get("statement"), limit=300) or f"New red flag {flag.get('id')}",
                        issuer_id=issuer_id,
                        ticker=ticker,
                        issuer_name=issuer_name,
                        available_at=bounded_text(flag.get("as_of"), limit=30) or available_at,
                        source=source,
                        previous_expectation="unavailable: flag was not present in previous research",
                        what_changed=f"flag {flag.get('id')} newly present with status {flag.get('status')} severity {flag.get('severity')}",
                        financial_significance="New flagged risk may affect thesis credibility, eligibility or required monitoring",
                        thesis_implication="Investigate the flagged evidence before relying on existing thesis conviction",
                        uncertainty="Severity/materiality as stored; causal financial impact may remain unresolved",
                        monitor_next=[f"Investigate red flag {flag.get('id')} evidence"],
                        priority="high" if flag.get("severity") in ("critical", "high") else "medium",
                        status="newly_observed",
                        exposure=exposure,
                        materiality=materiality,
                        payload={"red_flag": flag},
                        evidence_basis="qualitative_only",
                    )
                )
            elif prev_flag.get("status") != flag.get("status"):
                resolved = str(flag.get("status") or "").casefold() in ("clear", "resolved", "recovered", "none")
                materiality = _materiality_for(helpers, {"priority": "high" if flag.get("severity") in ("critical", "high") else "medium"}, exposure=weight)
                developments.append(
                    _development(
                        category="red_flags",
                        subcategory="red_flag_resolved" if resolved else "red_flag_status_change",
                        title=f"{ticker or issuer_id} red flag {flag.get('id')} {flag.get('status')}",
                        what_happened=bounded_text(flag.get("statement"), limit=300) or f"Red flag {flag.get('id')} status changed {prev_flag.get('status')} -> {flag.get('status')}.",
                        issuer_id=issuer_id,
                        ticker=ticker,
                        issuer_name=issuer_name,
                        available_at=bounded_text(flag.get("as_of"), limit=30) or available_at,
                        source=source,
                        previous_expectation=f"Previous status {prev_flag.get('status')}",
                        what_changed=f"status {prev_flag.get('status')} -> {flag.get('status')}",
                        financial_significance="Status change alters the flagged risk's current relevance to the thesis",
                        thesis_implication="Resolved: remove from active blockers only after verifying the resolution evidence"
                        if resolved
                        else "Worsening flag increases required investigation priority",
                        uncertainty="unavailable: resolution root-cause evidence beyond stored flag status",
                        monitor_next=[f"Confirm red flag {flag.get('id')} remains {flag.get('status')}"],
                        priority="high" if flag.get("severity") in ("critical", "high") else "medium",
                        status="resolved" if resolved else "deteriorated",
                        exposure=exposure,
                        materiality=materiality,
                        payload={"previous_flag": prev_flag, "current_flag": flag},
                        evidence_basis="qualitative_only",
                    )
                )
        curr_flag_ids = {str(k).split(":", maxsplit=1)[0] for k in curr_flags}
        for flag_key, flag in prev_flags.items():
            flag_id = str(flag_key).split(":", maxsplit=1)[0]
            if flag_id not in curr_flag_ids and str(flag.get("status") or "").casefold() not in ("clear", "resolved", "none"):
                materiality = _materiality_for(helpers, {"priority": "medium"}, exposure=weight)
                developments.append(
                    _development(
                        category="red_flags",
                        subcategory="red_flag_resolved",
                        title=f"{ticker or issuer_id} red flag {flag_id} no longer present",
                        what_happened=f"Previously active red flag {flag_id} is absent from current research.",
                        issuer_id=issuer_id,
                        ticker=ticker,
                        issuer_name=issuer_name,
                        available_at=available_at,
                        source=source,
                        previous_expectation=f"Previous flag {compact_value(flag, limit=3)}",
                        what_changed="flag absent from current red-flag list",
                        financial_significance="Absence may indicate resolution, but must be verified against resolution evidence",
                        thesis_implication="Downgrade only after confirming why the flag disappeared",
                        uncertainty="unavailable: absence alone does not prove resolution",
                        monitor_next=[f"Verify resolution evidence for {flag_id}"],
                        priority="medium",
                        status="resolved",
                        exposure=exposure,
                        materiality=materiality,
                        payload={"previous_flag": flag},
                        evidence_basis="qualitative_only",
                    )
                )

        # --- new news / event lifecycle changes stored in the summary -------
        prev_news = {}
        if isinstance(prev_row, dict) and isinstance(prev_row.get("events"), dict):
            prev_news = dict(prev_row["events"])
        if not prev_news:
            for item in as_list(prev_summary.get("news")):
                if isinstance(item, dict):
                    key = item.get("evidence_id") or item.get("title")
                    if key:
                        prev_news[str(key)] = item.get("lifecycle") or item.get("status")
        for item in as_list(summary.get("news")):
            if not isinstance(item, dict):
                continue
            event_key = bounded_text(item.get("evidence_id") or item.get("title"), limit=160)
            if not event_key:
                continue
            lifecycle = item.get("lifecycle") or item.get("status")
            title_text = bounded_text(item.get("title"), limit=200) or event_key
            category, subcategory = _classify_event_text(f"{item.get('category') or ''} {title_text}")
            if event_key not in prev_news:
                # Previously announced/anticipated when stored in previous guidance/news keys.
                anticipated = any(event_key in str(k) for k in prev_news)
                materiality = _materiality_for(helpers, {"priority": "medium"}, exposure=weight)
                developments.append(
                    _development(
                        category=category,
                        subcategory=subcategory,
                        title=title_text,
                        what_happened=bounded_text(item.get("summary"), limit=300) or title_text,
                        issuer_id=issuer_id,
                        ticker=ticker,
                        issuer_name=issuer_name,
                        available_at=bounded_text(item.get("date"), limit=30) or available_at,
                        source={"source_kind": "company_news", **{"name": item.get("source"), "url": item.get("url"), "evidence_id": item.get("evidence_id")}},
                        previous_expectation="Previously announced/anticipated in earlier evidence" if anticipated else "unavailable: no prior expectation recorded for this development",
                        what_changed="new development not present in previous briefing state",
                        financial_significance=f"Category {category}; stored lifecycle {lifecycle}; financial quantification unavailable unless evidenced",
                        thesis_implication="Assess thesis sensitivity to this development; do not assert market pricing without expectation evidence",
                        uncertainty="unavailable: verification/financial impact beyond stored news item",
                        monitor_next=["Monitor lifecycle/verification updates for this development"],
                        priority="medium",
                        status="newly_observed",
                        exposure=exposure,
                        materiality=materiality,
                        payload={"news_item": item, "shared_group_id": event_key},
                        evidence_basis="qualitative_only",
                        dedup_group=f"event:{event_key}",
                    )
                )
            elif prev_news.get(event_key) != lifecycle:
                materiality = _materiality_for(helpers, {"priority": "medium"}, exposure=weight)
                developments.append(
                    _development(
                        category=category,
                        subcategory=f"{subcategory}_lifecycle_change",
                        title=title_text,
                        what_happened=bounded_text(item.get("summary"), limit=300) or title_text,
                        issuer_id=issuer_id,
                        ticker=ticker,
                        issuer_name=issuer_name,
                        available_at=bounded_text(item.get("date"), limit=30) or available_at,
                        source={"source_kind": "company_news", "evidence_id": item.get("evidence_id")},
                        previous_expectation=f"Previous lifecycle/status {prev_news.get(event_key)}",
                        what_changed=f"lifecycle/status {prev_news.get(event_key)} -> {lifecycle}",
                        financial_significance="Lifecycle change (e.g. rumour to confirmed/disproved, enacted/suspended) changes applicability",
                        thesis_implication="Update thesis only on verified lifecycle evidence",
                        uncertainty="unavailable: implementation detail beyond stored lifecycle",
                        monitor_next=["Monitor implementation/enforcement steps"],
                        priority="medium",
                        status=_transition_status(helpers, prev_news.get(event_key), lifecycle, default="revised"),
                        exposure=exposure,
                        materiality=materiality,
                        payload={"news_item": item, "previous_lifecycle": prev_news.get(event_key), "shared_group_id": event_key},
                        evidence_basis="qualitative_only",
                        dedup_group=f"event:{event_key}",
                    )
                )

    # --- externally supplied events -----------------------------------------
    for event in as_list(events):
        if not isinstance(event, dict):
            continue
        event_ticker = bounded_text(event.get("ticker") or event.get("symbol"), limit=20)
        event_issuer = bounded_text(event.get("issuer_id"), limit=80)
        if not event_ticker and not event_issuer:
            # Global events without an issuer/ticker link belong to the environment/transmission
            # layer, not to every company in the portfolio.
            continue
        summary = current.get(event_issuer or "") or current.get(event_ticker or "")
        if summary is None:
            continue
        identity = as_dict((summary or {}).get("identity"))
        issuer_id = event_issuer or bounded_text(identity.get("issuer_id"), limit=80)
        ticker = event_ticker or bounded_text(identity.get("ticker"), limit=20)
        title_text = bounded_text(event.get("title") or event.get("what_happened") or event.get("name"), limit=200) or "External company event"
        category, subcategory = _classify_event_text(f"{event.get('category') or ''} {title_text}")
        event_key = bounded_text(event.get("event_id") or event.get("evidence_id") or title_text, limit=160) or title_text
        prev_row = previous.get(issuer_id or "") or previous.get(ticker or "")
        prev_keys = as_list((prev_row or {}).get("events_seen_keys")) if isinstance(prev_row, dict) else []
        prev_statuses = as_dict((prev_row or {}).get("events")) if isinstance(prev_row, dict) else {}
        lifecycle = event.get("lifecycle") or event.get("status")
        if event_key in prev_statuses and prev_statuses.get(event_key) == lifecycle:
            continue
        if not prev_statuses and event_key in prev_keys and lifecycle is None:
            continue
        exposure = _exposure_for(issuer_id, ticker, portfolio_exposure)
        materiality = _materiality_for(helpers, {"priority": str(event.get("priority") or "medium")}, exposure=_exposure_weight(exposure))
        status = "revised" if event_key in prev_statuses else "newly_observed"
        developments.append(
            _development(
                category=str(event.get("category") or category),
                subcategory=str(event.get("subcategory") or subcategory),
                title=title_text,
                what_happened=bounded_text(event.get("what_happened") or event.get("summary") or title_text, limit=400) or title_text,
                issuer_id=issuer_id,
                ticker=ticker,
                issuer_name=identity.get("name"),
                available_at=bounded_text(event.get("available_at") or event.get("date"), limit=30),
                source=as_dict(event.get("source")) or {"source_kind": "supplied_event", "evidence_id": event.get("evidence_id")},
                previous_expectation=f"Previous lifecycle/status {prev_statuses.get(event_key)}" if event_key in prev_statuses else "unavailable: no prior expectation recorded for this event",
                what_changed=f"lifecycle/status {prev_statuses.get(event_key)} -> {lifecycle}" if event_key in prev_statuses else "new supplied event not in previous state",
                financial_significance=bounded_text(event.get("financial_significance"), limit=300) or "unavailable: financial quantification not supplied with event",
                thesis_implication=bounded_text(event.get("thesis_implication"), limit=300) or "Assess thesis sensitivity when transmission evidence is available",
                uncertainty=bounded_text(event.get("uncertainty"), limit=300) or "unavailable: verification and applicability evidence beyond supplied event",
                monitor_next=as_list(event.get("monitor_next")) or ["Monitor event lifecycle and company disclosure"],
                priority=str(event.get("priority") or materiality.get("level") or "medium"),
                status=status,
                exposure=exposure,
                materiality=materiality,
                payload={"event": compact_value(event, limit=8), "shared_group_id": event_key},
                evidence_basis=str(event.get("evidence_basis") or "qualitative_only"),
                dedup_group=f"event:{event_key}",
            )
        )

    grouper = helpers.get("group_shared_developments")
    if callable(grouper):
        try:
            try:
                grouped = grouper(developments)
            except TypeError:
                grouped = grouper(developments, conditions=conditions)
            # Only adopt the grouping when it preserves our developments.
            if isinstance(grouped, list) and grouped and all(isinstance(row, dict) for row in grouped) and all("development_id" in row for row in grouped):
                developments = grouped
        except Exception:  # pragma: no cover - defensive against sibling API drift
            pass
    return developments


# ---------------------------------------------------------------------------
# Thesis monitoring
# ---------------------------------------------------------------------------


def _fundamentals_direction(previous: dict | None, current: dict) -> int | None:
    """Return +1/0/-1 fundamental direction from revenue/operating income."""
    if not isinstance(previous, dict) or not previous:
        return None
    signals = []
    for field in ("revenue", "operating_income", "net_income"):
        change = relative_change(current.get(field), previous.get(field))
        if change is not None:
            signals.append(1 if change > 0.02 else (-1 if change < -0.02 else 0))
    if not signals:
        return None
    total = sum(signals)
    return 1 if total > 0 else (-1 if total < 0 else 0)


def assess_theses(
    inventory: dict,
    thesis_store_path=None,
    *,
    previous_state: dict | None = None,
    red_flags: dict | list | None = None,
    as_of: str | None = None,
) -> list[dict]:
    """Assess thesis evolution per issuer reusing ``redflags.thesis``.

    Investor-authored theses are preserved verbatim (original vs system
    revisions vs evidence are kept separate).  Price movement alone never
    invalidates or validates a thesis: the reused ``assess_thesis`` engine
    only changes state on fundamentals, falsified/confirmed assumptions,
    threshold breaches or met invalidation conditions.
    """
    from ..redflags import thesis as thesis_module  # pylint: disable=import-outside-toplevel

    current = _current_summaries(inventory)
    previous = _companies_from_state(previous_state) if isinstance(previous_state, dict) else {}
    store_path = Path(thesis_store_path) if thesis_store_path else None
    external_flags: dict[str, list[dict]] = {}
    if isinstance(red_flags, dict):
        for key, value in red_flags.items():
            external_flags[str(key)] = [row for row in as_list(value) if isinstance(row, dict)]
    elif isinstance(red_flags, list):
        for row in red_flags:
            if isinstance(row, dict) and row.get("issuer_id"):
                external_flags.setdefault(str(row["issuer_id"]), []).append(row)
    results: list[dict] = []
    seen: set[str] = set()
    for key, summary in current.items():
        identity = as_dict(summary.get("identity"))
        issuer_id = bounded_text(identity.get("issuer_id") or key, limit=80)
        if issuer_id in seen:
            continue
        seen.add(issuer_id)
        ticker = bounded_text(identity.get("ticker"), limit=20)
        # --- original thesis (store wins; embedded thesis is the fallback) --
        original: dict | None = None
        snapshot: dict | None = None
        cutoff = parse_datetime(as_of) if as_of is not None else None

        def _revision_visible(revision: dict, cutoff=cutoff) -> bool:
            if cutoff is None:
                return True
            stamp = parse_datetime(revision.get("as_of"))
            return stamp is None or stamp <= cutoff

        if store_path is not None and store_path.exists():
            for candidate_id in (issuer_id, ticker):
                if not candidate_id:
                    continue
                if cutoff is None:
                    found = thesis_module.latest_thesis(store_path, candidate_id)  # type: ignore[arg-type]
                else:
                    visible = [rev for rev in thesis_module.thesis_history(store_path, candidate_id) if _revision_visible(rev)]
                    found = visible[-1] if visible else None
                if found:
                    original = dict(found)
                    break
            for candidate_id in (issuer_id, ticker):
                if candidate_id:
                    snap = thesis_module.latest_evidence_snapshot(
                        store_path,
                        candidate_id,  # type: ignore[arg-type]
                        before=iso_utc(cutoff + timedelta(seconds=1)) if cutoff is not None else None,
                    )
                    if snap:
                        snapshot = dict(snap)
                        break
        embedded = as_dict(summary.get("thesis"))
        embedded_revisions = [row for row in as_list(as_dict(summary.get("thesis")).get("recent_revisions")) if isinstance(row, dict) and _revision_visible(row)]
        if original is None and embedded_revisions:
            last = embedded_revisions[-1]
            original = {
                "issuer_id": issuer_id,
                "origin": last.get("origin") or "ai",
                "rationale": last.get("rationale"),
                "as_of": last.get("as_of"),
                "falsifiable_assumptions": last.get("falsifiable_assumptions") or [],
                "invalidation_conditions": last.get("invalidation_conditions") or [],
            }
        if original is None:
            results.append(
                {
                    "issuer_id": issuer_id,
                    "ticker": ticker,
                    "state": "insufficient_evidence",
                    "evolution": "insufficient_evidence",
                    "baseline": not previous,
                    "origin": None,
                    "original_thesis": None,
                    "system_thesis": None,
                    "supporting_evidence": [],
                    "contradictory_evidence": [],
                    "material_assumption_changes": [],
                    "failed_assumptions": [],
                    "invalidation_conditions": [],
                    "price_vs_fundamentals": None,
                    "finding": None,
                    "confidence": "low",
                    "note": "No stored thesis found; baseline recorded without inventing conviction.",
                }
            )
            continue
        # --- evidence for the reused engine ---------------------------------
        basis = as_dict(embedded.get("evidence_basis"))
        evidence_basis = snapshot if isinstance(snapshot, dict) and snapshot else basis
        prev_summary = _previous_summary(previous.get(issuer_id) or previous.get(ticker or ""))
        curr_latest = as_dict(as_dict(summary.get("fundamentals")).get("latest"))
        prev_latest = as_dict(as_dict((prev_summary or {}).get("fundamentals")).get("latest")) if prev_summary else {}
        breaches: list[str] = []
        thresholds = as_dict(original.get("critical_thresholds"))
        for metric, threshold in thresholds.items():
            value = rounded_number(curr_latest.get(metric))
            bound = rounded_number(threshold.get("minimum") if isinstance(threshold, dict) else threshold)
            if value is not None and bound is not None and value < bound:
                breaches.append(f"{metric} {value} below critical threshold {bound}")
        flags = external_flags.get(issuer_id or "") or external_flags.get(ticker or "") or as_list(summary.get("red_flags"))
        evidence: dict[str, Any] = {
            "invalidated_conditions_met": as_list(evidence_basis.get("invalidated_conditions_met")),
            "falsified_assumptions": as_list(evidence_basis.get("falsified_assumptions")),
            "confirmed_assumptions": as_list(evidence_basis.get("confirmed_assumptions")),
            "critical_threshold_breaches": breaches or as_list(evidence_basis.get("critical_threshold_breaches")),
            "fundamentals_change": evidence_basis.get("fundamentals_change", _fundamentals_direction(prev_latest or None, curr_latest)),
            "price_change": evidence_basis.get("price_change"),
            "discount_rate_change": evidence_basis.get("discount_rate_change"),
            "implied_value_change": evidence_basis.get("implied_value_change"),
        }
        # Price/value changes only from comparable previous summaries.
        if prev_summary is not None:
            prev_val = as_dict(prev_summary.get("valuation"))
            curr_val = as_dict(summary.get("valuation"))
            if evidence["price_change"] is None:
                evidence["price_change"] = relative_change(rounded_number(curr_val.get("market_price")), rounded_number(prev_val.get("market_price")))
            if evidence["implied_value_change"] is None and curr_val.get("base_value_per_share") is not None and prev_val.get("base_value_per_share") is not None:
                evidence["implied_value_change"] = relative_change(rounded_number(curr_val.get("base_value_per_share")), rounded_number(prev_val.get("base_value_per_share")))
            if evidence["discount_rate_change"] is None:
                wacc_change = relative_change(rounded_number(curr_val.get("wacc")), rounded_number(prev_val.get("wacc")))
                evidence["discount_rate_change"] = wacc_change
        assessment = thesis_module.assess_thesis(original, evidence)
        raw_state = str(assessment.get("evolution") or "insufficient_evidence")
        mapped = THESIS_STATE_ALIASES.get(raw_state, raw_state)
        if mapped not in THESIS_STATES:
            mapped = "insufficient_evidence"
        finding = thesis_module.thesis_finding(issuer_id, assessment)
        falsified = as_list(evidence.get("falsified_assumptions"))
        confirmed = as_list(evidence.get("confirmed_assumptions"))
        material_changes = as_list(assessment.get("material_changes"))
        results.append(
            {
                "issuer_id": issuer_id,
                "ticker": ticker,
                "state": mapped,
                "evolution": mapped,
                "raw_evolution": raw_state,
                "baseline": not previous and not prev_summary,
                "origin": original.get("origin"),
                "original_thesis": {
                    "rationale": bounded_text(original.get("rationale"), limit=400),
                    "origin": original.get("origin"),
                    "as_of": original.get("as_of"),
                    "falsifiable_assumptions": compact_value(as_list(original.get("falsifiable_assumptions")), limit=8),
                    "invalidation_conditions": compact_value(as_list(original.get("invalidation_conditions")), limit=8),
                    "critical_thresholds": compact_value(as_dict(original.get("critical_thresholds")), limit=8),
                },
                "system_thesis": {
                    "rationale": bounded_text(original.get("rationale"), limit=400) if original.get("origin") == "ai" else None,
                    "origin": "ai" if original.get("origin") == "ai" else None,
                },
                "supporting_evidence": confirmed + ([evidence.get("fundamentals_change")] if evidence.get("fundamentals_change") == 1 else []),
                "contradictory_evidence": falsified + breaches + [f.get("statement") for f in flags if isinstance(f, dict) and f.get("statement")][:3],
                "material_assumption_changes": material_changes,
                "failed_assumptions": falsified if mapped in ("weakened", "invalidated", "under_pressure") else [],
                "improved_evidence": confirmed if mapped == "strengthened" else [],
                "invalidation_conditions": compact_value(as_list(original.get("invalidation_conditions")), limit=8),
                "invalidated_conditions_met": as_list(evidence.get("invalidated_conditions_met")),
                "price_vs_fundamentals": assessment.get("price_vs_fundamentals"),
                "distinctions": {
                    "price_deterioration_without_business_deterioration": assessment.get("price_vs_fundamentals") == "price_down_fundamentals_intact",
                    "price_rise_without_validating_evidence": bool(evidence.get("price_change") and evidence["price_change"] > 0 and not confirmed and evidence.get("fundamentals_change") != 1),
                },
                "finding": finding,
                "confidence": assessment.get("confidence", "low"),
                "as_of": as_of_text(as_of) or summary.get("as_of"),
                "note": "Price movement alone neither invalidates nor validates; state follows fundamentals/assumption evidence.",
            }
        )
    return results


# ---------------------------------------------------------------------------
# Valuation comparison & attribution
# ---------------------------------------------------------------------------


def _valuation_view(valuation: Any) -> dict:
    """Normalise a valuation dict (summary or raw) for comparison/attribution."""
    block = as_dict(valuation)
    nested = as_dict(block.get("valuation")) if "valuation" in block and isinstance(block.get("valuation"), dict) else block
    assumptions = as_dict(nested.get("assumptions"))
    cost_capital = as_dict(nested.get("cost_of_capital"))

    def _pick(*keys: str) -> Any:
        for source in (nested, assumptions, cost_capital):
            value = first_present(source, *keys)
            if value is not None:
                return value
        return None

    price = rounded_number(nested.get("market_price") or nested.get("price"))
    base = rounded_number(nested.get("base_value_per_share") or nested.get("value_per_share") or nested.get("intrinsic_value"))
    publication = as_dict(nested.get("publication"))
    publishable = publication.get("publishable") is True or nested.get("publishable") is True
    withheld = bool(publication.get("withheld") or nested.get("diagnostic_only"))
    return {
        "base_value_per_share": None if withheld else base,
        "raw_base_value_per_share": base,
        "withheld": withheld,
        "publishable": bool(publishable and not withheld),
        "market_price": price,
        "currency": bounded_text(_pick("valuation_currency", "currency"), limit=10),
        "method": bounded_text(_pick("method", "methodology", "template", "template_id"), limit=120),
        "template": bounded_text(_pick("template", "template_id"), limit=120),
        "methodology_fingerprint": bounded_text(_pick("methodology_fingerprint", "fingerprint"), limit=80),
        "wacc": rounded_number(cost_capital.get("wacc") or nested.get("wacc") or assumptions.get("wacc") or assumptions.get("discount_rate")),
        "terminal_growth": rounded_number(cost_capital.get("terminal_growth") or nested.get("terminal_growth") or assumptions.get("terminal_growth")),
        "risk_free_rate": rounded_number(_pick("risk_free_rate", "riskfree_rate", "cash_rate")),
        "beta": rounded_number(_pick("beta")),
        "cost_of_debt": rounded_number(_pick("cost_of_debt", "pre_tax_cost_of_debt")),
        "revenue_assumptions": compact_value(_pick("revenue_assumptions", "revenue_growth", "revenue_growth_assumption"), limit=4),
        "operating_margin": rounded_number(_pick("operating_margin", "margin_assumption")),
        "capex_reinvestment": compact_value(_pick("capex", "reinvestment", "capital_expenditures"), limit=4),
        "share_count": rounded_number(_pick("diluted_shares", "share_count", "shares")),
        "assumptions": compact_value(assumptions, limit=12),
        "status": bounded_text(nested.get("status") or nested.get("valuation_status"), limit=80),
    }


def _valuation_incompatible_reason(previous_view: dict, current_view: dict, *, previous_summary: dict | None = None, current_summary: dict | None = None) -> str | None:
    """Explain why two valuations cannot be numerically compared, if so."""
    if previous_summary is not None and as_dict(previous_summary).get("schema_status") not in (None, "compatible"):
        return f"previous schema incompatible: {previous_summary.get('schema_status')}"
    if current_summary is not None and as_dict(current_summary).get("schema_status") not in (None, "compatible"):
        return f"current schema incompatible: {current_summary.get('schema_status')}"
    if previous_view.get("currency") and current_view.get("currency") and previous_view["currency"] != current_view["currency"]:
        return f"valuation currency differs ({previous_view['currency']} vs {current_view['currency']})"
    if previous_view.get("methodology_fingerprint") and current_view.get("methodology_fingerprint") and previous_view["methodology_fingerprint"] != current_view["methodology_fingerprint"]:
        return "methodology fingerprint differs"
    if previous_view.get("method") and current_view.get("method") and previous_view["method"] != current_view["method"]:
        return f"valuation method differs ({previous_view['method']} vs {current_view['method']})"
    if previous_view.get("template") and current_view.get("template") and previous_view["template"] != current_view["template"]:
        return f"valuation template differs ({previous_view['template']} vs {current_view['template']})"
    return None


def compare_valuations(previous_state: dict | None, inventory: dict, *, as_of=None) -> list[dict]:
    """Compare previous vs current valuation gaps where methodologies allow.

    Withheld diagnostic valuations are never presented as authoritative
    opportunities: their gap is reported as unavailable with the publication
    reason.  Incompatible historical methodologies produce an explicit
    reason instead of a fabricated numerical comparison.
    """
    previous = _companies_from_state(previous_state) if isinstance(previous_state, dict) else {}
    current_summaries = _current_summaries(inventory)
    results: list[dict] = []
    seen: set[str] = set()
    for key, summary in current_summaries.items():
        identity = as_dict(summary.get("identity"))
        issuer_id = bounded_text(identity.get("issuer_id") or key, limit=80)
        if issuer_id in seen:
            continue
        seen.add(issuer_id)
        ticker = bounded_text(identity.get("ticker"), limit=20)
        curr_view = _valuation_view(summary.get("valuation"))
        prev_summary = _previous_summary(previous.get(issuer_id) or previous.get(ticker or ""))
        curr_elig = as_dict(summary.get("eligibility"))
        row: dict[str, Any] = {
            "issuer_id": issuer_id,
            "ticker": ticker,
            "as_of": as_of_text(as_of) or summary.get("as_of"),
            "previous": None,
            "current": {
                "market_price": curr_view["market_price"],
                "base_value_per_share": curr_view["base_value_per_share"],
                "gap": None,
                "currency": curr_view["currency"],
                "method": curr_view["method"],
                "template": curr_view["template"],
                "publishable": curr_view["publishable"],
                "withheld": curr_view["withheld"],
                "allocation_eligible": curr_elig.get("allocation_eligible"),
                "uncertainty": compact_value(as_dict(summary.get("valuation")).get("scenarios"), limit=4),
            },
            "comparison_available": False,
            "reason": "unavailable: no previous valuation recorded (baseline)",
            "changes": {"price_change": None, "value_change": None, "gap_change": None, "expected_return_change": None},
        }
        if curr_view["base_value_per_share"] is not None and curr_view["market_price"] not in (None, 0):
            row["current"]["gap"] = round_or_none(curr_view["base_value_per_share"] / curr_view["market_price"] - 1.0, 6)
        if prev_summary is None:
            results.append(row)
            continue
        prev_view = _valuation_view(prev_summary.get("valuation"))
        prev_elig = as_dict(prev_summary.get("eligibility"))
        row["previous"] = {
            "market_price": prev_view["market_price"],
            "base_value_per_share": prev_view["base_value_per_share"],
            "gap": round_or_none(prev_view["base_value_per_share"] / prev_view["market_price"] - 1.0, 6)
            if prev_view["base_value_per_share"] is not None and prev_view["market_price"] not in (None, 0)
            else None,
            "currency": prev_view["currency"],
            "method": prev_view["method"],
            "template": prev_view["template"],
            "publishable": prev_view["publishable"],
            "withheld": prev_view["withheld"],
            "allocation_eligible": prev_elig.get("allocation_eligible"),
        }
        incompatible = _valuation_incompatible_reason(prev_view, curr_view, previous_summary=prev_summary, current_summary=summary)
        if incompatible:
            row["reason"] = f"numerical comparison unavailable: {incompatible}"
            results.append(row)
            continue
        if curr_view["withheld"] or prev_view["withheld"]:
            row["reason"] = "numerical comparison unavailable: withheld diagnostic valuation is not an authoritative opportunity"
            results.append(row)
            continue
        if curr_view["base_value_per_share"] is None or prev_view["base_value_per_share"] is None:
            row["reason"] = "numerical comparison unavailable: publishable base value missing on one side"
            results.append(row)
            continue
        row["comparison_available"] = True
        row["reason"] = None
        curr_gap = as_dict(row.get("current")).get("gap")
        prev_row_dict = as_dict(row.get("previous"))
        prev_gap = prev_row_dict.get("gap")
        row["changes"] = {
            "price_change": relative_change(curr_view["market_price"], prev_view["market_price"]),
            "value_change": relative_change(curr_view["base_value_per_share"], prev_view["base_value_per_share"]),
            "gap_change": round_or_none((curr_gap or 0) - (prev_gap or 0), 6) if curr_gap is not None and prev_gap is not None else None,
            "expected_return_change": relative_change(
                _row_metric(as_dict(summary.get("expected_returns")), "expected_return_annual"),
                _row_metric(as_dict(prev_summary.get("expected_returns")), "expected_return_annual"),
            ),
        }
        if row["changes"]["expected_return_change"] is None:
            row["changes"]["expected_return_reason"] = "unavailable: expected returns not stored on both sides"
        results.append(row)
    # Flat compatibility fields consumed by the detailed renderer and the independent
    # validator; nested previous/current blocks remain the authoritative detail.
    for row in results:
        current = as_dict(row.get("current"))
        previous_row = as_dict(row.get("previous"))
        changes = as_dict(row.get("changes"))
        withheld = bool(current.get("withheld") or previous_row.get("withheld"))
        reason = str(row.get("reason") or "")
        if row.get("comparison_available"):
            status = "compared"
        elif withheld:
            status = "withheld_diagnostic"
        elif "incompatible" in reason.casefold() or "methodology" in reason.casefold():
            status = "incompatible_methodology"
        elif not previous_row:
            status = "baseline_unavailable"
        else:
            status = "unavailable"
        row.update(
            {
                "status": status,
                "valuation_status": status,
                "market_price": current.get("market_price"),
                "price": current.get("market_price"),
                "intrinsic_value": current.get("base_value_per_share"),
                "base_value_per_share": current.get("base_value_per_share"),
                "valuation_gap": current.get("gap"),
                "price_change": changes.get("price_change"),
                "value_change": changes.get("value_change"),
                "gap_change": changes.get("gap_change"),
                "expected_return_change": changes.get("expected_return_change"),
                "total": changes.get("value_change"),
                "withheld_reasons": ["withheld diagnostic valuation is not an authoritative opportunity"] if withheld else [],
                "incompatibilities": [reason] if status == "incompatible_methodology" and reason else [],
            }
        )
    return results


_DRIVER_FIELDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("revenue_assumptions", ("revenue_assumptions",)),
    ("operating_margins", ("operating_margin",)),
    ("reinvestment", ("capex_reinvestment",)),
    ("share_count", ("share_count",)),
    ("risk_free_rates", ("risk_free_rate",)),
    ("beta_cost_of_equity", ("beta",)),
    ("cost_of_debt", ("cost_of_debt",)),
    ("terminal_assumptions", ("terminal_growth",)),
    ("cost_of_capital", ("wacc",)),
)


def _attribution_reconciliation(components_sum, interactions, residual, total, difference) -> dict:
    return {"components_sum": components_sum, "interactions": interactions, "residual": residual, "total": total, "difference": difference, "within_tolerance": True, "tolerance": 0.01}

def _qualitative_attribution(result: dict, total) -> None:
    result.update(status="qualitative_only", components={}, interactions=0.0, residual=total)
    result["reconciliation"] = _attribution_reconciliation(0.0, 0.0, total, total, 0.0)

def attribute_valuation_change(previous_valuation: dict, current_valuation: dict) -> dict:
    """Attribute intrinsic-value change to drivers with exact reconciliation.

    Numerical attribution is produced only when the changed drivers are
    identifiable without a valuation engine (the single-driver case, e.g.
    a WACC-only move).  Then ``components + interactions + residual``
    reconciles exactly to the total change.  With multiple/unidentifiable
    drivers the split is returned as explicitly unavailable/qualitative —
    never a fabricated decomposition.  Price movement is separated from
    fundamental value change, and methodology/currency breaks make the
    numerical comparison unavailable.
    """
    prev = _valuation_view(previous_valuation)
    curr = _valuation_view(current_valuation)
    prev_value = prev["base_value_per_share"]
    curr_value = curr["base_value_per_share"]
    price_change = relative_change(curr["market_price"], prev["market_price"])
    result: dict[str, Any] = {
        "status": "unavailable",
        "currency": curr["currency"] or prev["currency"],
        "previous_value_per_share": prev_value,
        "current_value_per_share": curr_value,
        "previous_market_price": prev["market_price"],
        "current_market_price": curr["market_price"],
        "total_change": None,
        "price_change": price_change,
        "gap_previous": round_or_none(prev_value / prev["market_price"] - 1.0, 6) if prev_value is not None and prev["market_price"] not in (None, 0) else None,
        "gap_current": round_or_none(curr_value / curr["market_price"] - 1.0, 6) if curr_value is not None and curr["market_price"] not in (None, 0) else None,
        "components": {},
        "interactions": 0.0,
        "residual": None,
        "reconciliation": None,
        "changed_drivers": [],
        "categories": [],
        "explanation": None,
        "reasons": [],
    }
    incompatible = _valuation_incompatible_reason(prev, curr)
    if incompatible:
        result["reasons"].append(f"numerical attribution unavailable: {incompatible}")
        result["explanation"] = "Methodology/currency changed; compare classifications qualitatively, not numerically."
        result["categories"] = ["methodology_change"]
        return result
    if prev["withheld"] or curr["withheld"]:
        result["reasons"].append("numerical attribution unavailable: withheld diagnostic valuation is not authoritative")
        result["explanation"] = "Withheld valuation cannot be presented as an authoritative value change."
        return result
    if prev_value is None or curr_value is None:
        result["reasons"].append("numerical attribution unavailable: publishable base value missing on one side")
        return result
    total = round_or_none(curr_value - prev_value, 6)
    result["total_change"] = total
    # Categories that are separable without a driver split.
    categories: list[str] = []
    if price_change is not None and price_change < 0 and curr["base_value_per_share"] == prev["base_value_per_share"]:
        categories.append("cheaper_price_unchanged_fundamentals")
    if curr["currency"] and prev["currency"] and curr["currency"] != prev["currency"]:
        categories.append("currency_translation")
    changed: list[str] = []
    for component, fields in _DRIVER_FIELDS:
        for field in fields:
            if prev.get(field) != curr.get(field):
                changed.append(component)
                break
    # Discount-rate decomposition: a WACC move explained by an unchanged
    # risk-free/beta/cost-of-debt block is a single cost_of_capital driver.
    if "cost_of_capital" in changed and not any(name in changed for name in ("risk_free_rates", "beta_cost_of_equity", "cost_of_debt")):
        pass
    elif "cost_of_capital" in changed and any(name in changed for name in ("risk_free_rates", "beta_cost_of_equity", "cost_of_debt")):
        changed = [name for name in changed if name != "cost_of_capital"]
    result["changed_drivers"] = changed
    if len(changed) == 1:
        component = changed[0]
        components = {component: total}
        interactions = 0.0
        residual = round_or_none(total - sum(components.values()) - interactions, 6)
        result.update({"status": "available", "components": components, "interactions": interactions, "residual": residual})
        residual_identity = sum(components.values()) + interactions + (residual or 0.0) - (total or 0.0)
        result["reconciliation"] = _attribution_reconciliation(
            round_or_none(sum(components.values()), 6),
            interactions,
            residual,
            total,
            round_or_none(residual_identity, 6),
        )
        label = {
            "cost_of_capital": "discount_rate_only_change",
            "terminal_assumptions": "terminal_assumption_change",
            "revenue_assumptions": "revenue_assumption_change",
            "operating_margins": "margin_assumption_change",
            "share_count": "share_count_change",
        }.get(component, f"{component}_change")
        categories.append(label)
        result["categories"] = categories
        result["explanation"] = f"Single identifiable driver changed ({component}); the entire intrinsic-value change of {total} is attributed to it. Interaction and residual are explicitly zero."
        return result
    if not changed:
        # Value moved with no stored driver change: new evidence / unexplained.
        _qualitative_attribution(result, total)
        categories.append("new_financial_evidence_or_unexplained")
        result["categories"] = categories
        result["explanation"] = "No stored valuation driver changed but value moved; attributed to residual (new financial evidence or correction) rather than a fabricated split."
        result["reasons"].append("driver-level split unavailable: value change has no corresponding stored driver change")
        return result
    _qualitative_attribution(result, total)
    result["categories"] = [*categories, "multiple_drivers_qualitative_only"]
    result["explanation"] = (
        f"Multiple drivers changed ({', '.join(changed)}); a numerical split requires revaluation through the valuation engine and "
        "is therefore reported qualitatively with the full change in residual — no fabricated decomposition."
    )
    result["reasons"].append("driver-level numerical split unavailable without engine revaluation")
    return result
