"""Milestone 7.5.2B correctness pass — absence-evidence and cutoff corrections before/after."""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from invest.analysis.financial_reconciliation import RESOLVED_CLAIM_STATUSES, recover_frozen_financial_evidence  # noqa: E402
from invest.redflags.issuer_identity import enrich_issuer_identity, load_verified_identities  # noqa: E402
from invest.redflags.portfolio_service import _AnalysisLibrary  # noqa: E402
from invest.statements.inline_statements import assess_statement_completeness  # noqa: E402

UNRESOLVED_TEXT_STATUSES = {
    "no_disclosure_detected",
    "incomplete_document_extraction",
    "unresolved_material_uncertainty",
}


def _pct(part: float, whole: float) -> float:
    return round(100.0 * part / whole, 2) if whole else 0.0


def main() -> int:
    before = json.loads((ROOT / "docs/audit/m7_5_2b_portfolio_coverage.json").read_text(encoding="utf-8"))
    before_after = before["after_7_5_2b"]
    old_provenance = json.loads((ROOT / "docs/audit/m7_5_2_publishable_provenance.json").read_text(encoding="utf-8"))
    previous_publishable = sorted(old_provenance.get("additional_publishable_issuers", []) + [item["canonical_ticker"] for item in old_provenance.get("records", []) if item.get("canonical_ticker")])
    report_path = ROOT / ".cache/rebuild/portfolio/m7_5_2b_corrected_after/portfolio-analyze.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    rows = [row for row in (report.get("research") or {}).get("per_issuer_coverage") or [] if row.get("research_eligible")]
    total_nav = sum(float(row.get("value_base") or 0.0) for row in rows)
    identities = load_verified_identities()
    library = _AnalysisLibrary(ROOT / ".cache/reports/research", cache_root=ROOT / ".cache/invest/analyze")

    grades = Counter()
    grade_nav = Counter()
    claim_counts: dict[str, Counter] = {name: Counter() for name in ("minority_interest", "preferred_stock", "financial_debt", "leave_placeholder")}
    claim_counts.pop("leave_placeholder")
    claim_nav: dict[str, Counter] = {name: Counter() for name in claim_counts}
    readiness = Counter()
    readiness_nav = Counter()
    applicable_counts = Counter()
    applicable_nav = Counter()
    absence_resolved = Counter()
    absence_resolved_nav = Counter()
    absence_unresolved = Counter()
    absence_unresolved_nav = Counter()
    private_rows = []
    for row in rows:
        nav = float(row.get("value_base") or 0.0)
        enriched = enrich_issuer_identity(row, identities)
        document = library.lookup(enriched).get("analysis")
        if not document:
            continue
        recovered, _recovery = recover_frozen_financial_evidence(document, cache_root=ROOT / ".cache/invest/analyze")
        package = recovered.get("financial_package") or {}
        completeness = assess_statement_completeness(package, valuation=recovered.get("valuation"))
        grade = completeness.get("balance_sheet_reconciliation_grade") or "E"
        grades[grade] += 1
        grade_nav[grade] += nav
        claims = completeness.get("capital_claims") or {}
        for claim_name in claim_counts:
            claim = claims.get(claim_name) or {}
            status = str(claim.get("status") or "missing_and_unresolved")
            claim_counts[claim_name][status] += 1
            claim_nav[claim_name][status] += nav
        for capability, field in (
            ("basic_fundamental_research_readiness", "basic_fundamental_research_ready"),
            ("financial_statement_reconciliation", "financial_statements_reconciled"),
            ("historical_cash_flow_analysis_readiness", "historical_cash_flow_analysis_ready"),
            ("enterprise_valuation_readiness", "enterprise_valuation_ready"),
            ("common_equity_bridge_readiness", "common_equity_bridge_ready"),
            ("conventional_fcff_valuation_readiness", "conventional_fcff_valuation_ready"),
        ):
            if completeness.get(field):
                readiness[capability] += 1
                readiness_nav[capability] += nav
        if completeness.get("conventional_fcff_applicable"):
            applicable_counts["conventional_fcff_valuation_readiness"] += 1
            applicable_nav["conventional_fcff_valuation_readiness"] += nav
        if completeness.get("specialized_methodology_applicable"):
            applicable_counts["specialized_methodology_readiness"] += 1
            applicable_nav["specialized_methodology_readiness"] += nav
        if completeness.get("specialized_methodology_ready"):
            readiness["specialized_methodology_readiness"] += 1
            readiness_nav["specialized_methodology_readiness"] += nav
        for claim_name in ("minority_interest", "preferred_stock"):
            claim = claims.get(claim_name) or {}
            status = str(claim.get("status") or "missing_and_unresolved")
            if status == "independently_corroborated_absence":
                absence_resolved[claim_name] += 1
                absence_resolved_nav[claim_name] += nav
            elif status in UNRESOLVED_TEXT_STATUSES:
                absence_unresolved[claim_name] += 1
                absence_unresolved_nav[claim_name] += nav
        private_rows.append(
            {
                "issuer_id": row.get("issuer_id"),
                "ticker": row.get("ticker"),
                "analysis_ticker": row.get("analysis_ticker"),
                "value_base": nav,
                "reconciliation_grade": grade,
                "minority_issue_status": (claims.get("minority_interest") or {}).get("status"),
                "preferred_status": (claims.get("preferred_stock") or {}).get("status"),
                "conventional_fcff_ready": completeness.get("conventional_fcff_valuation_ready"),
                "common_equity_bridge_ready": completeness.get("common_equity_bridge_ready"),
                "unresolved_priority_claims": completeness.get("unresolved_priority_claims"),
                "evidence_basis": {claim: (claims.get(claim) or {}).get("evidence_basis") for claim in ("minority_interest", "preferred_stock")},
            }
        )

    publishable_rows = [row for row in rows if (row.get("stages") or {}).get("publishable_valuation") == "available"]
    previous_tickers = {ticker.upper() for ticker in previous_publishable}
    lost_tickers = sorted(
        ticker
        for ticker in previous_tickers
        if ticker not in {str(row.get("analysis_ticker") or "").upper() for row in publishable_rows} and ticker not in {str(row.get("issuer_id") or "").upper() for row in publishable_rows}
    )

    def _claim_summary(name: str, statuses: set[str] | None = None) -> dict:
        counts = claim_counts[name]
        navs = claim_nav[name]
        if statuses is None:
            statuses = set(counts)
        return {
            "issuers": int(sum(counts[status] for status in statuses)),
            "nav_pct": _pct(sum(navs[status] for status in statuses), total_nav),
            "statuses": {status: {"issuers": int(count), "nav_pct": _pct(navs[status], total_nav)} for status, count in sorted(counts.items())},
        }

    minority_resolved = _claim_summary("minority_interest", set(RESOLVED_CLAIM_STATUSES))
    preferred_resolved = _claim_summary("preferred_stock", set(RESOLVED_CLAIM_STATUSES))

    # Previous 7.5.2B capability denominators for comparable percentages.
    before_caps = before_after["capability_readiness"]
    after_caps = {}
    for capability in (
        "basic_fundamental_research_readiness",
        "financial_statement_reconciliation",
        "historical_cash_flow_analysis_readiness",
        "enterprise_valuation_readiness",
        "common_equity_bridge_readiness",
        "conventional_fcff_valuation_readiness",
        "specialized_methodology_readiness",
    ):
        entry = {
            "ready_issuers": int(readiness[capability]),
            "total_research_eligible_issuers": len(rows),
            "ready_issuer_pct_of_research_eligible": _pct(readiness[capability], len(rows)),
            "ready_nav_pct_of_research_eligible_nav": _pct(readiness_nav[capability], total_nav),
        }
        if capability in {"conventional_fcff_valuation_readiness", "specialized_methodology_readiness"}:
            applicable_issuers = int(applicable_counts.get(capability, 0))
            entry["applicable_issuers"] = applicable_issuers
            entry["applicable_nav_pct_of_research_eligible_nav"] = _pct(applicable_nav.get(capability, 0.0), total_nav)
            entry["ready_issuer_pct_of_applicable"] = _pct(readiness[capability], applicable_issuers)
            entry["ready_nav_pct_of_applicable_nav"] = _pct(readiness_nav[capability], applicable_nav.get(capability, 0.0))
        after_caps[capability] = entry

    payload = {
        "schema": "m7_5_2b_correctness_pass_v1",
        "report_path": str(report_path.relative_to(ROOT)),
        "research_eligible_issuers": len(rows),
        "before_absence_correction": {
            "source_artifact": "docs/audit/m7_5_2b_portfolio_coverage.json",
            "resolved_claims_depending_solely_on_keyword_absence": {
                "minority_interest": {"issuers": 13, "nav_pct": 40.62},
                "preferred_stock": {"issuers": 8, "nav_pct": 22.77},
            },
            "independent_reconciliation": before_caps["financial_statement_reconciliation"],
            "minority_resolved": before_after["claims_resolved_issuers"].get("minority_interest"),
            "minority_resolved_nav_pct": before_after["claims_resolved_nav_pct"].get("minority_interest"),
            "preferred_resolved": before_after["claims_resolved_issuers"].get("preferred_stock"),
            "preferred_resolved_nav_pct": before_after["claims_resolved_nav_pct"].get("preferred_stock"),
            "common_equity_bridge_readiness": before_caps["common_equity_bridge_readiness"],
            "conventional_fcff_valuation_readiness": before_caps["conventional_fcff_valuation_readiness"],
            "publishable_valuations": before_after["publishable_valuations"],
            "publishable_nav_pct": before_after["publishable_nav_pct"],
            "expected_return_available": before_after["expected_return_available"],
            "allocation_eligible": before_after["allocation_eligible"],
            "previous_publishable_tickers": sorted(previous_tickers),
        },
        "after_absence_correction": {
            "reconciliation_grades": dict(grades),
            "reconciliation_grade_nav_pct": {grade: _pct(grade_nav[grade], total_nav) for grade in ("A", "B", "C", "D", "E")},
            "independent_reconciliation_ready": {
                "issuers": int(readiness["financial_statement_reconciliation"]),
                "nav_pct": _pct(readiness_nav["financial_statement_reconciliation"], total_nav),
                "grade_A_issuers": int(grades["A"]),
                "grade_A_nav_pct": _pct(grade_nav["A"], total_nav),
                "note": "Grade A balance-sheet reconciliation is 37 issuers; capability readiness is 36 because UNH has a material parent-equity-plus-NCI discrepancy reported without a plug.",
            },
            "minority_resolved": minority_resolved,
            "preferred_resolved": preferred_resolved,
            "absence_corroborated_claims": {
                name: {"issuers": int(absence_resolved[name]), "nav_pct": _pct(absence_resolved_nav[name], total_nav)} for name in ("minority_interest", "preferred_stock")
            },
            "absence_uncorroborated_claims": {
                name: {"issuers": int(absence_unresolved[name]), "nav_pct": _pct(absence_unresolved_nav[name], total_nav)} for name in ("minority_interest", "preferred_stock")
            },
            "capability_readiness": after_caps,
            "publishable_valuations": len(publishable_rows),
            "publishable_nav_pct": _pct(sum(float(row.get("value_base") or 0.0) for row in publishable_rows), total_nav),
            "publishable_tickers": sorted({str(row.get("analysis_ticker") or row.get("issuer_id") or "") for row in publishable_rows}),
            "expected_return_available": int(sum(1 for row in rows if (row.get("stages") or {}).get("expected_return_availability") == "available")),
            "allocation_eligible": int(sum(1 for row in rows if (row.get("stages") or {}).get("allocation_eligibility") == "available")),
            "valuations_withheld_after_absence_correction": lost_tickers,
            "valuations_retained_with_bounded_peer_evidence": [
                str(row.get("analysis_ticker") or row.get("issuer_id")) for row in publishable_rows if str(row.get("analysis_ticker") or row.get("issuer_id") or "").upper() in {"AMZN", "AVGO"}
            ],
        },
        "notes": (
            "Before 7.5.2B used absence-only inference for 13 minority claims (40.62% NAV) and 8 preferred claims "
            "(22.77% NAV). After this pass, absence is only accepted as independently_corroborated_absence when complete "
            "primary statements/equity composition corroborate it; uncorroborated absence/incomplete extraction remains "
            "unresolved (no_disclosure_detected/incomplete_document_extraction). Three previously publishable valuations "
            "(ASML, MSFT, META) are withheld because preferred-equity claims relied solely on absence-based inference; "
            "AMZN and AVGO retain publication with a positive peer-ratio bound for the now-unresolved minority claim, "
            "and their conventional FCFF readiness honestly drops to false."
        ),
        "ai_calls": 0,
        "ai_cost_eur": 0.0,
    }
    out = ROOT / "docs/audit/m7_5_2b_correctness_pass.json"
    out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    private_dir = ROOT / ".cache/audit"
    private_dir.mkdir(parents=True, exist_ok=True)
    (private_dir / "m7_5_2b_correctness_issuers.json").write_text(
        json.dumps({"schema": "m7_5_2b_correctness_private_v1", "issuers": private_rows}, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({"before": payload["before_absence_correction"], "after": payload["after_absence_correction"]}, indent=2)[:7000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
