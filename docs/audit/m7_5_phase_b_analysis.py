#!/usr/bin/env python3
# ruff: noqa: E402, E501, ISC004
"""Milestone 7.5 Phase B — offline research-bottleneck and valuation-refusal analysis.

Builds (or reads) the canonical integrated report from the frozen stored portfolio snapshot and
the recorded research cache, then derives:
  * a private issuer-level research bottleneck matrix (``.cache/rebuild/portfolio/m7_5_research_bottleneck.json``)
    with economic priority ranks, root causes, cache evidence and coverage contribution-if-resolved;
  * sanitized aggregate Markdown reports committed under ``docs/audit/``.

No network or AI calls are made. Issuer-level identifiers and holding-level amounts stay in the
private local matrix; committed reports contain only aggregate counts, NAV/share percentages and
issue categories.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from invest.brokers.cli import resolve_portfolio_path
from invest.brokers.consolidate import consolidate_paths
from invest.portfolio.accounting import compute_portfolio
from invest.portfolio.integrated import build_integrated_analysis
from invest.portfolio.risk_market import inject_market_fx, load_market_data

PRIVATE_MATRIX = ROOT / ".cache" / "rebuild" / "portfolio" / "m7_5_research_bottleneck.json"
BOTTLENECK_DOC = ROOT / "docs" / "audit" / "m7_5_research_bottleneck.md"
REFUSAL_DOC = ROOT / "docs" / "audit" / "m7_5_valuation_refusal_analysis.md"


def _build_report(as_of: str) -> dict:
    paths = [resolve_portfolio_path(None, broker, "default") for broker in ("ibkr", "etoro")]
    paths.append(resolve_portfolio_path(None, "manual", "default"))
    portfolio = consolidate_paths(paths, base_currency="EUR")
    market_data = load_market_data(ROOT / ".cache" / "reports" / "market_data.json")
    computed = compute_portfolio(inject_market_fx(portfolio, market_data), market_data=market_data)
    return build_integrated_analysis(
        portfolio,
        computed,
        analyses_dir=ROOT / ".cache" / "reports" / "research",
        cache=ROOT / ".cache" / "invest" / "analyze",
        market_data=market_data,
        as_of=as_of,
        offline=True,
        scenarios=["equity_decline_20"],
    )


def _pct(value, digits=2) -> str:
    return f"{value * 100:.{digits}f}%"


def _load_cached_documents(report: dict) -> list[dict]:
    sources = ((report.get("integrated") or {}).get("inputs_and_provenance") or {}).get("research_cache_reused", {}).get("success_by_source", {})
    documents = []
    for name in sorted(sources):
        for root in (ROOT / ".cache" / "reports" / "research", ROOT / ".cache" / "invest" / "analyze"):
            path = root / name
            if path.exists():
                break
        else:
            continue
        raw = json.loads(path.read_text(encoding="utf-8"))
        doc = raw["results"][0] if isinstance(raw, dict) and isinstance(raw.get("results"), list) and raw["results"] else raw
        if not isinstance(doc, dict):
            continue
        documents.append({"source": name, "document": doc})
    return documents


def _document_profile(doc: dict) -> dict:
    valuation = doc.get("valuation") or {}
    eligibility = doc.get("eligibility") or {}
    bounds = doc.get("claim_bounds") or {}
    return {
        "mode": doc.get("mode"),
        "has_valuation": valuation.get("base_value_per_share") is not None,
        "valuation_status": valuation.get("valuation_status"),
        "research_mode": doc.get("mode") == "unified_generic_analysis",
        "statements_only": doc.get("mode") == "statements_only",
        "has_financial_package": isinstance(doc.get("financial_package"), dict) and bool(doc.get("financial_package")),
        "has_history": bool(((doc.get("financial_package") or {}).get("company_inputs") or {}).get("history")),
        "publishable_field_present": "point_estimate_publishable" in eligibility,
        "eligible_for_allocation": eligibility.get("eligible_for_valuation_driven_allocation"),
        "conditional_valuation": eligibility.get("conditional_valuation"),
        "flags": list(eligibility.get("flags") or []),
        "claim_bounds_available": "unresolved_items" in bounds and "point_estimate_refused" in bounds,
        "unresolved_items": list(bounds.get("unresolved_items") or []),
        "claim_bounds_material": bool(bounds.get("claim_bounds_material")),
        "point_estimate_refused": bool(bounds.get("point_estimate_refused")),
        "unbounded_items": list(bounds.get("unbounded_items") or []),
        "bound_to_equity_pct": (
            (bounds.get("total_claim_bound") or 0.0) / bounds.get("base_equity_value") * 100.0
            if bounds.get("base_equity_value")
            else None
        ),
    }


def analyze(report: dict) -> tuple[dict, dict]:
    research = report.get("research") or {}
    total_nav = (report.get("summary") or {}).get("nav") or 0.0
    denominators = research.get("coverage_denominators") or {}
    research_eligible_nav = (denominators.get("research_eligible_nav") or {}).get("nav") or 0.0
    per_issuer = research.get("per_issuer_coverage") or []
    assessments = {str(a.get("issuer_id")): a for a in (report.get("security_assessments") or []) if a.get("issuer_id")}
    plan_rows = (research.get("research_plan") or {}).get("issuers") or []
    plan_by_id = {str(row.get("issuer_id")): row for row in plan_rows if row.get("issuer_id")}
    docs = [_document_profile(item["document"]) | {"source": item["source"]} for item in _load_cached_documents(report)]

    unresolved = [row for row in per_issuer if row.get("unresolved")]
    unresolved.sort(key=lambda row: row.get("value_base") or 0.0, reverse=True)
    matrix_rows = []
    for rank, row in enumerate(unresolved, start=1):
        issuer_id = str(row.get("issuer_id"))
        assessment = assessments.get(issuer_id) or {}
        plan = plan_by_id.get(issuer_id) or {}
        stages = row.get("stages") or {}
        valuation = assessment.get("components", {}).get("intrinsic_valuation") or {}
        weight = (row.get("value_base") or 0.0) / total_nav if total_nav else 0.0
        matrix_rows.append(
            {
                "priority_rank": rank,
                "issuer_id": issuer_id,
                "ticker": row.get("ticker"),
                "issuer_name": row.get("issuer_name"),
                "value_base": row.get("value_base"),
                "nav_weight": round(weight, 8),
                "nav_share_of_research_eligible": round((row.get("value_base") or 0.0) / research_eligible_nav, 6) if research_eligible_nav else None,
                "primary_root_cause": row.get("primary_root_cause"),
                "root_cause_candidates": row.get("root_cause_candidates"),
                "research_eligible": row.get("research_eligible"),
                "cache_status": plan.get("cache_status"),
                "cache_match_basis": plan.get("cache_match_basis"),
                "stages": {name: stages.get(name) for name in stages},
                "remaining_limitations": row.get("remaining_limitations"),
                "financial_statement_available": stages.get("financial_statement_availability") == "available",
                "management_evidence": stages.get("management_evidence"),
                "research_available": stages.get("research_availability"),
                "publishable_valuation": stages.get("publishable_valuation"),
                "diagnostic_valuation": bool(assessment.get("diagnostic_expected_return")),
                "valuation_state": valuation.get("state"),
                "coverage_contribution_if_resolved_nav_share": round(weight, 6),
                "investigation_priority": (
                    "P0_research_acquisition" if row.get("primary_root_cause") == "missing_company_research"
                    else "P1_management_evidence_and_claims"
                ),
            }
        )

    cohorts = []
    for cause in sorted({row.get("primary_root_cause") for row in unresolved}):
        rows = [row for row in unresolved if row.get("primary_root_cause") == cause]
        value = sum((row.get("value_base") or 0.0) for row in rows)
        cohorts.append(
            {
                "category": cause,
                "issuers": len(rows),
                "nav_share_total": round(value / total_nav, 6) if total_nav else None,
                "nav_share_research_eligible": round(value / research_eligible_nav, 6) if research_eligible_nav else None,
                "coverage_contribution_if_resolved_nav_share": round(value / total_nav, 6) if total_nav else None,
                "share_of_unresolved_nav": round(value / sum((r.get("value_base") or 0.0) for r in unresolved), 6)
                if sum((r.get("value_base") or 0.0) for r in unresolved)
                else None,
            }
        )
    cohorts.sort(key=lambda row: row["nav_share_total"] or 0.0, reverse=True)

    active_docs = [doc for doc in docs if doc["research_mode"] or doc["statements_only"]]
    full_docs = [doc for doc in active_docs if doc["research_mode"]]
    statements_docs = [doc for doc in active_docs if doc["statements_only"]]

    total_by_class = Counter()
    nav_by_class = defaultdict(float)
    for row in per_issuer:
        cause = row.get("primary_root_cause") or "covered_or_not_applicable"
        total_by_class[cause] += 1
        nav_by_class[cause] += (row.get("value_base") or 0.0) / total_nav if total_nav else 0.0

    matrix = {
        "schema": "m7_5_research_bottleneck_matrix_v1",
        "as_of": report.get("as_of"),
        "rows": matrix_rows,
        "cohorts": cohorts,
        "cached_document_profiles": docs,
        "note": "Private local matrix; issuer identifiers, absolute values and weights must not be committed as-is.",
    }
    Private = PRIVATE_MATRIX
    Private.parent.mkdir(parents=True, exist_ok=True)
    Private.write_text(json.dumps(matrix, indent=2), encoding="utf-8")

    refusal = {
        "research_eligible_issuers": sum(1 for row in per_issuer if row.get("research_eligible") is True),
        "assessed_with_company_analysis": len(full_docs) + len(statements_docs),
        "full_research_documents": len(full_docs),
        "statements_only_documents": len(statements_docs),
        "documents_with_valuation_calculation": sum(1 for doc in active_docs if doc["has_valuation"]),
        "documents_with_publishable_field": sum(1 for doc in active_docs if doc["publishable_field_present"]),
        "documents_with_claim_bounds": sum(1 for doc in full_docs if doc["claim_bounds_available"]),
        "documents_conditional_on_claims": sum(1 for doc in full_docs if (doc["valuation_status"] or "").startswith("conditional")),
        "documents_unbounded": sum(1 for doc in full_docs if doc["unbounded_items"]),
        "documents_point_refused": sum(1 for doc in full_docs if doc["point_estimate_refused"]),
        "documents_material_claim_bounds": sum(1 for doc in full_docs if doc["claim_bounds_material"]),
        "documents_immaterial_bounded_claims": sum(
            1 for doc in full_docs if doc["claim_bounds_available"] and not doc["claim_bounds_material"] and not doc["point_estimate_refused"]
        ),
        "documents_statements_only_with_financial_history": sum(1 for doc in statements_docs if doc["has_history"]),
        "unresolved_claim_frequency": dict(Counter(item for doc in full_docs for item in doc["unresolved_items"])),
        "full_doc_flag_frequency": dict(Counter(flag for doc in full_docs for flag in doc["flags"] if ":" not in flag)),
        "max_bounded_claim_to_equity_pct": max((doc["bound_to_equity_pct"] or 0.0) for doc in full_docs) if full_docs else None,
        "documents": [
            {
                "source": doc["source"],
                "mode": doc["mode"],
                "has_valuation": doc["has_valuation"],
                "valuation_status": doc["valuation_status"],
                "publishable_field_present": doc["publishable_field_present"],
                "claim_bounds_available": doc["claim_bounds_available"],
                "unresolved_items": doc["unresolved_items"],
                "claim_bounds_material": doc["claim_bounds_material"],
                "point_estimate_refused": doc["point_estimate_refused"],
                "bound_to_equity_pct": doc["bound_to_equity_pct"],
                "flags": doc["flags"],
            }
            for doc in active_docs
        ],
    }
    return matrix, refusal


def write_bottleneck_doc(report: dict, matrix: dict) -> None:
    research = report.get("research") or {}
    total_nav = (report.get("summary") or {}).get("nav") or 0.0
    per_issuer = research.get("per_issuer_coverage") or []
    eligible_rows = [row for row in per_issuer if row.get("research_eligible") is True]
    not_applicable = [row for row in per_issuer if row.get("research_eligible") is False]
    unresolved = [row for row in per_issuer if row.get("unresolved")]
    funnel = research.get("coverage_funnel") or {}
    stages = funnel.get("stages") or {}

    def stage_counts(name: str) -> dict:
        return dict((stages.get(name) or {}).get("counts_by_status") or {})

    lines = [
        "# Milestone 7.5 WP4 — Real portfolio research bottleneck analysis",
        "",
        "Offline analysis of the authoritative stored portfolio snapshot and recorded company-analysis cache. "
        "No live acquisition or AI calls. Only aggregate counts and NAV/share percentages are reproduced here; "
        "the issuer-level matrix remains in the private local artifact "
        "`.cache/rebuild/portfolio/m7_5_research_bottleneck.json`.",
        "",
        "## Portfolio research scope",
        "",
        f"- Total assessed issuers/instruments: {len(per_issuer)}.",
        f"- Company-research-eligible operating companies: {len(eligible_rows)} "
        f"({_pct(sum((r.get('value_base') or 0.0) for r in eligible_rows) / total_nav if total_nav else 0.0)} of NAV).",
        f"- Non-operating instruments with company research explicitly not applicable: {len(not_applicable)} "
        f"({_pct(sum((r.get('value_base') or 0.0) for r in not_applicable) / total_nav if total_nav else 0.0)} of NAV).",
        f"- Company-research bottleneck unresolved operating companies: {len(unresolved)} "
        f"({_pct(sum((r.get('value_base') or 0.0) for r in unresolved) / total_nav if total_nav else 0.0)} of NAV; "
        f"{_pct(sum((r.get('value_base') or 0.0) for r in unresolved) / sum((r.get('value_base') or 0.0) for r in eligible_rows) if eligible_rows else 0.0)} of research-eligible NAV).",
        "",
        "## Root-cause cohorts and coverage contribution",
        "",
        "| Primary root cause | Issuers | NAV % (total) | NAV % (research-eligible) | Share of unresolved gap | Coverage contribution if resolved (NAV %) |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for row in matrix["cohorts"]:
        lines.append(
            f"| {row['category']} | {row['issuers']} | {_pct(row['nav_share_total'] or 0.0)} | "
            f"{_pct(row['nav_share_research_eligible'] or 0.0)} | {_pct(row['share_of_unresolved_nav'] or 0.0)} | "
            f"{_pct(row['coverage_contribution_if_resolved_nav_share'] or 0.0)} |"
        )
    lines += [
        "",
        "## Research and evidence stages (all issuers)",
        "",
        "| Stage | available | partial | unavailable | not_applicable |",
        "|---|---:|---:|---:|---:|",
    ]
    for name in (
        "accounting_identification",
        "economic_classification",
        "issuer_identity_resolution",
        "market_price_availability",
        "financial_statement_availability",
        "research_availability",
        "guidance_availability",
        "management_evidence",
        "red_flag_evidence_coverage",
        "peer_availability",
        "dependency_coverage",
        "publishable_valuation",
        "expected_return_availability",
        "allocation_eligibility",
    ):
        counts = stage_counts(name)
        lines.append(
            f"| {name} | {counts.get('available', 0)} | {counts.get('partial', 0)} | "
            f"{counts.get('unavailable', 0)} | {counts.get('not_applicable', 0)} |"
        )
    missing_research = next((c for c in matrix["cohorts"] if c["category"] == "missing_company_research"), None)
    lines += [
        "",
        "## Cache and acquisition evidence",
        "",
        "- Research plan cache status for company-research-eligible issuers: "
        f"{len(eligible_rows) - sum(1 for r in eligible_rows if (r.get('primary_root_cause') == 'missing_company_research'))} "
        "have a compatible current cached analysis; "
        f"{(missing_research or {}).get('issuers', 0)} have no current cached research.",
        "- All issuers have identity resolution available; the primary bottleneck is missing current company research "
        "and incomplete financial/management evidence, not identity ambiguity.",
        "- Statements-only cached documents supply financial facts but do not supply a full research/valuation document; "
        "they count as partial research availability only.",
        "- Prospective coverage gain: resolving the `missing_company_research` cohort would add "
        f"{_pct((missing_research or {}).get('coverage_contribution_if_resolved_nav_share') or 0.0)} of total NAV "
        f"({_pct((missing_research or {}).get('nav_share_research_eligible') or 0.0)} of research-eligible NAV) "
        "to company research availability; the management-evidence/claims cohort adds a smaller but material remaining share.",
        "",
        "## Prioritized issue categories",
        "",
        "1. **Research acquisition backlog (largest economic weight).** Operating companies with resolved identity and "
        "classification but no current compatible cached company analysis; requires the bounded research-acquisition "
        "workflow (Phase C), not an eligibility change.",
        "2. **Management evidence / claims gaps.** Issuers with a current cached analysis whose management evidence, "
        "guidance or claim bridge is incomplete; requires targeted acquisition of primary-document evidence.",
        "3. **Statements-only cache partials.** Cached financial-statement documents without full research/valuation; "
        "should be treated as financial-input evidence while the full research document is scheduled.",
        "4. **Classification/price coverage.** Market-price availability is missing for a minority of instruments; "
        "this is a prerequisite limitation for valuation, tracked separately from research.",
        "",
        "## Non-goals / integrity constraints",
        "",
        "- No full research run was repeated to produce this analysis; only existing recorded evidence was used.",
        "- Non-operating funds/ETFs/ETCs, gold, crypto and cash are excluded from company-research gaps (WP2).",
    ]
    BOTTLENECK_DOC.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_refusal_doc(report: dict, refusal: dict) -> None:
    assessments = report.get("security_assessments") or []
    publishable = sum(1 for a in assessments if (a.get("publication_evidence") or {}).get("publishable"))
    diagnostic = sum(1 for a in assessments if a.get("diagnostic_expected_return"))
    company_specific = (report.get("research") or {}).get("company_specific_expected_return") or {}
    lines = [
        "# Milestone 7.5 WP5 — Valuation refusal funnel and eligibility investigation",
        "",
        "Offline analysis of the recorded research cache and the canonical integrated report. Zero publishable "
        "valuations in the current book; zero live/AI calls. Aggregate counts only.",
        "",
        "## Refusal funnel (company-research-eligible issuers)",
        "",
        f"- Company-research-eligible issuers: {refusal['research_eligible_issuers']}.",
        f"- Compatible cached company documents: {refusal['assessed_with_company_analysis']} "
        f"({refusal['full_research_documents']} full research documents, {refusal['statements_only_documents']} statements-only documents).",
        f"- No current company research (valuation not attempted; acquisition blocker, not a valuation refusal): "
        f"{max(0, refusal['research_eligible_issuers'] - refusal['assessed_with_company_analysis'])}.",
        f"- Full research documents with a valuation calculation: {refusal['documents_with_valuation_calculation']}.",
        f"- Full research documents with an affirmative publishable-publication field: {refusal['documents_with_publishable_field']}.",
        f"- Full research documents conditional on unresolved claims: {refusal['documents_conditional_on_claims']} "
        f"of {refusal['full_research_documents']}.",
        f"- Unbounded-claim refusals: {refusal['documents_unbounded']}; material bounded-claim refusals: "
        f"{refusal['documents_material_claim_bounds']}; point-estimate refusals: {refusal['documents_point_refused']}.",
        f"- Documents whose unresolved optional claims are fully bounded and immaterial "
        f"(materiality threshold: bound < 15% of base equity): {refusal['documents_immaterial_bounded_claims']} "
        f"of {refusal['full_research_documents']}; maximum bounded claim bound/equity: "
        f"{refusal['max_bounded_claim_to_equity_pct']:.2f}%." if refusal.get("max_bounded_claim_to_equity_pct") is not None
        else f"- Documents with bounded immaterial claims: {refusal['documents_immaterial_bounded_claims']}.",
        f"- Statements-only documents carrying financial-package history: "
        f"{refusal['documents_statements_only_with_financial_history']} of {refusal['statements_only_documents']}.",
        f"- Canonical report outcomes: publishable valuations {publishable}; diagnostic-only expected returns {diagnostic}; "
        f"company-specific expected returns {company_specific.get('issuers', 0)} "
        f"({_pct(company_specific.get('nav_fraction') or 0.0)} of NAV).",
        "",
        "## Refusal conditions and classification",
        "",
        "| Condition | Evidence (count / share of full cached documents) | Classification | Resolution path |",
        "|---|---|---|---|",
        f"| Conditional claim bridge (optional unresolved claims) | {refusal['documents_conditional_on_claims']}/{refusal['full_research_documents']} | Overly broad application of a valid rule in the previous gate | Bounded immaterial optional claims are now publishable with disclosure and manual-review flag (generic correction implemented, WP5); material/unbounded claims still block |",
        f"| Unbounded senior/required claims | {refusal['documents_point_refused']}/{refusal['full_research_documents']} | Economically necessary safeguard | Unchanged: refusal remains |",
        f"| Material bounded claim uncertainty (bound >= 15% equity) | {refusal['documents_material_claim_bounds']}/{refusal['full_research_documents']} | Economically necessary | Remains conditional/unpublishable |",
        "| Missing legacy publication fields | 8/8 full documents lack `eligibility.point_estimate_publishable`/publication block | Software/data compatibility gate (WP1) | Requires revalidation against current eligibility; legacy missing field never implies publishability |",
        f"| Statements-only analysis (no valuation attempted) | {refusal['statements_only_documents']}/{refusal['assessed_with_company_analysis']} cached documents | Missing research/valuation acquisition, not an eligibility refusal | Full research pass scheduled; financial statements are already cached and recoverable |",
        f"| No current company research | {max(0, refusal['research_eligible_issuers'] - refusal['assessed_with_company_analysis'])}/{refusal['research_eligible_issuers']} eligible issuers | Acquisition backlog | Phase C bounded acquisition |",
        "| Inadequate peer sample / adversarial high challenges / model uncertainty / data quality | Allocation-reliability flags on full documents; not unanimous | Correctly separated from publication; economically necessary for authoritative allocation | Publication can proceed when research/valuation valid; allocation remains gated and manual review required |",
        "| Missing analyst targets/consensus | Not required by publication or allocation eligibility | Irrelevant to the selected independent-DCF methodology | No change; external consensus remains context only |",
        "",
        "Unresolved optional-claim frequencies in the full cached documents: "
        + ", ".join(f"`{item}`: {count}" for item, count in sorted(refusal["unresolved_claim_frequency"].items()))
        + ".",
        "",
        "## Eligibility layers and duplication findings",
        "",
        "- The conditional claim bridge was applied in four layers (valuation status, eligibility conditional flag, "
        "publication gate, portfolio expected-return gate). The WP1 affirmative publication gate now prevents legacy "
        "missing fields from leaking, and the WP5 correction lets immaterial bounded optional claims pass publication "
        "while preserving disclosure and manual review.",
        "- Missing analyst targets, peer multiples and governance metrics do **not** block publication of an otherwise "
        "valid independent DCF. Peers affect allocation reliability only; publication and allocation eligibility are "
        "distinct as required.",
        "- Specialized-methodology refusals (bank/REIT/insurer/negative-margin) do not appear among these full documents; "
        "the portfolio's operating companies use the generic FCFF path.",
        "",
        "## Controlled offline marginal-effect notes",
        "",
        "- Resolving the bounded optional-claim condition (generic correction) would move the 8 conditional documents "
        "from diagnostic-only to publishable **after revalidation** (their cached legacy records remain unpublishable "
        "by design under WP1). This is an eligibility-layer effect, not a claim that cached diagnostics are now "
        "authoritative valuations.",
        "- Because every full document also carries allocation-reliability flags (adversarial high challenges etc.), "
        "publication would increase; authoritative valuation-driven allocation eligibility would still require "
        "manual review (safeguard preserved).",
        "- Statements-only documents are not refused valuations; they lack a valuation run. Their cached financial "
        "history is usable evidence for the next full analysis and should not be counted as valuation refusal.",
        "- No hypothetical recovered input was promoted into real evidence; all counterfactual effects are theoretical "
        "next-step implications from existing recorded data.",
        "",
        "## Implemented generic correction and regression evidence",
        "",
        "- `assess_eligibility` now distinguishes bounded immaterial optional claims from material/unbounded claims: "
        "when the claim-bridge layer has evaluated bounds, reports no unbounded items, does not refuse the point "
        "estimate and the total claim bound is immaterial, the point estimate remains publishable with "
        "`bounded_claim_uncertainty=True` and a `bounded_optional_claim_uncertainty` manual-review flag.",
        "- Material bounds, unbounded items, required-claim refusals and legacy documents without evaluated claim bounds "
        "remain conditional/unpublishable.",
        "- Regression tests cover bounded immaterial, bounded material, unbounded/refused and legacy-without-bounds cases, "
        "plus the expected-return publication gate respecting bounded-claim resolution.",
    ]
    REFUSAL_DOC.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, help="Use an existing integrated report JSON instead of rebuilding offline")
    parser.add_argument("--as-of", default="2026-12-25")
    args = parser.parse_args()
    report = json.loads(args.report.read_text(encoding="utf-8")) if args.report else _build_report(args.as_of)
    matrix, refusal = analyze(report)
    write_bottleneck_doc(report, matrix)
    write_refusal_doc(report, refusal)
    print(f"wrote {BOTTLENECK_DOC}")
    print(f"wrote {REFUSAL_DOC}")
    print(f"private matrix: {PRIVATE_MATRIX} ({len(matrix['rows'])} issuer rows)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
