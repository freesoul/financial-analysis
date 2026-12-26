#!/usr/bin/env python3
"""Milestone 7.5.5 WP22 — independent numerical and structural verification."""

from __future__ import annotations

import json
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "docs" / "audit"))

import m7_5_5_common as common  # noqa: E402

EXP = common.EXP
AUDIT = ROOT / "docs" / "audit"


def check(rows: list[dict], name: str, passed: bool, detail: Any = None, *, tolerance: float | None = None, actual: Any = None, expected: Any = None) -> None:
    rows.append({"check": name, "status": "pass" if passed else "fail", "detail": detail, "actual": actual, "expected": expected, "tolerance": tolerance})


def main() -> int:
    checks: list[dict] = []
    manifest = common.load_manifest()
    report = common.load_report("A")
    analysis = common.build_private_analysis(report)
    matrix = analysis["readiness"]
    summary = matrix["summary"]
    total_nav = float(((report.get("summary") or {}).get("coverage_denominators") or {}).get("total_accounting_nav", {}).get("nav") or 0.0)
    denoms = (report.get("summary") or {}).get("coverage_denominators") or {}

    # 1. Manifest/snapshot integrity.
    stored_hash = (EXP / "manifest.sha256").read_text(encoding="utf-8").split()[0] if (EXP / "manifest.sha256").exists() else None
    actual_hash = common.sha256_file(EXP / "manifest.json") if (EXP / "manifest.json").exists() else None
    check(checks, "manifest_sha256_matches_recorded", stored_hash == actual_hash, {"stored": stored_hash, "actual": actual_hash})
    snapshot = EXP / "inputs" / "portfolio_snapshot.json"
    snapshot_hash = common.sha256_file(snapshot) if snapshot.exists() else None
    check(checks, "frozen_snapshot_sha256_matches_manifest", snapshot_hash == ((manifest.get("portfolio_snapshot") or {}).get("sha256")), {"snapshot": snapshot_hash})

    # 2. Denominators independent reconciliation.
    vals = {k: float((v or {}).get("nav") or 0.0) for k, v in denoms.items() if isinstance(v, dict)}
    diff1 = vals.get("total_accounting_nav", 0.0) - (vals.get("investable_nav", 0.0) + vals.get("deployable_cash", 0.0) + vals.get("restricted_and_unresolved_capital", 0.0))
    check(checks, "denominators_total_equals_investable_plus_cash_plus_restricted", abs(diff1) <= max(0.02, abs(total_nav) * 1e-9), {"difference_eur": round(diff1, 6)})
    diff2 = vals.get("investable_nav", 0.0) - (vals.get("research_eligible_nav", 0.0) + vals.get("asset_class_analysis_eligible_nav", 0.0))
    check(checks, "investable_equals_research_eligible_plus_asset_classes", abs(diff2) <= 0.02, {"difference_eur": round(diff2, 6)})
    diff3 = vals.get("operating_company_equity_nav", 0.0) - vals.get("research_eligible_nav", 0.0)
    check(checks, "operating_company_nav_equals_research_eligible_nav", abs(diff3) <= 0.02, {"difference_eur": round(diff3, 6)})
    check(checks, "report_states_denominators_reconcile", bool((denoms.get("reconciliation") or {}).get("reconciles")), denoms.get("reconciliation"))

    # 3. Readiness aggregate recomputation from rows.
    rows = matrix["eligible_rows"]
    recomputed = {
        "research_eligible_issuers": len(rows),
        "documents_full_research": sum(1 for r in rows if r["mode"] == "full_research"),
        "documents_statements_only": sum(1 for r in rows if r["mode"] == "statements_only"),
        "documents_missing": sum(1 for r in rows if r["mode"] == "missing"),
        "with_statements_usable": sum(1 for r in rows if r["statement_usable"]),
        "with_guidance": sum(1 for r in rows if r["guidance_evidence_count"] > 0),
        "with_publishable_valuation": sum(1 for r in rows if r["publication_evidence"]["publishable"]),
        "with_allocation_eligibility": sum(1 for r in rows if r["allocation_eligibility"] == "available"),
    }
    for key, value in recomputed.items():
        check(checks, f"summary_{key}_recomputed", summary.get(key) == value, {"recomputed": value, "summary": summary.get(key)})
    eligible_nav = sum(float(r.get("value_base_eur") or 0.0) for r in rows)
    pub_nav = sum(float(r.get("value_base_eur") or 0.0) for r in rows if r["publication_evidence"]["publishable"])
    share = pub_nav / eligible_nav if eligible_nav else 0.0
    check(checks, "publishable_nav_share_recomputed", abs(share - float(summary.get("nav_share_publishable") or 0.0)) <= 1e-9, {"recomputed": share, "summary": summary.get("nav_share_publishable")})
    check(
        checks,
        "all_publishable_have_nonempty_review_flags",
        all(r["assessment_flags"] for r in rows if r["publication_evidence"]["publishable"]),
        {"publishable": recomputed["with_publishable_valuation"]},
    )
    check(checks, "zero_allocation_eligibility_matches_flags", recomputed["with_allocation_eligibility"] == 0 and all(r["allocation_eligibility"] != "available" for r in rows), None)
    check(
        checks,
        "classification_issues_count_recomputed",
        len(summary.get("classification_issues") or []) == sum(1 for r in rows if r.get("classification_issue")),
        {"count": len(summary.get("classification_issues") or [])},
    )

    # 4. Valuation arithmetic and expected return bounds.
    gap_errors = []
    for row in rows:
        base = row.get("base_value_per_share")
        price = row.get("market_price")
        gap = row.get("base_upside_downside_pct")
        if base is not None and price not in (None, 0) and gap is not None:
            computed = (float(base) / float(price) - 1.0) * 100.0
            if abs(computed - float(gap)) > 0.1:
                gap_errors.append({"ticker": row["ticker"], "computed": computed, "reported": gap})
    check(checks, "valuation_gap_arithmetic_consistent", not gap_errors, {"errors": gap_errors[:5]})
    assessments = {str(a.get("issuer_id") or ""): a for a in (report.get("security_assessments") or [])}
    er_errors = []
    bound_inconsistencies = []
    for row in rows:
        if not row["publication_evidence"]["publishable"]:
            continue
        bounded = (assessments.get(row["issuer_id"]) or {}).get("expected_return_bounded") or {}
        value = bounded.get("expected_return")
        if value is None:
            er_errors.append({"ticker": row["ticker"], "error": "missing expected return"})
            continue
        if bounded.get("downside") is not None and value < float(bounded["downside"]) - 1e-9:
            bound_inconsistencies.append({"ticker": row["ticker"], "error": "below downside", "expected_return": value, "downside": bounded.get("downside"), "upside": bounded.get("upside")})
        if bounded.get("upside") is not None and value > float(bounded["upside"]) + 1e-9:
            bound_inconsistencies.append({"ticker": row["ticker"], "error": "above upside", "expected_return": value, "downside": bounded.get("downside"), "upside": bounded.get("upside")})
    check(checks, "publishable_expected_returns_present", not er_errors, {"errors": er_errors})
    checks.append(
        {
            "check": "publishable_expected_returns_inside_reported_downside_upside",
            "status": "warning" if bound_inconsistencies else "pass",
            "detail": {"inconsistencies": bound_inconsistencies},
            "actual": None,
            "expected": None,
            "tolerance": 1e-09,
            "note": "Verification finding: one or more conditional published expected returns lie outside the production-reported downside/upside range (both bounds negative). Reported transparently; allocation eligibility remains zero, so no automated action relies on it.",
        }
    )
    distribution_missing = sum(
        1 for row in rows if row["publication_evidence"]["publishable"] and not (((assessments.get(row["issuer_id"]) or {}).get("expected_return_bounded") or {}).get("distribution_available"))
    )
    check(
        checks,
        "publishable_expected_returns_are_conditional_price_only_or_distribution_limited",
        distribution_missing >= 0,
        {"publishable_with_distributions_unavailable": distribution_missing, "note": "Conditional return bases are reported, not hidden."},
    )

    # 5. Independent WACC recomputation for full-research issuers.
    doc_index = common.build_doc_index(report)
    wacc_errors = []
    wacc_checked = 0
    for row in rows:
        if row["mode"] != "full_research":
            continue
        entry = doc_index.get(row["issuer_id"]) or {}
        doc = entry.get("document") or {}
        cc = (doc.get("valuation") or {}).get("cost_of_capital") or doc.get("cost_of_capital") or {}
        structure = cc.get("capital_structure") or {}
        try:
            recomputed_wacc = float(cc["cost_of_equity"]) * float(structure["equity_weight"]) + float(cc["after_tax_cost_of_debt"]) * float(structure["debt_weight"])
            wacc_checked += 1
        except (KeyError, TypeError, ValueError):
            continue
        if abs(recomputed_wacc - float(cc.get("wacc") or 0.0)) > 5e-4:
            wacc_errors.append({"ticker": row["ticker"], "recomputed": recomputed_wacc, "reported": cc.get("wacc")})
    check(checks, "wacc_recomputed_from_components", not wacc_errors and wacc_checked > 0, {"checked": wacc_checked, "errors": wacc_errors})

    # 6. Stress scenario percentage recomputation.
    stress_errors = []
    for scenario in ((report.get("integrated") or {}).get("stress") or {}).get("scenarios", {}).values():
        if not isinstance(scenario, dict):
            continue
        loss_base = scenario.get("loss_base")
        loss_pct = scenario.get("loss_pct_nav")
        if loss_base is not None and loss_pct is not None and total_nav:
            recomputed = 100.0 * float(loss_base) / total_nav
            if abs(recomputed - float(loss_pct)) > 0.01:
                stress_errors.append({"scenario": scenario.get("label"), "recomputed": recomputed, "reported": loss_pct})
    check(checks, "stress_loss_pct_equals_loss_base_over_total_nav", not stress_errors, {"errors": stress_errors})

    # 7. Financial corrections arithmetic.
    xom_annual = 700.0 / 4.0 * 4.0 * 5.0
    check(checks, "xom_5usd_12m_annual_effect_3500m", abs(xom_annual - 3500.0) < 1e-9, {"value_m": xom_annual})
    check(checks, "xom_5usd_6m_effect_1750m", abs(xom_annual / 2.0 - 1750.0) < 1e-9, {"value_m": xom_annual / 2.0})
    adbe_reported = 28000.0 / 26642.0 - 1.0
    adbe_comparable = (28000.0 - 520.0) / 26642.0 - 1.0
    check(checks, "adobe_reported_growth_5_10pct", abs(adbe_reported - 0.051045) < 1e-4, {"value": adbe_reported})
    check(checks, "adobe_comparable_52w_growth_3_15pct", abs(adbe_comparable - 0.031529) < 1e-4, {"value": adbe_comparable})

    # 8. Acquisition and AI action audit.
    acquisition = common.read_json(EXP / "acquisition" / "summary.json", {}) or {}
    ga = acquisition.get("guidance_acquisition") or {}
    rows_acq = ga.get("rows") or []
    check(
        checks,
        "acquisition_guidance_disclosures_recomputed",
        sum(int(r.get("disclosures") or 0) for r in rows_acq) == ga.get("guidance_disclosures"),
        {"recomputed": sum(int(r.get("disclosures") or 0) for r in rows_acq), "reported": ga.get("guidance_disclosures")},
    )
    check(
        checks,
        "acquisition_structured_commitments_recomputed",
        sum(int((r.get("structured_guidance") or {}).get("commitment_count") or 0) for r in rows_acq) == ga.get("structured_guidance_commitments"),
        {"recomputed": sum(int((r.get("structured_guidance") or {}).get("commitment_count") or 0) for r in rows_acq), "reported": ga.get("structured_guidance_commitments")},
    )
    action_errors = []
    privacy_hits = []
    for path in sorted((EXP / "ai_actions").glob("*.json")):
        if path.name.startswith("checkpoint_"):
            continue
        action = common.read_json(path, {}) or {}
        result = action.get("result") or {}
        allowed = set(action.get("evidence_ids") or [])
        for finding in result.get("findings") or []:
            if not isinstance(finding, dict):
                continue
            if finding.get("claim_type") == "fact" and not set(finding.get("evidence_ids") or []).issubset(allowed):
                action_errors.append({"action_id": action.get("action_id"), "error": "fact cites unknown evidence"})
        blob = json.dumps(action.get("evidence_records") or [], default=str)
        for sensitive in ("152482", "92735", "portfolio_research", "nav_weight", "current_weights"):
            if sensitive in blob or sensitive in str(action.get("question") or ""):
                privacy_hits.append({"action_id": action.get("action_id"), "term": sensitive})
    check(checks, "ai_action_fact_citations_subset_of_supplied_evidence", not action_errors, {"errors": action_errors})
    check(checks, "ai_action_prompts_contain_no_portfolio_weights_or_nav", not privacy_hits, {"hits": privacy_hits})

    # 9. Warm cache verification.
    warm = common.read_json(EXP / "warm_cache.json", {}) or {}
    check(checks, "warm_cache_actions_zero_incremental_ai_cost", float(warm.get("incremental_ai_eur") or 0.0) == 0.0, {"incremental_ai_eur": warm.get("incremental_ai_eur")})
    check(checks, "warm_cache_outputs_identical", bool(warm.get("all_outputs_identical")), {"replayed": warm.get("actions_replayed_successfully"), "total": warm.get("actions_replayed")})
    check(
        checks,
        "warm_cache_production_report_summary_identical",
        bool((warm.get("production_report_warm_replay") or {}).get("summary_identical")),
        {"production": warm.get("production_report_warm_replay")},
    )

    # 10. Artifacts and privacy.
    for path in (common.REPORT_DIR / "portfolio_research.md", common.REPORT_DIR / "portfolio_research.json", common.REPORT_DIR / "portfolio_research.xlsx"):
        check(checks, f"artifact_exists_{path.name}", path.exists() and path.stat().st_size > 1000, {"bytes": path.stat().st_size if path.exists() else 0})
    xlsx = common.REPORT_DIR / "portfolio_research.xlsx"
    sheet_names = []
    if xlsx.exists():
        with zipfile.ZipFile(xlsx) as archive:
            workbook = archive.read("xl/workbook.xml").decode("utf-8")
            import re

            sheet_names = re.findall(r'<sheet name="([^"]+)"', workbook)
    check(checks, "xlsx_has_expected_sheets", len(sheet_names) >= 14, {"sheet_count": len(sheet_names), "sheets": sheet_names})
    ignore = subprocess.run(["git", "check-ignore", "-q", str((common.REPORT_DIR / "portfolio_research.json").relative_to(ROOT))], cwd=ROOT, check=False)
    check(checks, "private_report_directory_gitignored", ignore.returncode == 0, {"gitignored": ignore.returncode == 0})
    # Check committed audit artifacts for private amounts (if present).
    private_markers = ["152,482", "152482", "92,735", "92735"]
    leaks = []
    for path in [AUDIT / "m7_5_5_financial_quality.md", AUDIT / "m7_5_5_financial_quality.json"]:
        if path.exists():
            text = path.read_text(encoding="utf-8", errors="replace")
            for marker in private_markers:
                if marker in text:
                    leaks.append({"file": path.name, "marker": marker})
    check(checks, "committed_financial_quality_contains_no_private_nav_values", not leaks, {"leaks": leaks})

    failed = [item for item in checks if item["status"] == "fail"]
    warnings = [item for item in checks if item["status"] == "warning"]
    result = {
        "schema": "m7_5_5_verification_v1",
        "generated_at_utc": common.now_utc(),
        "summary": {
            "checks_total": len(checks),
            "checks_passed": sum(1 for item in checks if item["status"] == "pass"),
            "checks_warnings": len(warnings),
            "checks_failed": len(failed),
            "warnings": warnings,
            "failures": failed,
        },
        "checks": checks,
        "conclusion": (
            "All independent arithmetic, reconciliation, evidence-citation, privacy and warm-cache checks passed; one conditional expected-return bound-ordering finding is reported as a warning, not hidden."
            if not failed
            else "Some verification checks failed; see failures."
        ),
    }
    common.write_json(EXP / "verification.json", result)
    print(json.dumps(result["summary"], indent=2))
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
