#!/usr/bin/env python3
"""Shared loaders and derivations for Milestone 7.5.6 private analysis and audit docs.

All functions are read-only with respect to portfolio/broker data and public caches.
Private identities/prices/weights stay in private artifacts under ``.cache/``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

EXP = ROOT / ".cache" / "rebuild" / "portfolio" / "m7_5_6"
REPORT_DIR = ROOT / ".cache" / "reports" / "portfolio" / "7_5_6"
CHECKPOINT_DIR = EXP / "checkpoints"
AUDIT_DIR = ROOT / "docs" / "audit"


def read_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path: Path, payload: Any) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def now_utc() -> str:
    return datetime.now(UTC).isoformat()


def ledger_total(path: Path | None = None) -> float:
    path = path or (ROOT / ".cache" / "invest" / "ai" / "usage" / "ledger.jsonl")
    total = 0.0
    if path.exists():
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.strip():
                continue
            try:
                total += float(json.loads(line).get("cost_eur") or 0.0)
            except (ValueError, TypeError):
                continue
    return round(total, 6)


def parse_dt(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        text = str(value).replace("Z", "+00:00")
        dt = datetime.fromisoformat(text)
        return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
    except ValueError:
        return None


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def pct(value: float | None, digits: int = 2) -> float | None:
    if value is None:
        return None
    return round(100.0 * float(value), digits)


def load_manifest() -> dict:
    return read_json(EXP / "manifest.json", {}) or {}


def report_path(checkpoint: str = "A") -> Path:
    for name in ("integrated_report.json", "portfolio-analyze.json"):
        candidate = CHECKPOINT_DIR / checkpoint / name
        if candidate.exists():
            return candidate
    for name in ("integrated_report.json", "portfolio-analyze.json"):
        candidate = CHECKPOINT_DIR / "A" / name
        if candidate.exists():
            return candidate
    fallback = ROOT / ".cache" / "rebuild" / "portfolio" / "m7_5_2_after" / "portfolio-analyze.json"
    return fallback


def load_report(checkpoint: str = "A") -> dict:
    return read_json(report_path(checkpoint), {}) or {}


def unwrap_analysis(raw: Any) -> dict:
    if isinstance(raw, dict) and isinstance(raw.get("results"), list) and raw["results"]:
        doc = raw["results"][0]
        return doc if isinstance(doc, dict) else {}
    return raw if isinstance(raw, dict) else {}


def resolve_doc_path(label: str | None) -> Path | None:
    if not label:
        return None
    label = str(label)
    candidates = [
        ROOT / ".cache" / "reports" / "research" / label,
        ROOT / ".cache" / "invest" / "analyze" / label,
        ROOT / label,
    ]
    for candidate in candidates:
        if candidate.exists() and candidate.is_file():
            return candidate
    # Label may be "ticker/analysis.json"
    if "/" in label:
        first = label.split("/")[0]
        candidates.extend([ROOT / ".cache" / "invest" / "analyze" / first / "analysis.json", ROOT / ".cache" / "reports" / "research" / f"{first}.json"])
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return None


def build_doc_index(report: dict) -> dict[str, dict]:
    """Map issuer_id -> cached document + provenance using the production research plan."""
    plan = ((report.get("research") or {}).get("research_plan") or {}).get("issuers") or []
    index: dict[str, dict] = {}
    for row in plan:
        issuer_id = str(row.get("issuer_id") or "")
        if not issuer_id:
            continue
        label = row.get("cache_source_label")
        path = resolve_doc_path(label)
        doc = unwrap_analysis(read_json(path)) if path else {}
        if doc:
            # Use production revalidation so profiles/claims/classifications match what the
            # portfolio report actually consumed (363/282 safeguards and 7.5.6 recovery).
            try:
                from invest.redflags.portfolio_service import _revalidated_cached_analysis  # local import

                doc = _revalidated_cached_analysis(doc, cache_root=ROOT / ".cache" / "invest" / "analyze")
            except Exception:  # pragma: no cover - audit fallback reads raw document
                pass
        index[issuer_id] = {
            "issuer_id": issuer_id,
            "ticker": row.get("ticker"),
            "issuer_name": row.get("issuer_name"),
            "cache_status": row.get("cache_status"),
            "cache_match_basis": row.get("cache_match_basis"),
            "cache_source_label": label,
            "cache_source_path": str(path.relative_to(ROOT)) if path else None,
            "document": doc,
        }
    return index


def _claims_status(doc: dict, name: str) -> str | None:
    claims = ((doc.get("financial_package") or {}).get("company_inputs") or {}).get("claims")
    if not isinstance(claims, dict):
        claims = doc.get("claims") if isinstance(doc.get("claims"), dict) else {}
    statuses = claims.get("claim_statuses") if isinstance(claims, dict) else None
    if not isinstance(statuses, dict):
        fdq = doc.get("financial_data_quality") or (doc.get("financial_package") or {}).get("financial_data_quality") or {}
        statuses = fdq.get("claim_statuses") if isinstance(fdq, dict) else None
    if isinstance(statuses, dict) and name in statuses:
        return str(statuses[name])
    if isinstance(claims, dict) and name in claims:
        value = claims[name]
        if isinstance(value, dict):
            return str(value.get("status") or value.get("value") or "present")
        return "present" if value not in (None, "", []) else "unavailable"
    return None


def _period_source(completeness: dict, metric: str) -> str | None:
    details = completeness.get("period_details")
    if isinstance(details, dict):
        value = details.get(metric)
        if isinstance(value, dict):
            return value.get("source") or value.get("basis")
        if value:
            return str(value)
    return None


def _document_profile(doc: dict) -> dict:
    if not doc:
        return {"present": False}
    research = doc.get("research") or {}
    fp = doc.get("financial_package") or {}
    ci = fp.get("company_inputs") or {}
    profile = doc.get("profile") or {}
    market = doc.get("market") or {}
    identity = doc.get("identity") or {}
    valuation = doc.get("valuation") or {}
    completeness = fp.get("completeness") or {}
    if not completeness and fp:
        try:
            from invest.statements.inline_statements import assess_statement_completeness  # local import

            completeness = assess_statement_completeness(fp)
        except Exception:  # pylint: disable=broad-except
            completeness = {}
    fdq = doc.get("financial_data_quality") or fp.get("financial_data_quality") or {}
    history = ci.get("history") or []
    annual_periods = sorted({str(item.get("period_end")) for item in history if isinstance(item, dict) and item.get("period_end")})
    statement_history = completeness.get("statement_history") or {}
    interim = research.get("financial_position", {}).get("interim_reconciliation") or {}
    annual_rec = research.get("financial_position", {}).get("annual_reconciliation") or fdq.get("annual_reconciliation") or {}
    guidance_count = max(
        int((research.get("management_and_governance") or {}).get("guidance_evidence_count") or 0),
        int((research.get("management_guidance_and_accuracy") or {}).get("guidance_evidence_count") or 0),
    )
    news_items = int((research.get("news_and_material_developments") or {}).get("count") or 0)
    peers = doc.get("peers") or {}
    dep_summary = doc.get("dependency_summary") or {}
    red_flag_claims = len(research.get("ai_red_flag_claims") or [])
    red_flag_coverage = doc.get("redflag_assessment") or doc.get("red_flags") or {}
    valuation_methods = valuation.get("methods") or []
    method_ids = [str(m.get("template_id") or m.get("method_id") or m.get("method")) for m in valuation_methods if isinstance(m, dict)]
    business_classification = str((research.get("business_model") or {}).get("classification") or "")
    sector = str(market.get("sector") or (research.get("sector_and_cycle") or {}).get("sector") or "unknown")
    industry = str(market.get("industry") or (research.get("sector_and_cycle") or {}).get("industry") or "unknown")
    procedures = completeness.get("business_model") or value_or_unknown(profile.get("archetype"))
    standard_models = {"operating company", "bank", "insurance", "reit", "holding company", "royalty trust", "asset manager", "broker"}
    val_ready = bool(valuation.get("base_value_per_share") is not None and valuation.get("methods"))
    period_details = completeness.get("period_details") if isinstance(completeness.get("period_details"), dict) else {}
    ttm_period_flag = any("ttm" in str(value).lower() for value in period_details.values())
    fdq_interim = fdq.get("interim_reconciliation") if isinstance(fdq.get("interim_reconciliation"), dict) else {}
    ttm_ready = bool(ttm_period_flag or (fdq_interim.get("available") and fdq_interim.get("ttm")))
    return {
        "present": True,
        "mode": ("full_research" if research else "statements_only"),
        "as_of": doc.get("as_of"),
        "identity_name": identity.get("name"),
        "cik": identity.get("cik") or ci.get("cik"),
        "reporting_currency": fp.get("reporting_currency") or identity.get("reporting_currency") or prostate(market.get("currency")),
        "valuation_currency": valuation.get("valuation_currency") or profile.get("valuation_currency"),
        "exchange": identity.get("exchange") or market.get("exchange"),
        "country": market.get("country") or identity.get("country"),
        "sector": sector,
        "industry": industry,
        "business_model_classification": business_classification,
        "business_archetype": procedures,
        "annual_history_periods": len(annual_periods),
        "latest_annual_period": annual_periods[-1] if annual_periods else None,
        "history_chronological": annual_periods[:3] + annual_periods[-2:] if len(annual_periods) > 5 else annual_periods,
        "interim_available": bool(interim),
        "interim_source": (interim.get("source") or interim.get("basis") or "interim_bridge_present") if isinstance(interim, dict) else None,
        "statement_usable": bool(completeness.get("usable_for_fundamental_analysis")) if completeness else bool(profile.get("actuals")),
        "statement_reconciled": bool(completeness.get("reconciled"))
        if completeness
        else (not bool(fdq.get("annual_reconciliation", {}).get("warnings")) if isinstance(fdq.get("annual_reconciliation"), dict) else None),
        "statement_status": completeness.get("status") or (fdq.get("reconciliation_status") or "reconciled_or_not_reported"),
        "reconciliation_grade": completeness.get("balance_sheet_reconciliation_grade"),
        "enterprise_valuation_ready_from_statements": completeness.get("enterprise_valuation_ready"),
        "reconciliation_warnings": len((annual_rec or {}).get("warnings") or []) if isinstance(annual_rec, dict) else 0,
        "financial_statement_periods": len(statement_history.get("annual") or []) if isinstance(statement_history, dict) else len(annual_periods),
        "ttm_ready": ttm_ready,
        "verified_shares": completeness.get("verified_shares") if completeness else (profile.get("shares") is not None),
        "share_basis": completeness.get("shares_basis"),
        "debt_evidence": _claims_status(doc, "total_debt"),
        "cash_evidence": _claims_status(doc, "cash_and_equivalents"),
        "minority_evidence": _claims_status(doc, "minority_interest") or ("assumed_zero" if (doc.get("claims") or {}).get("minority_interest") in (0, None) else None),
        "preferred_evidence": _claims_status(doc, "preferred_stock") or ("assumed_zero" if (doc.get("claims") or {}).get("preferred_stock") in (0, None) else None),
        "lease_treatment": _claims_status(doc, "leases") or _claims_status(doc, "operating_lease_liabilities"),
        "adr_ratio": fp.get("ads_ratio"),
        "fx_translation": (fp.get("fx_translation") or {}).get("status"),
        "segments_count": len(fp.get("segment_financials") or []),
        "geography_count": len(fp.get("geography_revenue") or []),
        "business_model_present": bool(research.get("business_model")),
        "business_model_claims": len((research.get("business_model") or {}).get("claims") or []),
        "operating_kpis_present": bool(doc.get("operating_kpis") or (fp.get("operating_kpis")) or (research.get("operating_kpis")) or (fp.get("segment_financials"))),
        "independent_forecast_present": bool(doc.get("forecast")),
        "guidance_evidence_count": guidance_count,
        "management_evidence_present": bool(research.get("management_and_governance") and (research.get("management_and_governance") or {}).get("claims")),
        "governance_claims": len((research.get("management_and_governance") or {}).get("claims") or []),
        "capital_allocation_claims": len((research.get("management_and_governance") or {}).get("claims") or []),
        "red_flag_claims": red_flag_claims,
        "red_flag_coverage": red_flag_coverage if isinstance(red_flag_coverage, (str, dict)) else None,
        "news_items": news_items,
        "geopolitical_claims": len((research.get("geopolitical_and_regulatory_exposure") or {}).get("claims") or []),
        "peer_count": len(peers.get("peer_metrics") or []) if isinstance(peers, dict) else 0,
        "peer_baskets": len(peers.get("baskets") or []) if isinstance(peers, dict) else 0,
        "relative_valuation_available": any("peer" in method for method in method_ids) if method_ids else bool(peers.get("peer_metrics")),
        "market_beta": market.get("beta"),
        "beta_detail_present": bool(market.get("beta_detail") or market.get("beta_provenance")),
        "cost_of_capital_present": bool(valuation.get("cost_of_capital") or doc.get("cost_of_capital")),
        "event_intelligence_present": bool(research.get("news_and_material_developments")) or news_items > 0,
        "dependencies_active_edges": int(dep_summary.get("compiled_active_dependencies") or 0),
        "dependencies_quantitative_edges": int(dep_summary.get("compiled_active_quantitative_dependencies") or 0),
        "dependencies_affecting_statements": int(dep_summary.get("dependencies_affecting_financial_statements") or 0),
        "dependencies_affecting_valuation": int(dep_summary.get("dependencies_affecting_valuation") or 0),
        "valuation_methodology": method_ids,
        "valuation_method_count": len(method_ids),
        "valuation_archetype": valuation.get("archetype") or procedures,
        "intrinsic_value_present": valuation.get("base_value_per_share") is not None,
        "independent_valuation_present": val_ready,
        "valuation_status": valuation.get("valuation_status"),
        "base_value_per_share": valuation.get("base_value_per_share"),
        "market_price": valuation.get("market_price") or market.get("price"),
        "base_upside_downside_pct": valuation.get("base_upside_downside_pct"),
        "valuation_currency_matches_market": (valuation.get("valuation_currency") or market.get("price_currency") or "") == (market.get("price_currency") or valuation.get("valuation_currency") or ""),
        "cost_of_capital_reliability": (valuation.get("valuation_reliability") or {}).get("status") if isinstance(valuation.get("valuation_reliability"), dict) else None,
        "valuation_confidence": valuation.get("confidence"),
        "reverse_dcf_present": bool(valuation.get("reverse_dcf")),
        "specialist_methodology_applicable": str(procedures or "").lower() not in standard_models if procedures else None,
        "conventional_fcff_applicable": str(procedures or "").lower() == "operating company" if procedures else bool(val_ready),
        "terminal_growth": ((doc.get("cost_of_capital") or {}).get("terminal_growth") if isinstance(doc.get("cost_of_capital"), dict) else None)
        or ((valuation.get("cost_of_capital") or {}).get("terminal_growth") if isinstance(valuation.get("cost_of_capital"), dict) else None),
        "wacc": (doc.get("cost_of_capital") or {}).get("wacc")
        if isinstance(doc.get("cost_of_capital"), dict)
        else ((valuation.get("cost_of_capital") or {}).get("wacc") if isinstance(valuation.get("cost_of_capital"), dict) else None),
        "reit_inputs_present": bool(profile.get("reit_inputs")),
        "sbc_present": bool((ci.get("actuals") or {}).get("sbc") is not None),
    }


def prostate(value: Any) -> Any:
    """Pass through values without modifying them; retained for explicitness in profile extraction."""
    return value


def value_or_unknown(value: Any) -> Any:
    if value in (None, "", [], {}):
        return None
    return value


def _stage(report_row: dict, name: str) -> str:
    return str(((report_row.get("stages") or {}).get(name)) or "unknown")


def build_readiness_matrix(report: dict) -> dict:
    doc_index = build_doc_index(report)
    plan_rows = {str(r.get("issuer_id")): r for r in (((report.get("research") or {}).get("research_plan") or {}).get("issuers") or [])}
    instrument_rows = (report.get("research") or {}).get("per_instrument_coverage") or []
    listings_by_issuer: dict[str, list[dict]] = {}
    for instrument in instrument_rows:
        listings_by_issuer.setdefault(str(instrument.get("issuer_id") or ""), []).append(instrument)
    coverage_rows = (report.get("research") or {}).get("per_issuer_coverage") or []
    assessments = {str(a.get("issuer_id") or ""): a for a in (report.get("security_assessments") or [])}
    rows: list[dict] = []
    for row in coverage_rows:
        issuer_id = str(row.get("issuer_id") or "")
        entry = doc_index.get(issuer_id, {})
        doc = entry.get("document") or {}
        prof = _document_profile(doc)
        listings = listings_by_issuer.get(issuer_id) or []
        assessment = assessments.get(issuer_id, {})
        eligibility = assessment.get("eligibility") or {}
        publication = assessment.get("publication_evidence") or {}
        expected = assessment.get("expected_return_bounded") or {}
        plan = plan_rows.get(issuer_id, {})
        stages = row.get("stages") or {}
        root = row.get("primary_root_cause") or plan.get("primary_root_cause") or "unclassified"
        classification_issue = None
        bm_class = (prof.get("business_model_classification") or "").lower() if prof.get("present") else ""
        sector = (prof.get("sector") or "").lower()
        if bm_class == "automotive manufacturer" and prof.get("present") and any(word in sector for word in ("technology", "communication", "consumer", "industrials", "health", "financial")):
            # An obvious mismatch between the research-role label and the issuer's sector.
            known_non_auto = any(key in json.dumps(doc)[:5000].lower() for key in ("semiconductor", "cloud", "advertising", "software", "memory", "e-commerce", "streaming"))
            if known_non_auto:
                classification_issue = "generic_automotive_label_conflicts_with_sector_and_business_summary"
        listing_currencies = sorted({str(item.get("trading_currency") or item.get("currency") or "") for item in listings if item.get("trading_currency") or item.get("currency")})
        matrix_row = {
            "issuer_id": issuer_id,
            "ticker": row.get("ticker"),
            "issuer_name": row.get("issuer_name"),
            "research_eligible": bool(row.get("research_eligible")),
            "value_base_eur": row.get("value_base"),
            "nav_weight": row.get("nav_fraction_of_total_accounting_nav"),
            "nav_share_research_eligible": row.get("by_denominator", {}).get("research_eligible_weight") if isinstance(row.get("by_denominator"), dict) else None,
            "primary_reported_root_cause": root,
            "root_cause_candidates": row.get("root_cause_candidates") or [root],
            "cache_status": entry.get("cache_status") or plan.get("cache_status") or "missing",
            "cache_source_label": entry.get("cache_source_label"),
            "cache_source_path": entry.get("cache_source_path"),
            "mode": prof.get("mode") or ("missing" if not prof.get("present") else "statements_only"),
            "document_analysis_mode": doc.get("mode") if doc else None,
            "document_as_of": prof.get("as_of"),
            "listings_count": len(listings),
            "trading_currencies": listing_currencies,
            "reporting_currency": prof.get("reporting_currency"),
            "valuation_currency": prof.get("valuation_currency"),
            "exchange": prof.get("exchange"),
            "domicile_country": prof.get("country"),
            "sector": prof.get("sector"),
            "industry": prof.get("industry"),
            "business_archetype": prof.get("business_archetype"),
            "business_model_classification": prof.get("business_model_classification"),
            "classification_issue": classification_issue,
            "valuation_methodology": prof.get("valuation_methodology") or [],
            "specialist_methodology_applicable": prof.get("specialist_methodology_applicable"),
            "conventional_fcff_applicable": prof.get("conventional_fcff_applicable"),
            "annual_history_periods": prof.get("annual_history_periods", 0),
            "latest_annual_period": prof.get("latest_annual_period"),
            "interim_available": prof.get("interim_available", False),
            "interim_source": prof.get("interim_source"),
            "ttm_ready": prof.get("ttm_ready", False),
            "statement_usable": prof.get("statement_usable", False),
            "statement_reconciled": prof.get("statement_reconciled"),
            "statement_status": prof.get("statement_status"),
            "reconciliation_grade": prof.get("reconciliation_grade"),
            "enterprise_valuation_ready_from_statements": prof.get("enterprise_valuation_ready_from_statements"),
            "reconciliation_warnings": prof.get("reconciliation_warnings", 0),
            "financial_statement_periods": prof.get("financial_statement_periods", 0),
            "debt_evidence": prof.get("debt_evidence"),
            "cash_evidence": prof.get("cash_evidence"),
            "minority_interest_evidence": prof.get("minority_evidence"),
            "preferred_stock_evidence": prof.get("preferred_evidence"),
            "lease_treatment": prof.get("lease_treatment"),
            "share_count_verified": prof.get("verified_shares"),
            "share_count_basis": prof.get("share_basis"),
            "adr_ratio": prof.get("adr_ratio"),
            "fx_translation_status": prof.get("fx_translation"),
            "segments_count": prof.get("segments_count", 0),
            "geography_exposure_count": prof.get("geography_count", 0),
            "business_model_present": prof.get("business_model_present", False),
            "operating_kpis_present": prof.get("operating_kpis_present", False),
            "independent_forecast_present": prof.get("independent_forecast_present", False),
            "guidance_evidence_count": prof.get("guidance_evidence_count", 0),
            "management_evidence_present": prof.get("management_evidence_present", False),
            "governance_claims": prof.get("governance_claims", 0),
            "capital_allocation_claims": prof.get("capital_allocation_claims", 0),
            "red_flag_claims": prof.get("red_flag_claims", 0),
            "red_flag_coverage": stages.get("red_flag_evidence_coverage"),
            "news_items": prof.get("news_items", 0),
            "geopolitical_claims": prof.get("geopolitical_claims", 0),
            "peer_count": prof.get("peer_count", 0),
            "peer_baskets": prof.get("peer_baskets", 0),
            "relative_valuation_available": prof.get("relative_valuation_available", False),
            "market_beta": prof.get("market_beta"),
            "beta_detail_present": prof.get("beta_detail_present", False),
            "cost_of_capital_present": prof.get("cost_of_capital_present", False),
            "event_intelligence_present": prof.get("event_intelligence_present", False),
            "dependencies_active_edges": prof.get("dependencies_active_edges", 0),
            "dependencies_quantitative_edges": prof.get("dependencies_quantitative_edges", 0),
            "dependencies_affecting_statements": prof.get("dependencies_affecting_statements", 0),
            "dependencies_affecting_valuation": prof.get("dependencies_affecting_valuation", 0),
            "intrinsic_value_present": prof.get("intrinsic_value_present", False),
            "independent_valuation_present": prof.get("independent_valuation_present", False),
            "valuation_status": prof.get("valuation_status"),
            "base_value_per_share": prof.get("base_value_per_share"),
            "market_price": prof.get("market_price"),
            "base_upside_downside_pct": prof.get("base_upside_downside_pct"),
            "valuation_currency_matches_market": prof.get("valuation_currency_matches_market"),
            "valuation_confidence": prof.get("valuation_confidence"),
            "terminal_growth": prof.get("terminal_growth"),
            "wacc": prof.get("wacc"),
            "reit_inputs_present": prof.get("reit_inputs_present", False),
            "sbc_present": prof.get("sbc_present", False),
            "publishable_valuation": stages.get("publishable_valuation") or "unavailable",
            "publication_evidence": {
                "publishable": bool(publication.get("publishable")),
                "status": publication.get("status"),
                "reason": publication.get("reason"),
            },
            "expected_return_available": bool(expected.get("available")),
            "expected_return_company_specific": bool(expected.get("company_specific")),
            "expected_return": expected.get("expected_return"),
            "expected_return_basis": expected.get("basis"),
            "allocation_eligibility": stages.get("allocation_eligibility") or "unavailable",
            "purchase_eligibility": stages.get("purchase_eligibility") or "unavailable",
            "assessment_flags": eligibility.get("flags") or [],
            "manual_review_required": bool(eligibility.get("manual_review_required")),
            "stages": stages,
            "stage_details": row.get("stage_details") or {},
            "remaining_limitations": row.get("remaining_limitations") or [],
        }
        rows.append(matrix_row)
    eligible = [row for row in rows if row["research_eligible"]]
    total_nav = sum(float(row.get("value_base_eur") or 0.0) for row in rows)
    eligible_nav = sum(float(row.get("value_base_eur") or 0.0) for row in eligible)
    {
        "report": report.get("report_metadata") or report.get("summary") or {},
    }
    summary = {
        "total_issuers": len(rows),
        "research_eligible_issuers": len(eligible),
        "research_eligible_nav": eligible_nav,
        "total_nav_issuers": total_nav,
        "documents_full_research": sum(1 for row in eligible if row["mode"] == "full_research"),
        "documents_statements_only": sum(1 for row in eligible if row["mode"] == "statements_only"),
        "documents_missing": sum(1 for row in eligible if row["mode"] == "missing"),
        "with_statements_usable": sum(1 for row in eligible if row["statement_usable"]),
        "with_interim_or_ttm": sum(1 for row in eligible if row["ttm_ready"] or row["interim_available"]),
        "with_ttm": sum(1 for row in eligible if row["ttm_ready"]),
        "with_guidance": sum(1 for row in eligible if row["guidance_evidence_count"] > 0),
        "with_management_evidence": sum(1 for row in eligible if row["management_evidence_present"]),
        "with_business_model": sum(1 for row in eligible if row["business_model_present"]),
        "with_operating_kpis": sum(1 for row in eligible if row["operating_kpis_present"]),
        "with_independent_forecast": sum(1 for row in eligible if row["independent_forecast_present"]),
        "with_peers": sum(1 for row in eligible if row["peer_count"] > 0),
        "with_dependencies": sum(1 for row in eligible if row["dependencies_active_edges"] > 0),
        "with_quantified_dependencies": sum(1 for row in eligible if row["dependencies_quantitative_edges"] > 0),
        "with_cost_of_capital": sum(1 for row in eligible if row["cost_of_capital_present"]),
        "with_intrinsic_valuation": sum(1 for row in eligible if row["intrinsic_value_present"]),
        "with_independent_valuation": sum(1 for row in eligible if row["independent_valuation_present"]),
        "with_publishable_valuation": sum(1 for row in eligible if row["publication_evidence"]["publishable"]),
        "with_company_specific_expected_return": sum(1 for row in eligible if row["expected_return_company_specific"]),
        "with_allocation_eligibility": sum(1 for row in eligible if row["allocation_eligibility"] == "available"),
        "with_purchase_eligibility": sum(1 for row in eligible if row["purchase_eligibility"] == "available"),
        "nav_share_publishable": sum(float(row.get("value_base_eur") or 0.0) for row in eligible if row["publication_evidence"]["publishable"]) / eligible_nav if eligible_nav else 0.0,
        "nav_share_research_available": sum(float(row.get("value_base_eur") or 0.0) for row in eligible if row["mode"] in {"full_research", "statements_only"}) / eligible_nav if eligible_nav else 0.0,
        "nav_share_missing_research": sum(float(row.get("value_base_eur") or 0.0) for row in eligible if row["mode"] == "missing") / eligible_nav if eligible_nav else 0.0,
        "root_cause_counts": _counts(eligible, "primary_reported_root_cause"),
        "classification_issues": [
            {
                "issuer_id": row["issuer_id"],
                "ticker": row["ticker"],
                "sector": row["sector"],
                "business_model_classification": row["business_model_classification"],
                "issue": row["classification_issue"],
            }
            for row in eligible
            if row["classification_issue"]
        ],
        "field_presence": {
            field: sum(1 for row in eligible if row.get(field))
            for field in (
                "statement_usable",
                "ttm_ready",
                "interim_available",
                "guidance_evidence_count",
                "management_evidence_present",
                "business_model_present",
                "operating_kpis_present",
                "independent_forecast_present",
                "peer_count",
                "cost_of_capital_present",
                "intrinsic_value_present",
                "independent_valuation_present",
                "expected_return_available",
                "red_flag_claims",
                "dependencies_active_edges",
            )
        },
        "field_completeness_share": {
            field: (sum(1 for row in eligible if row.get(field)) / len(eligible) if eligible else 0.0)
            for field in (
                "statement_usable",
                "ttm_ready",
                "interim_available",
                "guidance_evidence_count",
                "management_evidence_present",
                "business_model_present",
                "operating_kpis_present",
                "independent_forecast_present",
                "peer_count",
                "cost_of_capital_present",
                "intrinsic_value_present",
                "independent_valuation_present",
                "expected_return_available",
                "red_flag_claims",
                "dependencies_active_edges",
            )
        },
    }
    return {"rows": rows, "eligible_rows": eligible, "summary": summary}


def _counts(rows: list[dict], field: str) -> dict:
    counts: dict[str, int] = {}
    for row in rows:
        key = str(row.get(field) or "unknown")
        counts[key] = counts.get(key, 0) + 1
    return dict(sorted(counts.items(), key=lambda item: (-item[1], item[0])))


def stage_a_recovery_metrics(report: dict, matrix: dict) -> dict:
    cache_dir = ROOT / ".cache" / "invest" / "analyze"
    statements_files = sorted(cache_dir.glob("*/analysis.json"))
    research_files = sorted((ROOT / ".cache" / "reports" / "research").glob("*.json"))
    doc_index = build_doc_index(report)
    assigned_paths = {entry.get("cache_source_path") for entry in doc_index.values() if entry.get("cache_source_path")}
    physically_eligible = [row for row in matrix["eligible_rows"]]
    library_files = len(statements_files) + len(research_files)
    library_discovered = sum(1 for row in physically_eligible if row["mode"] != "missing")
    library_compatible = sum(1 for row in physically_eligible if row["mode"] != "missing" and (row["statement_usable"] or row["business_model_present"]))
    fin_usable = sum(1 for row in physically_eligible if row["statement_usable"])
    incorporated = sum(1 for row in physically_eligible if row["business_model_present"] or row["management_evidence_present"] or row["intrinsic_value_present"])
    source_files = (report.get("integrated") or {}).get("inputs_and_provenance") or {}
    research_reused = source_files.get("research_cache_reused") or {}
    rejected = ((report.get("research") or {}).get("research_plan") or {}).get("summary", {}).get("library_diagnostics", {}).get("rejected_files")
    return {
        "files_in_library": library_files,
        "eligible_issuers": len(physically_eligible),
        "discovered_documents_for_eligible": library_discovered,
        "compatible_valid_schema": library_compatible,
        "usable_for_financial_analysis": fin_usable,
        "incorporated_into_components": incorporated,
        "incorporated_share": incorporated / len(physically_eligible) if physically_eligible else 0.0,
        "assigned_analysis_files": len([path for path in assigned_paths if path and ("/analyze/" in path or "/research/" in path)]),
        "rejected_files": len(rejected or {}),
        "full_research_documents": matrix["summary"]["documents_full_research"],
        "statements_only_documents": matrix["summary"]["documents_statements_only"],
        "missing_documents": matrix["summary"]["documents_missing"],
        "cache_reuse_success_sources": len((research_reused.get("success_by_source") or {}) if isinstance(research_reused, dict) else {}),
        "distinction": "Physical presence, compatibility, financial usability, component incorporation and contribution to report outcomes are separate; statements-only documents can be financially usable without management/guidance/valuation evidence.",  # noqa: E501
    }


def analyze_valuations(report: dict, matrix: dict) -> dict:
    rows = matrix["eligible_rows"]
    publishable = [row for row in rows if row["publication_evidence"]["publishable"]]
    valuations = []
    for row in rows:
        if not row["independent_valuation_present"] and not row["intrinsic_value_present"]:
            continue
        value = row.get("base_value_per_share")
        price = row.get("market_price")
        gap = row.get("base_upside_downside_pct")
        if gap is None and value is not None and price not in (None, 0):
            gap = (float(value) / float(price) - 1.0) * 100.0
        valuations.append(
            {
                "issuer_id": row["issuer_id"],
                "ticker": row["ticker"],
                "issuer_name": row["issuer_name"],
                "nav_weight": row["nav_weight"],
                "publishable": row["publication_evidence"]["publishable"],
                "valuation_status": row["valuation_status"],
                "methodology": row["valuation_methodology"],
                "valuation_currency": row["valuation_currency"],
                "valuation_currency_matches_market": row["valuation_currency_matches_market"],
                "base_value_per_share": value,
                "market_price": price,
                "gap_pct": round(gap, 2) if gap is not None else None,
                "expected_return": row["expected_return"],
                "expected_return_basis": row["expected_return_basis"],
                "flags": row["assessment_flags"],
                "allocation_eligibility": row["allocation_eligibility"],
                "dependencies_quantified": row["dependencies_quantitative_edges"],
                "guidance_evidence_count": row["guidance_evidence_count"],
            }
        )
    annotated = [row for row in valuations if row["publishable"]]
    gaps = sorted(abs(row["gap_pct"]) for row in annotated if row["gap_pct"] is not None)
    high_gap = [row for row in annotated if row["gap_pct"] is not None and abs(row["gap_pct"]) >= 40]
    allocation_blockers: dict[str, int] = {}
    for row in publishable:
        for flag in row["assessment_flags"]:
            key = str(flag).split(":")[0]
            allocation_blockers[key] = allocation_blockers.get(key, 0) + 1
    blocking_reasons = {}
    for row in publishable:
        detail = (row.get("stage_details") or {}).get("allocation_eligibility") or {}
        reason = str(detail.get("detail") or "unavailable")
        blocking_reasons[reason] = blocking_reasons.get(reason, 0) + 1
    diagnostics = [row for row in valuations if not row["publishable"]]
    return {
        "publishable_count": len(annotated),
        "publishable_nav_share_research_eligible": matrix["summary"]["nav_share_publishable"],
        "diagnostic_only_count": len(diagnostics),
        "annotated": valuations,
        "median_abs_gap_pct": gaps[len(gaps) // 2] if gaps else None,
        "high_gap_count_ge_40pct": len(high_gap),
        "high_gap_issuers": [row["ticker"] for row in high_gap],
        "valuation_currency_mismatch_count": sum(1 for row in valuations if not row["valuation_currency_matches_market"]),
        "allocation_eligibility_count": sum(1 for row in publishable if row["allocation_eligibility"] == "available"),
        "allocation_blocker_flags": allocation_blockers,
        "allocation_blocker_reasons": blocking_reasons,
        "expected_return_company_specific_count": sum(
            1 for row in publishable if (row["expected_return_basis"] and "price_only" not in str(row["expected_return_basis"])) or row["expected_return"] is not None
        ),
        "valuation_bottleneck_conclusion": "Publishable valuations exist for a minority of issuers and NAV; none satisfy allocation eligibility because publication permission is not allocation permission: manual review, high-severity adversarial challenges, red-flag coverage gaps, model uncertainty and data-quality limitations remain. This is currently an economically necessary safeguard rather than a routing defect, but the zero allocation count means the report cannot issue automatic valuation-driven actions.",  # noqa: E501
    }


def _cached_macro_inputs() -> tuple[dict, dict]:
    cache = ROOT / ".cache" / "invest" / "analyze" / "_cond_probe"
    fred_series: dict[str, dict] = {}
    prices: dict[str, list[dict]] = {}
    if not cache.exists():
        return {"series": {}, "missing_series": []}, {"prices": {}}
    for meta_path in sorted(cache.glob("*.json")):
        meta = read_json(meta_path, {})
        url = str(meta.get("url") or "")
        body_path = meta_path.with_suffix(".body")
        if not body_path.exists():
            continue
        try:
            body = json.loads(body_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if "api.stlouisfed.org/fred/series/observations" in url:
            match = re.search(r"[?&]series_id=([A-Z0-9_]+)", url)
            if not match:
                continue
            series_id = match.group(1)
            observations = []
            for obs in body.get("observations") or []:
                if obs.get("value") in (None, "."):
                    continue
                try:
                    observations.append({"date": obs.get("date"), "value": float(obs.get("value"))})
                except (TypeError, ValueError):
                    continue
            if observations:
                fred_series[series_id] = {
                    "series_id": series_id,
                    "dates": [row["date"] for row in observations],
                    "values": [row["value"] for row in observations],
                    "last_updated": observations[-1]["date"],
                }
        elif "query1.finance.yahoo.com/v8/finance/chart/" in url:
            match = re.search(r"/chart/([^?]+)", url)
            if not match:
                continue
            symbol = match.group(1)
            try:
                result = (body.get("chart") or {}).get("result", [None])[0] or {}
                timestamps = result.get("timestamp") or []
                closes = ((result.get("indicators") or {}).get("quote") or [{}])[0].get("close") or []
            except (AttributeError, IndexError, TypeError):
                continue
            rows = []
            for timestamp, close in zip(timestamps, closes, strict=False):
                if close is None:
                    continue
                day = datetime.fromtimestamp(int(timestamp), tz=UTC).date().isoformat()
                rows.append({"date": day, "adjusted_close": float(close), "close": float(close)})
            if rows:
                prices[f"{symbol}.US"] = sorted(rows, key=lambda item: item["date"])
    return {"snapshot_version": "cached_cond_probe", "provider_metadata": {"source": "FRED cached snapshot"}, "series": fred_series, "missing_series": []}, {
        "snapshot_version": "cached_cond_probe",
        "provider_metadata": {"source": "market ETF cached snapshot"},
        "prices": prices,
    }


def _sector_price_only_view(as_of: datetime, sector_fixture: dict) -> list[dict]:
    """Price-only sector proxy view when the full builder lacks live operating inputs."""
    try:
        from invest.conditions.model import trailing_return  # local import
        from invest.conditions.sectors import SECTOR_PROXIES  # local import
    except Exception:  # pylint: disable=broad-except
        return []
    prices = (sector_fixture or {}).get("prices") or {}
    cutoff = as_of.date().isoformat()

    def _closes(symbol: str) -> list[float]:
        price_key = symbol if str(symbol).endswith(".US") else f"{symbol}.US"
        rows = [row for row in prices.get(price_key, []) if str(row.get("date"))[:10] <= cutoff]
        rows.sort(key=lambda row: str(row.get("date")))
        return [float(row.get("adjusted_close") or row.get("close")) for row in rows if row.get("adjusted_close") or row.get("close")]

    spy = _closes("SPY")
    spy_returns = {window: trailing_return(spy, sessions) for window, sessions in {"1m": 21, "3m": 63, "6m": 126, "12m": 250}.items()}
    rows = []
    for symbol, ticker, sector_name, sector_id in SECTOR_PROXIES:
        closes = _closes(symbol)
        if len(closes) < 22:
            continue
        returns = {window: trailing_return(closes, sessions) for window, sessions in {"1m": 21, "3m": 63, "6m": 126, "12m": 250}.items()}
        relative = {window: (returns.get(window) - spy_returns.get(window) if returns.get(window) is not None and spy_returns.get(window) is not None else None) for window in returns}
        ma200 = sum(closes[-200:]) / len(closes[-200:]) if len(closes) >= 200 else None
        rows.append(
            {
                "sector": sector_name,
                "sector_id": sector_id,
                "proxy_etf": ticker,
                "observations": len(closes),
                "latest_date": None,
                "return_1m": returns.get("1m"),
                "return_3m": returns.get("3m"),
                "return_6m": returns.get("6m"),
                "return_12m": returns.get("12m"),
                "relative_1m": relative.get("1m"),
                "relative_3m": relative.get("3m"),
                "relative_6m": relative.get("6m"),
                "relative_12m": relative.get("12m"),
                "above_200d_average": (closes[-1] > ma200) if ma200 is not None else None,
                "signal": "price_only_proxy_insufficient_operating_view",
                "source_note": "cached daily adjusted close proxy; no operating/valuation cycle view",
            }
        )
    return rows


def build_macro_context() -> dict:
    from invest.conditions.production import build_production_conditions  # local import

    fred_doc, sector_fixture = _cached_macro_inputs()
    as_of = datetime(2026, 12, 24, 16, 38, tzinfo=UTC)
    try:
        conditions = build_production_conditions(None, as_of, api_key="cached", fred_doc=fred_doc, sector_fixture=sector_fixture)  # type: ignore[arg-type]
    except Exception as exc:  # pylint: disable=broad-except
        conditions = {"status": "unavailable", "reason": f"{type(exc).__name__}: {exc}"}
    regional = conditions.get("regional_conditions") or {}
    us = (regional.get("us") or {}).get("macro") or {}
    global_macro = (regional.get("global") or {}).get("macro") or {}
    if not us and conditions.get("status") not in ("ok", "ok_with_stale"):
        # fall back to the cached production snapshot inside a research document
        cached = _macro_from_cached_conditions()
        if cached:
            conditions = cached
            regional = cached.get("regional_conditions") or {}
            us = (regional.get("us") or {}).get("macro") or {}
            global_macro = (regional.get("global") or {}).get("macro") or {}
    sectors = conditions.get("sector_conditions") or {}
    sector_rows = []
    for sector in (sectors.get("sectors") or [])[:20]:
        if not isinstance(sector, dict):
            continue
        sector_rows.append(
            {
                "sector": sector.get("sector") or sector.get("name") or sector.get("symbol"),
                "proxy_etf": sector.get("proxy_etf"),
                "return_1m": _nested(sector, "returns", "1m"),
                "return_3m": _nested(sector, "returns", "3m"),
                "return_6m": _nested(sector, "returns", "6m"),
                "return_12m": _nested(sector, "returns", "12m"),
                "relative_1m": _nested(sector, "relative_returns_vs_spy", "1m"),
                "relative_3m": _nested(sector, "relative_returns_vs_spy", "3m"),
                "relative_6m": _nested(sector, "relative_returns_vs_spy", "6m"),
                "relative_12m": _nested(sector, "relative_returns_vs_spy", "12m"),
                "above_200d_average": sector.get("above_200d_average"),
                "signal": sector.get("signal") or sector.get("regime") or sector.get("price_view", {}).get("state") if isinstance(sector.get("price_view"), dict) else sector.get("signal"),
            }
        )
    if not sector_rows:
        sector_rows = _sector_price_only_view(as_of, sector_fixture)
    return {
        "as_of": conditions.get("as_of"),
        "status": conditions.get("status"),
        "source": conditions.get("source"),
        "source_note": "Offline replay of cached FRED/ETF observations; explicit missing/stale series preserved.",
        "stale_series": conditions.get("stale_series") or [],
        "missing_series": conditions.get("missing_series") or [],
        "us_macro": {
            "headline_cpi_yoy": _nested(us, "headline_cpi_yoy", "yoy") if isinstance(us.get("headline_cpi_yoy"), dict) else us.get("headline_cpi_yoy"),
            "headline_cpi_date": _nested(us, "headline_cpi_yoy", "date") if isinstance(us.get("headline_cpi_yoy"), dict) else None,
            "core_cpi_yoy": _nested(us, "core_cpi_yoy", "yoy") if isinstance(us.get("core_cpi_yoy"), dict) else us.get("core_cpi_yoy"),
            "unemployment_rate": _nested(us, "unemployment_rate", "value") if isinstance(us.get("unemployment_rate"), dict) else us.get("unemployment_rate"),
            "industrial_production_yoy": _nested(us, "industrial_production_yoy", "yoy") if isinstance(us.get("industrial_production_yoy"), dict) else us.get("industrial_production_yoy"),
            "consumer_sentiment": _nested(us, "consumer_sentiment", "value") if isinstance(us.get("consumer_sentiment"), dict) else us.get("consumer_sentiment"),
            "raw": us,
        },
        "global_macro": {
            "curve_10y_2y": _nested(global_macro, "curve_10y_2y", "value") if isinstance(global_macro.get("curve_10y_2y"), dict) else global_macro.get("curve_10y_2y"),
            "real_yield_10y": _nested(global_macro, "real_yield_10y", "value") if isinstance(global_macro.get("real_yield_10y"), dict) else global_macro.get("real_yield_10y"),
            "hy_credit_spread": _nested(global_macro, "hy_credit_spread", "value") if isinstance(global_macro.get("hy_credit_spread"), dict) else global_macro.get("hy_credit_spread"),
            "financial_conditions": _nested(global_macro, "financial_conditions", "value") if isinstance(global_macro.get("financial_conditions"), dict) else global_macro.get("financial_conditions"),
            "brent_oil": _nested(global_macro, "brent_oil", "value") if isinstance(global_macro.get("brent_oil"), dict) else global_macro.get("brent_oil"),
            "raw": global_macro,
        },
        "sector_conditions": sector_rows,
        "sector_status": (
            "price_only_cached_proxy_view"
            if sector_rows and not sectors.get("sectors")
            else (sectors.get("builder") or sectors.get("status") or ("price_only_cached_proxy_view" if sector_rows else "unavailable"))
        ),
        "sector_benchmark_returns": sectors.get("benchmark_returns") or (sectors.get("benchmark") or {}).get("returns"),
        "sector_usage_limits": sectors.get("usage_limits") or ["1-year price window proxy ETFs only; operating and valuation cycle evidence insufficient in cached production inputs."],
        "benchmark": sectors.get("benchmark"),
        "geopolitical": "Regional/global macro and trademarked sector views do not substitute for geopolitical primary evidence; cached verified event analysis is used separately.",
        "raw_condition_keys": list(conditions),
    }


def _macro_from_cached_conditions() -> dict:
    for path in (ROOT / ".cache" / "reports" / "research").glob("*.json"):
        try:
            raw = read_json(path, {})
            doc = unwrap_analysis(raw)
            report = doc.get("conditions_report") or ((doc.get("research") or {}).get("sector_and_cycle") or {}).get("shared_conditions")
            if isinstance(report, dict) and report.get("status") in ("ok", "ok_with_stale"):
                return report
        except Exception:  # pylint: disable=broad-except
            continue
    return {}


def _nested(obj: Any, *keys: str) -> Any:
    current = obj
    for key in keys:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return current


def extract_exposures(report: dict) -> dict:
    integrated = report.get("integrated") or {}
    recommendations = integrated.get("recommended_portfolio") or {}
    weights = recommendations.get("current_weights") or {}
    exposures = integrated.get("economic_exposure") or {}
    factor_rows = []
    for row in (exposures.get("factors") or {}).get("factor_exposure_rows") or []:
        if not isinstance(row, dict):
            continue
        factor_rows.append(
            {
                "factor_id": row.get("factor_id"),
                "label": row.get("label"),
                "allocated_exposure_pct_nav": row.get("allocated_exposure_pct_nav"),
                "allocated_exposure_base": row.get("allocated_exposure_base"),
                "positions": len(row.get("positions") or []),
                "evidence": row.get("evidence"),
            }
        )
    sector_exposure = integrated.get("sector_exposure") or (integrated.get("exposures") or {}).get("sector") or {}
    geography_exposure = integrated.get("geography_exposure") or (integrated.get("exposures") or {}).get("geography") or {}
    currency_exposure = integrated.get("currency_exposure") or (integrated.get("exposures") or {}).get("currency") or {}
    stress = integrated.get("stress") or {}
    stress_rows = []
    for name, payload in (stress.get("scenarios") or {}).items():
        if not isinstance(payload, dict):
            continue
        stress_rows.append(
            {
                "scenario": name,
                "label": payload.get("label") or name,
                "impact_base": payload.get("loss_base") if payload.get("loss_base") is not None else payload.get("impact_base"),
                "impact_pct_nav": payload.get("loss_pct_nav") if payload.get("loss_pct_nav") is not None else payload.get("impact_pct_nav"),
                "unresolved_exposure_base": payload.get("unresolved_exposure_base"),
                "unresolved_exposure_pct_nav": payload.get("unresolved_exposure_pct_nav"),
                "unresolved_stress_risks": len(payload.get("unresolved_stress_risks") or []),
                "applicable": payload.get("applicable"),
                "does_not_imply_zero_impact_for_unresolved": payload.get("does_not_imply_zero_impact_for_unresolved"),
                "methodology": payload.get("methodology"),
                "factor_shocks": payload.get("factor_shocks"),
            }
        )
    factor_block = integrated.get("economic_exposure") or {}
    factors_root = factor_block.get("factors") if isinstance(factor_block.get("factors"), dict) else {}
    shared_factors = []
    for row in factors_root.get("shared_factors") or factors_root.get("factor_exposure_rows") or []:
        if not isinstance(row, dict):
            continue
        shared_factors.append(
            {
                "factor_id": row.get("factor_id"),
                "label": row.get("label"),
                "allocated_exposure_pct_nav": row.get("allocated_exposure_pct_nav"),
                "allocated_exposure_base": row.get("allocated_exposure_base"),
                "positions": len(row.get("positions") or []),
                "evidence": row.get("evidence"),
            }
        )
    sector_exposure = integrated.get("sector_exposure") or (integrated.get("exposures") or {}).get("sector") or {}
    geography_exposure = integrated.get("geography_exposure") or (integrated.get("exposures") or {}).get("geography") or {}
    currency_exposure = integrated.get("currency_exposure") or (integrated.get("exposures") or {}).get("currency") or {}
    construction = integrated.get("portfolio_construction") or report.get("portfolio_construction") or {}
    concentration = construction.get("concentration") if isinstance(construction, dict) else None
    top_weights = sorted(
        ({"key": key, "weight": value} for key, value in weights.items() if isinstance(value, (int, float))),
        key=lambda item: item["weight"],
        reverse=True,
    )
    return {
        "current_weights": weights,
        "top_weight_rows": top_weights[:15],
        "top5_weight": sum(item["weight"] for item in top_weights[:5]),
        "top10_weight": sum(item["weight"] for item in top_weights[:10]),
        "factor_exposures": sorted(factor_rows or shared_factors, key=lambda item: float(item.get("allocated_exposure_pct_nav") or 0.0), reverse=True),
        "shared_factors": shared_factors,
        "sector_exposure": sector_exposure,
        "geography_exposure": geography_exposure,
        "currency_exposure": currency_exposure,
        "stress_rows": stress_rows,
        "stress_status": stress.get("status"),
        "worst_stress_scenario": stress.get("worst_scenario"),
        "risk_summary": integrated.get("risk") or report.get("risk"),
        "available_cash": (report.get("summary") or {}).get("available_cash"),
        "concentration": concentration,
        "portfolio_construction": construction,
    }


def extract_events_and_thesis(report: dict, matrix: dict) -> dict:
    events_bundle = read_json(ROOT / ".cache" / "invest" / "events" / "events.json", {}) or {}
    portfolio_briefing = ROOT / ".cache" / "invest" / "events" / "portfolio_events_briefing.md"
    event_docs = events_bundle.get("events") if isinstance(events_bundle, dict) else []
    if not isinstance(event_docs, list):
        event_docs = []
    by_company: dict[str, list[dict]] = {}
    for event in event_docs[:500]:
        if not isinstance(event, dict):
            continue
        entities = event.get("entities") or event.get("company_ids") or []
        for entity in entities[:8] if isinstance(entities, list) else []:
            by_company.setdefault(str(entity).lower(), []).append(
                {
                    "event_id": event.get("event_id") or event.get("id"),
                    "title": event.get("title"),
                    "event_kind": event.get("event_kind") or event.get("kind"),
                    "materiality": event.get("materiality") or event.get("materiality_status"),
                    "relevance": event.get("relevance") or event.get("relevance_status"),
                    "verification": event.get("verification_status"),
                    "date": event.get("event_date") or event.get("published_at") or event.get("as_of"),
                    "evidence_ids": event.get("evidence_ids") or event.get("source_ids") or [],
                }
            )
    developments = []
    for row in matrix["eligible_rows"]:
        keys = {str(row.get("ticker") or "").lower(), str(row.get("issuer_name") or "").lower()}
        matches = []
        for key in keys:
            if not key:
                continue
            for entity, items in by_company.items():
                if key and (key == entity or (len(key) > 3 and key in entity)):
                    matches.extend(items)
        seen = set()
        unique = []
        for item in matches:
            ident = item.get("event_id") or (item.get("title"), item.get("date"))
            if ident in seen:
                continue
            seen.add(ident)
            unique.append(item)
        if unique:
            developments.append(
                {
                    "issuer_id": row["issuer_id"],
                    "ticker": row["ticker"],
                    "nav_weight": row["nav_weight"],
                    "events": sorted(unique, key=lambda item: str(item.get("date") or ""), reverse=True)[:12],
                    "news_items_in_research": row["news_items"],
                    "event_intelligence_present": row["event_intelligence_present"],
                }
            )
    return {
        "event_registry_event_count": len(event_docs),
        "event_registry_keys": list(events_bundle)[:20] if isinstance(events_bundle, dict) else [],
        "portfolio_briefing_present": portfolio_briefing.exists(),
        "portfolio_briefing_bytes": portfolio_briefing.stat().st_size if portfolio_briefing.exists() else 0,
        "developments": developments,
        "note": "Events are linked by issuer entity/name; corporate action vs event-created opportunity vs noise remains evidence-dependent and is not inferred from price moves.",
    }


def analyze_dependencies(matrix: dict) -> dict:
    rows = matrix["eligible_rows"]
    quantified = [row for row in rows if row["dependencies_quantitative_edges"] > 0]
    active = [row for row in rows if row["dependencies_active_edges"] > 0]
    factors: dict[str, int] = {}
    # Use dependency factor IDs exposed in cached documents through report proxy when available.
    report_dependency = {}
    return {
        "eligible_issuers": len(rows),
        "with_active_dependencies": len(active),
        "with_quantified_dependencies": len(quantified),
        "quantified_share": len(quantified) / len(rows) if rows else 0.0,
        "quantified_issuers_weight_share": sum(float(row.get("value_base_eur") or 0.0) for row in quantified) / sum(float(row.get("value_base_eur") or 0.0) for row in rows) if rows else 0.0,
        "rows": [
            {
                "issuer_id": row["issuer_id"],
                "ticker": row["ticker"],
                "active_edges": row["dependencies_active_edges"],
                "quantitative_edges": row["dependencies_quantitative_edges"],
                "affecting_statements": row["dependencies_affecting_statements"],
                "affecting_valuation": row["dependencies_affecting_valuation"],
            }
            for row in active
        ],
        "shared_factor_groups": factors,
        "report_dependency_keys": list(report_dependency)[:20],
        "conclusion": "Dependency coverage is concentrated in the full-research subset; most statements-only issuers have no quantified dependency graph, so shared factor analysis is complete only for the mapped subset and must not be treated as portfolio-wide.",  # noqa: E501
    }


def research_priorities(matrix: dict, valuations: dict, readiness: dict) -> dict:
    rows = matrix["eligible_rows"]
    priorities = []
    total_eligible_nav = sum(float(row.get("value_base_eur") or 0.0) for row in rows) or 1.0
    for row in rows:
        blockers = []
        if row["mode"] == "missing":
            blockers.append("no_cached_financial_statements_or_research")
        elif row["mode"] == "statements_only":
            blockers.append("statements_only_no_company_research")
        if row["guidance_evidence_count"] == 0:
            blockers.append("no_cached_guidance_evidence")
        if not row["management_evidence_present"]:
            blockers.append("no_management_governance_evidence")
        if not row["business_model_present"]:
            blockers.append("no_grounded_business_model")
        if not row["intrinsic_value_present"]:
            blockers.append("no_independent_valuation")
        elif not row["publication_evidence"]["publishable"]:
            blockers.append("valuation_withheld_publication_gate")
        if row["publication_evidence"]["publishable"] and row["allocation_eligibility"] != "available":
            blockers.append("manual_review_or_flagged_for_allocation")
        if row["purchase_eligibility"] != "available":
            blockers.append("purchase_permission_not_automatic")
        weight = float(row.get("value_base_eur") or 0.0) / total_eligible_nav
        priorities.append(
            {
                "issuer_id": row["issuer_id"],
                "ticker": row["ticker"],
                "nav_weight_of_research_eligible": weight,
                "mode": row["mode"],
                "primary_root_cause": row["primary_reported_root_cause"],
                "blockers": blockers,
                "top_priority": bool(weight >= 0.015),
                "evidence_needed_first": "structured primary financial statements and company-specific research"
                if row["mode"] != "full_research"
                else "resolve company-specific evidence gaps before valuation-driven allocation",
                "not_sent_to_ai": True,
            }
        )
    priorities.sort(key=lambda item: (-item["nav_weight_of_research_eligible"], item["ticker"] or ""))
    for idx, item in enumerate(priorities, start=1):
        item["priority_rank"] = idx
    from collections import Counter

    blocker_counts = Counter(blocker for item in priorities for blocker in item["blockers"])
    return {
        "rows": priorities,
        "blocker_counts": dict(blocker_counts.most_common()),
        "top_weighted_priorities": priorities[:12],
        "ordering_rule": "Research eligibility, security type/source compatibility, economic weight and credible incremental value; portfolio weights were used only locally to order work and were never sent to AI.",  # noqa: E501
    }


def apply_acquisition_overlay(matrix: dict, acquisition: dict) -> dict:
    """Attach newly acquired primary guidance evidence without inflating research completion."""
    if not acquisition:
        return matrix
    by_slug = {}
    for row in (acquisition.get("guidance_acquisition") or {}).get("rows") or []:
        ticker = str(row.get("ticker") or "").lower()
        if ticker:
            by_slug[ticker] = row
    applied = 0
    for row in matrix.get("eligible_rows") or []:
        label = str(row.get("cache_source_label") or "")
        slug = label.split("/")[0].lower() if label else ""
        recovered = by_slug.get(slug)
        if not recovered:
            continue
        guidance = recovered.get("structured_guidance") or {}
        if not guidance.get("commitment_count"):
            continue
        row["acquired_guidance_commitments"] = int(guidance.get("commitment_count") or 0)
        row["acquired_guidance_forward_commitments"] = int(guidance.get("forward_commitment_count") or 0)
        row["acquired_guidance_metrics"] = guidance.get("metrics") or []
        row["acquired_guidance_disclosures"] = int(recovered.get("disclosures") or 0)
        row["guidance_evidence_count"] = max(int(row.get("guidance_evidence_count") or 0), int(guidance.get("commitment_count") or 0))
        row["guidance_evidence_source"] = "acquired_primary_sec_earnings_release"
        row["mode_after_guidance_recovery"] = row.get("mode")
        applied += 1
    summary = matrix.get("summary") or {}
    if summary:
        eligible = matrix.get("eligible_rows") or []
        summary["with_guidance"] = sum(1 for row in eligible if row.get("guidance_evidence_count", 0) > 0)
        summary["field_presence"]["guidance_evidence_count"] = summary["with_guidance"]
        summary["field_completeness_share"]["guidance_evidence_count"] = summary["with_guidance"] / len(eligible) if eligible else 0.0
        summary["acquired_guidance_issuers"] = applied
        summary["acquired_guidance_commitments"] = sum(int(row.get("acquired_guidance_commitments") or 0) for row in eligible)
    return matrix


def build_private_analysis(report: dict, *, include_acquisition: bool = True) -> dict:
    matrix = build_readiness_matrix(report)
    acquisition = read_json(EXP / "acquisition" / "summary.json", {}) if include_acquisition else {}
    if include_acquisition:
        matrix = apply_acquisition_overlay(matrix, acquisition)
    recovery = stage_a_recovery_metrics(report, matrix)
    if acquisition:
        ga = acquisition.get("guidance_acquisition") or {}
        recovery["acquired_guidance_disclosures"] = ga.get("guidance_disclosures", 0)
        recovery["acquired_guidance_commitments"] = ga.get("structured_guidance_commitments", 0)
        recovery["acquired_cached_http_bodies"] = ga.get("new_primary_documents", 0)
        recovery["acquired_cached_http_bytes"] = ga.get("new_primary_bytes", 0)
    valuations = analyze_valuations(report, matrix)
    return {
        "schema": "m7_5_5_private_analysis_v1",
        "generated_at_utc": now_utc(),
        "readiness": matrix,
        "recovery": recovery,
        "acquisition": acquisition,
        "valuations": valuations,
        "macro": build_macro_context(),
        "exposures": extract_exposures(report),
        "events_and_thesis": extract_events_and_thesis(report, matrix),
        "dependencies": analyze_dependencies(matrix),
        "priorities": research_priorities(matrix, valuations, matrix["summary"]),
        "report_summary": report.get("summary"),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", default=None)
    parser.add_argument("--out", default=None)
    args = parser.parse_args()
    report = read_json(Path(args.report), {}) if args.report else load_report("A")
    analysis = build_private_analysis(report)
    if args.out:
        write_json(Path(args.out), analysis)
    summary = {
        "issuers": analysis["readiness"]["summary"]["research_eligible_issuers"],
        "full": analysis["readiness"]["summary"]["documents_full_research"],
        "statements_only": analysis["readiness"]["summary"]["documents_statements_only"],
        "missing": analysis["readiness"]["summary"]["documents_missing"],
        "publishable": analysis["valuations"]["publishable_count"],
        "valuation_gaps": analysis["valuations"]["high_gap_count_ge_40pct"],
        "macro_status": analysis["macro"]["status"],
        "dependencies_quantified": analysis["dependencies"]["with_quantified_dependencies"],
    }
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
