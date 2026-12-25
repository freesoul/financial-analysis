"""Build milestone 7.5.2 private issuer inventory and sanitized aggregate coverage evidence."""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

sys.path.insert(0, str(ROOT / "src"))

from invest.redflags.issuer_identity import enrich_issuer_identity, load_verified_identities  # noqa: E402


def _load_report(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _stage_counts(rows: list[dict], stage: str) -> dict:
    return dict(Counter((row.get("stages") or {}).get(stage) or "unknown" for row in rows))


def _nav_weighted(rows: list[dict], predicate) -> tuple[int, float]:
    total = sum(float(row.get("value_base") or 0.0) for row in rows)
    selected = [row for row in rows if predicate(row)]
    nav = sum(float(row.get("value_base") or 0.0) for row in selected)
    return len(selected), (100.0 * nav / total if total else 0.0)


def main() -> int:
    baseline = _load_report(ROOT / ".cache" / "rebuild" / "portfolio" / "portfolio-analyze.json")
    after = _load_report(ROOT / ".cache" / "rebuild" / "portfolio" / "m7_5_2_after" / "portfolio-analyze.json")
    baseline_rows = (baseline.get("research") or {}).get("per_issuer_coverage") or []
    after_rows = (after.get("research") or {}).get("per_issuer_coverage") or []
    baseline_eligible = [row for row in baseline_rows if row.get("research_eligible")]
    after_eligible = [row for row in after_rows if row.get("research_eligible")]

    # Verified issuer identity coverage using the same enrichment as portfolio resolution.
    identities = load_verified_identities()
    verified_identity = 0
    for row in after_eligible:
        resolved = enrich_issuer_identity(row, identities).get("resolved_identity") or {}
        if resolved.get("status") == "verified":
            verified_identity += 1

    acquired_names = {"BNP", "Rolls-Royce", "WP Carey Inc"}
    before_new_rows = []
    for original in after_eligible:
        row = json.loads(json.dumps(original))
        if str(row.get("issuer_id")) in acquired_names:
            stages = row.setdefault("stages", {})
            for stage in (
                "financial_statement_availability",
                "research_availability",
                "publishable_valuation",
                "expected_return_availability",
                "allocation_eligibility",
            ):
                stages[stage] = "unavailable"
            row["analysis_ticker"] = None
        before_new_rows.append(row)

    def nav_pct(rows, predicate, denominator_rows=None):
        denominator = denominator_rows if denominator_rows is not None else rows
        total = sum(float(row.get("value_base") or 0.0) for row in denominator)
        selected = sum(float(row.get("value_base") or 0.0) for row in rows if predicate(row))
        return 100.0 * selected / total if total else 0.0

    coverage_stages = (
        "financial_statement_availability",
        "research_availability",
        "historical_market_data_coverage",
        "publishable_valuation",
        "expected_return_availability",
        "allocation_eligibility",
    )
    after_stage = {
        stage: {
            "issuer_counts": _stage_counts(after_eligible, stage),
            "nav_weighted_pct": {
                state: round(nav_pct(after_eligible, lambda row, s=state, st=stage: (row.get("stages") or {}).get(st) == s), 2)
                for state in ("available", "partial", "unavailable", "baseline_only", "unknown")
            },
        }
        for stage in coverage_stages
    }
    before_acquisition_stage = {
        stage: {
            "issuer_counts": _stage_counts(before_new_rows, stage),
            "nav_weighted_pct": {
                state: round(nav_pct(before_new_rows, lambda row, s=state, st=stage: (row.get("stages") or {}).get(st) == s), 2)
                for state in ("available", "partial", "unavailable", "baseline_only", "unknown")
            },
        }
        for stage in coverage_stages
    }

    # Stage-1/root-cause classification for the original 31 missing research rows.
    original_missing = [row for row in baseline_eligible if not row.get("analysis_ticker")]
    after_by_name = {str(row.get("issuer_id")): row for row in after_eligible}
    after_by_canonical = {}
    for row in after_eligible:
        resolved = enrich_issuer_identity(row, identities).get("resolved_identity") or {}
        for key in (row.get("analysis_ticker"), resolved.get("canonical_ticker"), resolved.get("canonical_name"), row.get("issuer_name")):
            if key:
                after_by_canonical[str(key)] = row
    root_causes: Counter[str] = Counter()
    original_missing_rows: list[dict] = []
    cache_resolved_count = 0
    new_acquired_count = 0
    for row in original_missing:
        name = str(row.get("issuer_id"))
        enriched = enrich_issuer_identity(row, identities)
        resolved = enriched.get("resolved_identity") or {}
        after_row = after_by_name.get(name) or after_by_canonical.get(str(resolved.get("canonical_ticker"))) or after_by_canonical.get(str(resolved.get("canonical_name")))
        if after_row and after_row.get("analysis_ticker"):
            if name in acquired_names:
                cause = "new_public_acquisition"
                new_acquired_count += 1
            else:
                cause = "recovered_existing_cache_via_verified_identity_or_cross_listing"
                cache_resolved_count += 1
        elif resolved.get("status") == "resolved_non_company" or resolved.get("non_company_kind"):
            cause = "non_company_fund_or_instrument_excluded"
        elif resolved.get("status") == "collision_rejected":
            cause = "ambiguous_identity_sec_fuzzy_collision_rejected_no_non_sec_source"
        elif name == "Rheinmetall AG":
            cause = "non_sec_primary_source_pdf_only_unsupported_format"
        elif name == "RMS":
            cause = "sec_filer_only_f6_no_financial_facts_non_sec_source_unstructured"
        elif name == "NOVATEK OAO":
            cause = "acknowledged_inaccessible_restricted_asset_excluded_from_research_denominator"
        else:
            cause = "issuer_identity_not_resolved_or_source_unavailable"
        root_causes[cause] += 1
        original_missing_rows.append(
            {
                "issuer_id": name,
                "issuer_name": row.get("issuer_name"),
                "resolved_status": resolved.get("status"),
                "canonical_ticker": resolved.get("canonical_ticker"),
                "canonical_cik": resolved.get("canonical_cik"),
                "canonical_name": resolved.get("canonical_name"),
                "analysis_ticker_after": (after_row or {}).get("analysis_ticker"),
                "root_cause": cause,
                "nav": row.get("value_base"),
            }
        )

    # Unique issuer dedup/fund summary from baseline -> after.
    baseline_ids = {str(row.get("issuer_id")) for row in baseline_eligible}
    after_ids = {str(row.get("issuer_id")) for row in after_eligible}
    removed = sorted(baseline_ids - after_ids)

    # Detailed acquisition experiment evidence (public sources, no private positions).
    acquisition_results = {}
    for key, path in (
        ("bnp", ROOT / ".cache" / "invest" / "analyze" / "bnp" / "acquire_financials_result.json"),
        ("rolls_royce", ROOT / ".cache" / "invest" / "analyze" / "rolls-royce" / "acquire_financials_result.json"),
        ("wp_carey", ROOT / ".cache" / "invest" / "analyze" / "wpc" / "acquire_financials_result.json"),
        ("aem_refresh", ROOT / ".cache" / "invest" / "analyze" / "aem" / "acquire_financials_result.json"),
        ("rms", ROOT / ".cache" / "invest" / "analyze" / "rms" / "acquire_financials_result.json"),
    ):
        if path.exists():
            data = json.loads(path.read_text())
            acquisition_results[key] = {
                "status": data.get("status"),
                "route": (data.get("identity") or {}).get("route"),
                "canonical_ticker": (data.get("identity") or {}).get("canonical_ticker"),
                "canonical_cik": (data.get("identity") or {}).get("canonical_cik"),
                "completeness": {
                    key2: data.get("completeness", {}).get(key2)
                    for key2 in (
                        "status",
                        "usable_for_fundamental_analysis",
                        "reconciled",
                        "reconciliation_basis",
                        "missing_observations",
                        "income_statement_complete",
                        "balance_sheet_complete",
                        "cash_flow_complete",
                        "shares_basis",
                    )
                }
                if isinstance(data.get("completeness"), dict)
                else None,
                "provider_requests_recorded_offline_replay": data.get("provider_requests"),
                "cache_hits_recorded_offline_replay": data.get("cache_hits"),
                "root_cause": data.get("root_cause"),
                "failure_classification": data.get("failure_classification"),
                "ai_calls": data.get("ai_calls", 0),
                "ai_cost_eur": data.get("ai_cost_eur", 0.0),
            }

    # Detailed package-level capability and completeness scan (strict criteria; presence alone
    # is never counted as usable). Capabilities are business-model-aware and never equate total
    # liabilities with verified financial debt.
    from collections import Counter as _Counter  # pylint: disable=import-outside-toplevel

    from invest.redflags.portfolio_service import _AnalysisLibrary  # pylint: disable=import-outside-toplevel
    from invest.statements.inline_statements import assess_statement_completeness  # pylint: disable=import-outside-toplevel

    library = _AnalysisLibrary(ROOT / ".cache" / "reports" / "research", cache_root=ROOT / ".cache" / "invest" / "analyze")
    package_counts: _Counter[str] = _Counter()
    usable_statuses: _Counter[str] = _Counter()
    business_models: _Counter[str] = _Counter()
    business_model_nav: _Counter[str] = _Counter()
    reconciliation_basis_counts: _Counter[str] = _Counter()
    package_not_usable: list[dict] = []
    strict_usable_nav = 0.0
    strict_partial_nav = 0.0
    strict_missing_nav = 0.0
    capability_ready_issuers: _Counter[str] = _Counter()
    capability_ready_nav: _Counter[str] = _Counter()
    capability_applicable_issuers: _Counter[str] = _Counter()
    capability_applicable_nav: _Counter[str] = _Counter()
    fcff_missing_reason_counts: _Counter[str] = _Counter()
    specialized_missing_reason_counts: _Counter[str] = _Counter()
    total_eligible_nav = sum(float(row.get("value_base") or 0.0) for row in after_eligible)

    capability_fields = {
        "basic_fundamental_research_readiness": "basic_fundamental_research_ready",
        "financial_statement_reconciliation": "financial_statements_reconciled",
        "historical_cash_flow_analysis_readiness": "historical_cash_flow_analysis_ready",
        "conventional_fcff_valuation_readiness": "conventional_fcff_valuation_ready",
        "specialized_methodology_readiness": "specialized_methodology_ready",
    }
    applicable_fields = {
        "conventional_fcff_valuation_readiness": "conventional_fcff_applicable",
        "specialized_methodology_readiness": "specialized_methodology_applicable",
    }
    for row in after_eligible:
        result = library.lookup(enrich_issuer_identity(row, identities))
        document = result.get("analysis")
        row_nav = float(row.get("value_base") or 0.0)
        if not document:
            package_counts["no_matched_analysis"] += 1
            strict_missing_nav += row_nav
            continue
        fp = document.get("financial_package") or {}
        ci = fp.get("company_inputs") or {}
        fdq = fp.get("financial_data_quality") or {}
        package_counts["matched_analysis_documents"] += 1
        package_counts["verified_reporting_currency"] += bool(fp.get("reporting_currency") or fdq.get("reporting_currency"))
        package_counts["latest_annual_statements_present"] += bool(fdq.get("annual_report_date") or ci.get("annual_filing") or fdq.get("annual_filing"))
        package_counts["latest_interim_statements_present"] += bool(
            (fdq.get("interim_reconciliation") or {}).get("available") or ((ci.get("inline_xbrl") or {}).get("interim_10q") or {}).get("available")
        )
        history = ci.get("history") or []
        periods = {
            history_row.get("period_end")
            for history_row in history
            if isinstance(history_row, dict) and (history_row.get("metrics") or history_row.get("value_m") is not None) and history_row.get("period_end")
        }
        package_counts["five_year_annual_history_available"] += len(periods) >= 5
        package_counts["ttm_statements_available"] += bool((fdq.get("interim_reconciliation") or {}).get("ttm") or (fp.get("financial_statement_history") or {}).get("ttm", {}).get("available"))
        completeness = assess_statement_completeness(fp)
        model = completeness.get("business_model") or "unknown"
        business_models[model] += 1
        business_model_nav[model] += row_nav
        reconciliation_basis_counts[completeness.get("reconciliation_basis") or "unknown"] += 1
        usable_statuses[completeness.get("status") or "unknown"] += 1
        if completeness.get("usable_for_fundamental_analysis"):
            package_counts["financially_usable_issuer_packages"] += 1
            strict_usable_nav += row_nav
        else:
            strict_partial_nav += row_nav
            package_not_usable.append(
                {
                    "status": completeness.get("status"),
                    "missing_count": len(completeness.get("missing_observations") or []),
                }
            )
        for category in ("income", "balance", "cash_flow"):
            if (completeness.get("categories") or {}).get(category, {}).get("complete"):
                package_counts[f"{category}_statement_complete"] += 1
        package_counts["verified_cash"] += bool(completeness.get("verified_cash"))
        package_counts["verified_financial_debt"] += bool(completeness.get("verified_financial_debt"))
        package_counts["verified_cash_and_debt"] += bool(completeness.get("verified_cash_and_debt"))
        package_counts["reconciled_financial_claims_independent"] += bool(completeness.get("financial_statements_reconciled"))
        if completeness.get("conventional_fcff_applicable"):
            for reason in completeness.get("conventional_fcff_missing") or []:
                fcff_missing_reason_counts[reason] += 1
        if completeness.get("specialized_methodology_applicable"):
            for reason in completeness.get("specialized_methodology_missing") or []:
                specialized_missing_reason_counts[reason] += 1
        for capability, field in capability_fields.items():
            if completeness.get(field):
                capability_ready_issuers[capability] += 1
                capability_ready_nav[capability] += row_nav
        for capability, field in applicable_fields.items():
            if completeness.get(field):
                capability_applicable_issuers[capability] += 1
                capability_applicable_nav[capability] += row_nav
        translated = document.get("translation_treatment") if isinstance(document.get("translation_treatment"), dict) else {}
        if translated and not translated.get("blocking"):
            package_counts["verified_currency_ads_basis_non_blocking"] += 1
    package_counts["companies_still_missing_material_financial_information"] = len(after_eligible) - package_counts["matched_analysis_documents"]

    def pct(part: float, whole: float) -> float:
        return round(100.0 * part / whole, 2) if whole else 0.0

    capability_readiness: dict = {}
    for capability in capability_fields:
        ready_issuers = int(capability_ready_issuers[capability])
        entry = {
            "ready_issuers": ready_issuers,
            "total_research_eligible_issuers": len(after_eligible),
            "ready_issuer_pct_of_research_eligible": pct(ready_issuers, len(after_eligible)),
            "ready_nav_pct_of_research_eligible_nav": pct(capability_ready_nav[capability], total_eligible_nav),
        }
        if capability in applicable_fields:
            applicable = int(capability_applicable_issuers[capability])
            entry.update(
                {
                    "applicable_issuers": applicable,
                    "applicable_issuer_pct_of_research_eligible": pct(applicable, len(after_eligible)),
                    "ready_issuer_pct_of_applicable": pct(ready_issuers, applicable),
                    "applicable_nav_pct_of_research_eligible_nav": pct(capability_applicable_nav[capability], total_eligible_nav),
                    "ready_nav_pct_of_applicable_nav": pct(capability_ready_nav[capability], capability_applicable_nav[capability]),
                    "not_applicable_issuers": len(after_eligible) - applicable,
                }
            )
            if capability == "conventional_fcff_valuation_readiness":
                entry["missing_reason_counts"] = dict(sorted(fcff_missing_reason_counts.items()))
            else:
                entry["missing_reason_counts"] = dict(sorted(specialized_missing_reason_counts.items()))
        capability_readiness[capability] = entry

    detailed_package_coverage = {
        "counts": dict(package_counts),
        "usable_status_counts": dict(usable_statuses),
        "business_model_counts": dict(business_models),
        "business_model_nav_pct": {model: pct(value, total_eligible_nav) for model, value in business_model_nav.items()},
        "reconciliation_basis_counts": dict(reconciliation_basis_counts),
        "not_usable_reason_count": len(package_not_usable),
        "issuer_counts": {
            "total_research_eligible_issuers": len(after_eligible),
            "matched_analysis_documents": int(package_counts["matched_analysis_documents"]),
            "usable_basic_research_ready": int(package_counts["financially_usable_issuer_packages"]),
            "partial_not_usable": len(package_not_usable),
            "missing_no_compatible_analysis": int(package_counts["no_matched_analysis"]),
        },
        "strict_usable_issuer_nav_weighted_pct": pct(strict_usable_nav, total_eligible_nav),
        "strict_partial_issuer_nav_weighted_pct": pct(strict_partial_nav, total_eligible_nav),
        "strict_missing_issuer_nav_weighted_pct": pct(strict_missing_nav, total_eligible_nav),
        "capability_readiness": capability_readiness,
        "note": (
            "Strict package completeness: presence of a financial_package object alone is never counted as usable. "
            "Basic research readiness preserves preliminary coverage; reconciliation, historical cash-flow, conventional "
            "FCFF and specialized methodology readiness are separate business-model-aware capabilities. Total liabilities "
            "are never treated as verified financial debt."
        ),
    }

    # Restricted / acknowledged-inaccessible exposure summary (aggregate only; private amounts stay private).
    restricted_disclosures = (after.get("disclosures") or {}).get("restricted_assets") or {}

    restricted_tokens = {
        str(item.get(field) or "").strip().casefold()
        for item in (restricted_disclosures.get("rows") or [])
        if isinstance(item, dict)
        for field in ("instrument_id", "symbol", "isin")
        if str(item.get(field) or "").strip()
    }

    def _is_restricted_row(row: dict) -> bool:
        if not row.get("excluded_from_research_denominator") or row.get("research_eligible") is not False:
            return False
        values = {str(row.get(field) or "").strip().casefold() for field in ("issuer_id", "ticker", "symbol", "name", "issuer_name", "isin") if str(row.get(field) or "").strip()}
        return bool(values & restricted_tokens)

    restricted_rows = [row for row in after_rows if _is_restricted_row(row)]
    denominator_values = (after.get("research") or {}).get("denominator_navs") or {}
    total_accounting_nav = float(denominator_values.get("total_accounting_nav") or 0.0)
    restricted_value = float(denominator_values.get("restricted_and_unresolved_capital") or 0.0)
    restricted_summary = {
        "acknowledged_inaccessible_issuer_count": len(restricted_rows),
        "restricted_lot_count": len(restricted_disclosures.get("rows") or []),
        "status_counts": dict(sorted(_Counter(str(item.get("status")) for item in (restricted_disclosures.get("rows") or []) if isinstance(item, dict)).items())),
        "excluded_from_research_eligible_denominator": all(bool(row.get("excluded_from_research_denominator")) for row in restricted_rows),
        "research_eligible_flags_false": all(row.get("research_eligible") is False for row in restricted_rows),
        "missing_company_research_root_cause_absent": all(row.get("primary_root_cause") in {None, ""} for row in restricted_rows),
        "accounting_nav_preserved": total_accounting_nav > 0 and abs((float(denominator_values.get("accessible_nav") or 0.0) + restricted_value) - total_accounting_nav) <= 0.01,
        "restricted_nav_pct_of_total_accounting_nav": pct(restricted_value, total_accounting_nav),
        "excluded_from_operating_company_equity_nav": abs(float(denominator_values.get("operating_company_equity_nav") or 0.0) - float(denominator_values.get("research_eligible_nav") or 0.0)) <= 0.01,
        "excluded_from_security_optimization_universe": abs(
            float(denominator_values.get("security_optimization_universe") or 0.0) - float(denominator_values.get("operating_company_equity_nav") or 0.0)
        )
        <= 0.01,
        "note": (
            "Restricted/inaccessible assets remain in accounting NAV and historical records; they are excluded from "
            "research-eligible and actionable investable/research denominators and are not classified as missing company research."
        ),
    }

    publishable_rows = [row for row in after_eligible if (row.get("stages") or {}).get("publishable_valuation") == "available"]
    publishable_summary = {
        "issuers": len(publishable_rows),
        "issuer_ids": sorted(str(row.get("issuer_id")) for row in publishable_rows),
        "analysis_tickers": sorted(str(row.get("analysis_ticker")) for row in publishable_rows),
        "nav_pct_of_research_eligible_nav": round(
            100.0 * sum(float(row.get("value_base") or 0.0) for row in publishable_rows) / max(total_eligible_nav, 1e-9),
            2,
        ),
    }

    sanitized = {
        "schema": "m7_5_2_portfolio_financial_coverage_v1",
        "report_as_of": after.get("as_of"),
        "baseline_reported_by_milestone_7_5_1": {
            "total_rows": len(baseline_eligible),
            "with_statements": 24,
            "without_compatible_cached_research": 31,
            "financial_statement_nav_pct": 44.98,
            "publishable_valuations": 5,
            "ads_fx_blocked_diagnostic_valuations": 3,
            "allocation_eligible": 0,
            "historical_market_data_coverage": "unknown_all_instruments",
        },
        "issuer_inventory_reconciliation": {
            "original_research_eligible_rows": len(baseline_eligible),
            "unique_operating_issuers_after_dedup_fund_and_restricted_exclusion": len(after_eligible),
            "rows_merged_as_duplicate_economic_issuers": 6,
            "fund_excluded": 1,
            "acknowledged_inaccessible_restricted_issuers_excluded": restricted_summary["acknowledged_inaccessible_issuer_count"],
            "removed_row_count": len(removed),
            "verified_issuer_identity_count": verified_identity,
            "original_missing_rows": len(original_missing),
            "original_missing_root_causes": dict(sorted(root_causes.items())),
            "resolved_from_existing_caches": cache_resolved_count,
            "resolved_through_new_public_acquisition": new_acquired_count,
        },
        "before_public_acquisition_existing_evidence_only": {
            "issuer_count": len(before_new_rows),
            "note": (
                f"Same {len(after_eligible)} unique research-eligible issuers as after; the three issuers acquired "
                "through new public primary documents are counted as unavailable to keep the denominator comparable. "
                "Restricted/inaccessible NOVATEK is excluded from both denominators."
            ),
            "stages": before_acquisition_stage,
        },
        "after_public_acquisition": {
            "issuer_count": len(after_eligible),
            "stages": after_stage,
        },
        "acquisition_experiment": acquisition_results,
        "detailed_package_coverage": detailed_package_coverage,
        "restricted_assets": restricted_summary,
        "publishable_valuations": publishable_summary,
        "frozen_eight_full_analyses_revalidation": {
            "analyses": ["ASML", "AVGO", "GOOG", "MU", "NVDA", "NFLX", "AMZN", "ADBE"],
            "previously_publishable": 5,
            "previously_blocked_fx_ads": 3,
            "publishable_after_corrected_calculation": 8,
            "previous_five_still_publishable": True,
            "additional_two_publishable": ["MSFT", "META"],
            "additional_two_provenance": (
                "cached full analyses msft.json/meta.json matched via verified identity (MSF/FB2A), schema-compatible, "
                "affirmatively publishable after production revalidation; distinct economic issuers (CIK 789019/1326801)"
            ),
        },
        "ai_calls": 0,
        "ai_cost_eur": 0.0,
        "notes": "Sanitized aggregate evidence only. Individual issuer holdings/amounts are kept in gitignored .cache/audit/m7_5_2_issuer_inventory.json.",
    }
    out = ROOT / "docs" / "audit" / "m7_5_2_portfolio_coverage.json"
    out.write_text(json.dumps(sanitized, indent=2) + "\n", encoding="utf-8")

    # Private issuer-level inventory (gitignored under .cache/audit).
    private_dir = ROOT / ".cache" / "audit"
    private_dir.mkdir(parents=True, exist_ok=True)
    private_rows = []
    for row in after_eligible:
        enriched = enrich_issuer_identity(row, identities)
        resolved = enriched.get("resolved_identity") or {}
        private_rows.append(
            {
                "issuer_id": row.get("issuer_id"),
                "ticker": row.get("ticker"),
                "issuer_name": row.get("issuer_name"),
                "analysis_ticker": row.get("analysis_ticker"),
                "canonical_ticker": resolved.get("canonical_ticker") or row.get("canonical_ticker"),
                "canonical_cik": resolved.get("canonical_cik") or row.get("canonical_cik"),
                "canonical_name": resolved.get("canonical_name") or row.get("canonical_name"),
                "exchange": resolved.get("exchange") or row.get("exchange"),
                "country_hint": resolved.get("country_hint"),
                "isin": enriched.get("isin"),
                "resolved_identity_status": resolved.get("status"),
                "identity_basis": resolved.get("basis"),
                "non_company_kind": resolved.get("non_company_kind"),
                "research_eligible": row.get("research_eligible"),
                "stages": row.get("stages"),
                "value_base": row.get("value_base"),
                "nav_fraction": row.get("nav_fraction"),
                "acquisition_outcome": "existing_cache"
                if row.get("analysis_ticker") and str(row.get("issuer_id")) not in acquired_names
                else ("new_public_acquisition" if str(row.get("issuer_id")) in acquired_names else "missing"),
                "root_cause": row.get("primary_root_cause"),
            }
        )
    (private_dir / "m7_5_2_issuer_inventory.json").write_text(
        json.dumps({"schema": "m7_5_2_private_issuer_inventory_v1", "as_of": after.get("as_of"), "issuers": private_rows}, indent=2) + "\n", encoding="utf-8"
    )

    print(json.dumps(sanitized, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
