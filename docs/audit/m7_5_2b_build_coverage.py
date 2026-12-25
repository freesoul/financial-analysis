"""Build sanitized aggregate and private issuer matrix for Milestone 7.5.2B readiness."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

import sys  # noqa: E402

sys.path.insert(0, str(ROOT / "src"))

from invest.analysis.financial_reconciliation import recover_frozen_financial_evidence  # noqa: E402
from invest.portfolio.expected_returns import valuation_publication  # noqa: E402
from invest.redflags.issuer_identity import enrich_issuer_identity, load_verified_identities  # noqa: E402
from invest.redflags.portfolio_service import _AnalysisLibrary  # noqa: E402
from invest.statements.inline_statements import assess_statement_completeness  # noqa: E402

RESOLVED_CLAIM_STATUSES = {
    "directly_verified",
    "independently_derived",
    "explicitly_zero",
    "economically_inapplicable",
    "already_included_elsewhere",
    "evidence_bounded_immaterial",
    "independently_corroborated_absence",
}


def _pct(part: float, whole: float) -> float:
    return round(100.0 * part / whole, 2) if whole else 0.0


def main() -> int:
    baseline = json.loads((ROOT / "docs/audit/m7_5_2_portfolio_coverage.json").read_text(encoding="utf-8"))
    report_path = ROOT / ".cache/rebuild/portfolio/m7_5_2b_after/portfolio-analyze.json"
    if not report_path.exists():
        report_path = ROOT / ".cache/rebuild/portfolio/m7_5_2_after/portfolio-analyze.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    rows = [row for row in (report.get("research") or {}).get("per_issuer_coverage") or [] if row.get("research_eligible")]
    identities = load_verified_identities()
    library = _AnalysisLibrary(ROOT / ".cache/reports/research", cache_root=ROOT / ".cache/invest/analyze")
    total_nav = sum(float(row.get("value_base") or 0.0) for row in rows)

    counts = Counter()
    grades = Counter()
    grade_nav = Counter()
    models = Counter()
    model_nav = Counter()
    claims_resolved = Counter()
    claims_resolved_nav = Counter()
    claims_unresolved = Counter()
    claims_unresolved_nav = Counter()
    capability_counts = {
        "basic_fundamental_research_readiness": "basic_fundamental_research_ready",
        "historical_cash_flow_analysis_readiness": "historical_cash_flow_analysis_ready",
        "enterprise_valuation_readiness": "enterprise_valuation_ready",
        "common_equity_bridge_readiness": "common_equity_bridge_ready",
        "conventional_fcff_valuation_readiness": "conventional_fcff_valuation_ready",
        "specialized_methodology_readiness": "specialized_methodology_ready",
    }
    cap_ready = Counter()
    cap_ready_nav = Counter()
    cap_applicable = Counter()
    cap_applicable_nav = Counter()
    blocker_counts = Counter()
    blocker_nav = Counter()
    recovered_observations = 0
    recovered_liabilities = 0
    recovered_claims = 0
    reit_ffo_issuers = 0
    private_rows = []
    for row in rows:
        nav_value = float(row.get("value_base") or 0.0)
        enriched = enrich_issuer_identity(row, identities)
        result = library.lookup(enriched)
        document = result.get("analysis")
        if not document:
            counts["no_analysis"] += 1
            blocker_counts["missing_compatible_analysis"] += 1
            blocker_nav["missing_compatible_analysis"] += nav_value
            private_rows.append({"issuer_id": row.get("issuer_id"), "ticker": row.get("ticker"), "analysis_ticker": None, "readiness": {"missing_compatible_analysis": True}})
            continue
        package = document.get("financial_package") or {}
        ci = package.get("company_inputs") or {}
        recovery = (
            ci.get("financial_evidence_recovery")
            if isinstance(ci.get("financial_evidence_recovery"), dict)
            else document.get("financial_evidence_recovery")
            if isinstance(document.get("financial_evidence_recovery"), dict)
            else {}
        )
        if not recovery:
            recovered, recovery = recover_frozen_financial_evidence(document, cache_root=ROOT / ".cache/invest/analyze")
            package = recovered.get("financial_package") or package
            document = recovered
        valuation = document.get("valuation") if isinstance(document.get("valuation"), dict) else {}
        completeness = assess_statement_completeness(package, valuation=valuation)
        claims = completeness.get("capital_claims") or {}
        reconciliation = completeness.get("liability_reconciliation") or {}
        publication = valuation_publication(document) if valuation else {}
        counts["matched"] += 1
        grade = str(completeness.get("balance_sheet_reconciliation_grade") or "E")
        grades[grade] += 1
        grade_nav[grade] += nav_value
        model = str(completeness.get("business_model") or "unknown")
        models[model] += 1
        model_nav[model] += nav_value
        recovered_observations += len(recovery.get("sec_facts_recovered") or [])
        recovered_liabilities += sum(1 for item in recovery.get("sec_facts_recovered") or [] if "liabil" in str(item.get("metric")))
        recovered_claims += len(recovery.get("filing_text_claim_evidence") or [])
        if (package.get("specialized_financials") or {}).get("reit_ffo_affo"):
            reit_ffo_issuers += 1
        for capability, field in capability_counts.items():
            if completeness.get(field):
                cap_ready[capability] += 1
                cap_ready_nav[capability] += nav_value
        for capability, app_field, _ready_field in (
            ("conventional_fcff_valuation_readiness", "conventional_fcff_applicable", "conventional_fcff_valuation_ready"),
            ("specialized_methodology_readiness", "specialized_methodology_applicable", "specialized_methodology_ready"),
        ):
            if completeness.get(app_field):
                cap_applicable[capability] += 1
                cap_applicable_nav[capability] += nav_value
        for claim_name in ("minority_interest", "preferred_stock", "lease_liabilities", "financial_debt", "short_term_investments"):
            claim = claims.get(claim_name) or {}
            status = str(claim.get("status") or "missing_and_unresolved")
            if status in RESOLVED_CLAIM_STATUSES:
                claims_resolved[claim_name] += 1
                claims_resolved_nav[claim_name] += nav_value
            else:
                claims_unresolved[claim_name] += 1
                claims_unresolved_nav[claim_name] += nav_value
                blocker_counts[f"claim:{claim_name}:{status}"] += 1
                blocker_nav[f"claim:{claim_name}:{status}"] += nav_value
        if grade in {"D", "E"}:
            blocker_counts[f"reconciliation_grade:{grade}"] += 1
            blocker_nav[f"reconciliation_grade:{grade}"] += nav_value
        if not completeness.get("enterprise_valuation_ready"):
            for reason in completeness.get("enterprise_valuation_missing") or []:
                blocker_counts[f"enterprise:{reason}"] += 1
                blocker_nav[f"enterprise:{reason}"] += nav_value
        if completeness.get("conventional_fcff_applicable") and not completeness.get("conventional_fcff_valuation_ready"):
            for reason in completeness.get("conventional_fcff_missing") or []:
                blocker_counts[f"fcff:{reason}"] += 1
                blocker_nav[f"fcff:{reason}"] += nav_value
        if completeness.get("specialized_methodology_applicable") and not completeness.get("specialized_methodology_ready"):
            for reason in completeness.get("specialized_methodology_missing") or []:
                blocker_counts[f"specialized:{reason}"] += 1
                blocker_nav[f"specialized:{reason}"] += nav_value
        private_rows.append(
            {
                "issuer_id": row.get("issuer_id"),
                "ticker": row.get("ticker"),
                "analysis_ticker": row.get("analysis_ticker"),
                "value_base": nav_value,
                "business_model": model,
                "reconciliation_grade": grade,
                "liability_reconciliation": reconciliation,
                "capabilities": {k: completeness.get(k) for k in capability_counts.values()},
                "enterprise_missing": completeness.get("enterprise_valuation_missing"),
                "fcff_missing": completeness.get("conventional_fcff_missing"),
                "specialized_missing": completeness.get("specialized_methodology_missing"),
                "claims": {name: {"status": (record or {}).get("status"), "value_m": (record or {}).get("value_m"), "basis": (record or {}).get("evidence_basis")} for name, record in claims.items()},
                "reconciled_checks": [check for check in completeness.get("reconciliation_checks") or [] if check.get("status") != "reconciled"],
                "publication": {key: publication.get(key) for key in ("publishable", "status", "reason")},
                "recovery": {
                    "observations": len(recovery.get("sec_facts_recovered") or []),
                    "claim_evidence": len(recovery.get("filing_text_claim_evidence") or []),
                    "specialized_reit": bool(recovery.get("specialized_reit_evidence")),
                },
                "materiality": completeness.get("materiality"),
                "equity_bridge": completeness.get("equity_bridge"),
            }
        )

    capability_payload = {}
    labels = {
        "basic_fundamental_research_readiness": "Basic fundamental research readiness",
        "financial_statement_reconciliation": "Financial statement reconciliation (independent balance-sheet)",
        "historical_cash_flow_analysis_readiness": "Historical cash-flow analysis readiness",
        "enterprise_valuation_readiness": "Enterprise valuation readiness",
        "common_equity_bridge_readiness": "Common-equity bridge readiness",
        "conventional_fcff_valuation_readiness": "Conventional FCFF valuation readiness",
        "specialized_methodology_readiness": "Specialized methodology readiness",
    }
    for key, label in labels.items():
        if key == "financial_statement_reconciliation":
            ready_count = int(sum(1 for item in private_rows if item.get("reconciliation_grade") in {"A", "B", "C"} and "liability_reconciliation" in item))
            ready_nav = float(sum(item.get("value_base", 0.0) for item in private_rows if item.get("reconciliation_grade") in {"A", "B", "C"} and "liability_reconciliation" in item))
            entry = {
                "label": label,
                "ready_issuers": ready_count,
                "ready_nav_pct_of_research_eligible_nav": _pct(ready_nav, total_nav),
                "ready_issuer_pct_of_research_eligible": _pct(ready_count, len(rows)),
            }
            for grade in ("A", "B", "C", "D", "E"):
                entry[f"grade_{grade}_issuers"] = int(grades[grade])
                entry[f"grade_{grade}_nav_pct"] = _pct(grade_nav[grade], total_nav)
            capability_payload[key] = entry
            continue
        ready_count = int(cap_ready[key])
        entry = {
            "label": label,
            "ready_issuers": ready_count,
            "ready_nav_pct_of_research_eligible_nav": _pct(cap_ready_nav[key], total_nav),
            "ready_issuer_pct_of_research_eligible": _pct(ready_count, len(rows)),
        }
        if key in {"conventional_fcff_valuation_readiness", "specialized_methodology_readiness"}:
            applicable = int(cap_applicable[key])
            entry.update(
                {
                    "applicable_issuers": applicable,
                    "applicable_nav_pct_of_research_eligible_nav": _pct(cap_applicable_nav[key], total_nav),
                    "ready_issuer_pct_of_applicable": _pct(ready_count, applicable),
                    "ready_nav_pct_of_applicable_nav": _pct(cap_ready_nav[key], cap_applicable_nav[key]),
                }
            )
        capability_payload[key] = entry

    publishable_rows = [row for row in rows if (row.get("stages") or {}).get("publishable_valuation") == "available"]
    before_detailed = baseline.get("detailed_package_coverage") or {}
    before_caps = before_detailed.get("capability_readiness") or {}
    sanitized = {
        "schema": "m7_5_2b_portfolio_readiness_v1",
        "report_path": str(report_path.relative_to(ROOT)),
        "report_as_of": report.get("as_of"),
        "research_eligible_issuers": len(rows),
        "research_eligible_nav_denominator": "research_eligible_nav",
        "before_7_5_2": {
            "reconciliation_grade_counts": before_detailed.get("reconciliation_basis_counts"),
            "capability_readiness": before_caps,
            "strict_usable_issuers": (before_detailed.get("issuer_counts") or {}).get("usable_basic_research_ready"),
            "strict_partial_issuers": (before_detailed.get("issuer_counts") or {}).get("partial_not_usable"),
            "strict_missing_issuers": (before_detailed.get("issuer_counts") or {}).get("missing_no_compatible_analysis"),
        },
        "after_7_5_2b": {
            "matched_packages": int(counts["matched"]),
            "missing_compatible_analysis": int(counts["no_analysis"]),
            "reconciliation_grades": dict(grades),
            "reconciliation_grade_nav_pct": {grade: _pct(grade_nav[grade], total_nav) for grade in ("A", "B", "C", "D", "E")},
            "business_models": dict(models),
            "business_model_nav_pct": {model: _pct(model_nav[model], total_nav) for model in models},
            "claims_resolved_issuers": dict(claims_resolved),
            "claims_resolved_nav_pct": {name: _pct(claims_resolved_nav[name], total_nav) for name in claims_resolved},
            "claims_unresolved_issuers": dict(claims_unresolved),
            "claims_unresolved_nav_pct": {name: _pct(claims_unresolved_nav[name], total_nav) for name in claims_unresolved},
            "capability_readiness": capability_payload,
            "publishable_valuations": len(publishable_rows),
            "publishable_nav_pct": _pct(sum(float(row.get("value_base") or 0.0) for row in publishable_rows), total_nav),
            "expected_return_available": sum(1 for row in rows if (row.get("stages") or {}).get("expected_return_availability") == "available"),
            "allocation_eligible": sum(1 for row in rows if (row.get("stages") or {}).get("allocation_eligibility") == "available"),
            "recovered_observation_count": recovered_observations,
            "recovered_liability_observation_count": recovered_liabilities,
            "recovered_claim_evidence_count": recovered_claims,
            "reit_ffo_affo_issuer_count": reit_ffo_issuers,
            "blocker_counts": dict(blocker_counts),
            "blocker_nav_pct": {key: _pct(value, total_nav) for key, value in blocker_nav.items()},
        },
        "attribute_notes": {
            "newly_acquired_public_documents": (
                "SEC companyfacts/submissions cached for legacy matched issuers plus 10-K text used for preferred/NCI claim evidence and REIT FFO/AFFO; no new company research."
            ),
            "recovered_existing_observations": (
                f"{recovered_observations} previously absent observations recovered from public facts/text; "
                f"{recovered_liabilities} liability observations; {recovered_claims} filing-text claim evidence items."
            ),
            "improved_normalization_extraction": (
                "cross-statement reconciliation hierarchy, current+noncurrent liability reconstruction, preferred shares "
                "issued/outstanding zero, equity-subtotal NCI, cash/investments overlap, REIT FFO/AFFO parser."
            ),
            "correct_economic_applicability": ("operating lease treatment, authorized-unissued preferred, short-term investments included in other current assets, bank/REIT model requirements."),
            "corrected_readiness_logic": (
                "method-specific enterprise/common-equity sufficiency separated from independent balance-sheet "
                "reconciliation; conventional FCFF no longer universally requires a total-liabilities presentation line "
                "when valuation inputs are verified."
            ),
        },
        "ai_calls": 0,
        "ai_cost_eur": 0.0,
    }
    out = ROOT / "docs/audit/m7_5_2b_portfolio_coverage.json"
    out.write_text(json.dumps(sanitized, indent=2) + "\n", encoding="utf-8")
    private_dir = ROOT / ".cache/audit"
    private_dir.mkdir(parents=True, exist_ok=True)
    (private_dir / "m7_5_2b_issuer_inventory.json").write_text(
        json.dumps({"schema": "m7_5_2b_private_issuer_inventory_v1", "as_of": report.get("as_of"), "issuers": private_rows}, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({k: sanitized[k] for k in ("research_eligible_issuers", "after_7_5_2b")}, indent=2)[:6000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
