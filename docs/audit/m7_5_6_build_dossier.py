#!/usr/bin/env python3
"""Build the private integrated investment-research dossier for Milestone 7.5.6.

Aggregates the production portfolio report, effective cached research documents and generated
company reports into a single private Markdown/JSON dossier under
``.cache/reports/portfolio/7_5_6/``. Contains public issuer information plus private portfolio
context; never commit the output.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "docs" / "audit"))

import m7_5_6_common as common  # noqa: E402


def _unwrap(raw) -> dict:
    if isinstance(raw, dict) and isinstance(raw.get("results"), list) and raw["results"]:
        return raw["results"][0]
    return raw if isinstance(raw, dict) else {}


def _statements(claims, limit=3) -> list[str]:
    out = []
    for item in claims or []:
        if isinstance(item, dict):
            statement = str(item.get("statement") or item.get("claim") or "").strip()
            if statement:
                out.append(statement)
        elif isinstance(item, str) and item.strip():
            out.append(item.strip())
        if len(out) >= limit:
            break
    return out


def _assessment_for(report: dict, issuer_id: str) -> dict:
    for row in report.get("security_assessments") or []:
        if str(row.get("issuer_id")) == issuer_id:
            return row
    return {}


def _expected_return_for(report: dict, issuer_id: str) -> dict:
    for row in ((report.get("integrated") or {}).get("expected_returns") or {}).get("rows") or []:
        if str(row.get("issuer_id")) == issuer_id:
            return row
    return {}


def build_dossier(report: dict) -> dict:
    analysis = common.build_private_analysis(report, include_acquisition=False)
    sections = []
    for row in analysis["readiness"]["eligible_rows"]:
        if row.get("mode") != "full_research":
            continue
        issuer_id = str(row.get("issuer_id") or "")
        path_value = row.get("cache_source_path")
        source_path = Path(path_value) if path_value else None
        if source_path and not source_path.is_absolute():
            source_path = ROOT / source_path
        doc = _unwrap(json.loads(source_path.read_text(encoding="utf-8"))) if source_path and source_path.exists() else {}
        if doc:
            try:
                from invest.redflags.portfolio_service import _revalidated_cached_analysis  # local import

                doc = _revalidated_cached_analysis(doc, cache_root=ROOT / ".cache" / "invest" / "analyze")
            except Exception:  # pragma: no cover - dossier fallback uses the stored document
                pass
        research = doc.get("research") or {}
        valuation = doc.get("valuation") or {}
        forecast = doc.get("forecast") or {}
        dependencies = doc.get("dependencies") or {}
        assessment = _assessment_for(report, issuer_id)
        expected_return = _expected_return_for(report, issuer_id)
        adversarial = forecast.get("adversarial_review") or {}
        management = research.get("management_and_governance") or {}
        guidance = research.get("management_guidance_and_accuracy") or {}
        red_flags = research.get("red_flags") or []
        risk_items = [
            f"{item.get('name') or item.get('category') or 'flag'}: {str(item.get('consequence') or item.get('reason') or item.get('statement') or '')[:180]}"
            for item in red_flags[:5]
            if isinstance(item, dict)
        ]
        dependency_rows = []
        for edge in (dependencies.get("dependencies") or [])[:6]:
            if not isinstance(edge, dict):
                continue
            dependency_rows.append(
                {
                    "mechanism": edge.get("mechanism") or edge.get("description") or edge.get("edge_id"),
                    "quantified": bool(edge.get("quantified")),
                    "estimation_method": edge.get("estimation_method") or edge.get("method"),
                    "financial_line": edge.get("financial_line"),
                    "evidence_ids": edge.get("evidence_ids") or [],
                }
            )
        gaps = []
        for item in (research.get("unknowns") or [])[:6]:
            text = str(item).strip()
            if text and text not in gaps:
                gaps.append(text[:240])
        for item in row.get("remaining_limitations") or []:
            text = str(item).strip()
            if text and text not in gaps:
                gaps.append(text[:240])
        dimensions = assessment.get("decision_dimensions") or {}
        blockers = assessment.get("blocker_explanations") or []
        company_report_path = ROOT / ".cache" / "reports" / "portfolio" / "7_5_6" / "company_reports" / f"{row.get('ticker')}.md"
        section = {
            "issuer_id": issuer_id,
            "issuer_name": row.get("issuer_name"),
            "ticker": row.get("ticker"),
            "sector": row.get("sector"),
            "industry": row.get("industry"),
            "business_model": row.get("business_model_classification"),
            "canonical_archetype": (research.get("business_model") or {}).get("canonical_archetype"),
            "company_report": str(company_report_path.relative_to(ROOT)) if company_report_path.exists() else None,
            "thesis": _statements(research.get("synthesis_claims"), 4) or _statements((research.get("business_model") or {}).get("claims"), 3),
            "counter_thesis": adversarial.get("strongest_counter_thesis") or "",
            "opportunities": [
                f"{sid}: value {item.get('value_per_share')} vs base {valuation.get('base_value_per_share')}"
                for sid, item in (valuation.get("scenarios") or {}).items()
                if sid == "bull" and isinstance(item, dict)
            ],
            "risks": risk_items
            + [f"adversarial[{c.get('assumption_metric')}]: {str(c.get('challenge') or '')[:200]}" for c in adversarial.get("material_challenges") or [] if isinstance(c, dict)][:4],
            "management_governance": _statements(management.get("claims"), 3),
            "guidance": {
                "evidence_count": guidance.get("guidance_evidence_count"),
                "commitment_count": guidance.get("structured_commitment_count"),
                "credibility": guidance.get("credibility") or guidance.get("hit_rate"),
            },
            "dependencies": dependency_rows,
            "research_gaps": gaps[:8],
            "valuation": {
                "status": row.get("valuation_status"),
                "publishable": (row.get("publication_evidence") or {}).get("publishable"),
                "base_value_per_share": valuation.get("base_value_per_share"),
                "market_price": row.get("market_price"),
                "upside_downside_pct": valuation.get("base_upside_downside_pct"),
                "valuation_currency": valuation.get("valuation_currency") or row.get("valuation_currency"),
                "methods": [
                    {"template_id": method.get("template_id"), "value_per_share": (method.get("outputs") or {}).get("value_per_share"), "applicable": method.get("applicable")}
                    for method in valuation.get("methods") or []
                    if isinstance(method, dict)
                ],
                "wacc": (valuation.get("cost_of_capital") or {}).get("wacc") or row.get("wacc"),
                "terminal_growth": row.get("terminal_growth") or ((forecast.get("assumptions_fixture") or {}).get("terminal_growth")),
                "assumptions": [
                    {
                        "metric": a.get("metric"),
                        "values": a.get("values"),
                        "provenance": a.get("provenance"),
                        "confidence": a.get("confidence"),
                        "rationale": str(a.get("rationale") or "")[:220],
                    }
                    for a in (forecast.get("assumptions") or [])
                    if isinstance(a, dict) and a.get("metric") in {"revenue_growth", "ebit_margin", "cash_tax_rate", "capex_pct_revenue", "nwc_pct_incremental_revenue", "share_dilution_pct"}
                ],
            },
            "expected_return": {
                "expected_return": expected_return.get("expected_return_annual", expected_return.get("expected_return")),
                "basis": expected_return.get("return_basis") or expected_return.get("expected_return_basis"),
                "canonical_basis": expected_return.get("canonical_return_basis"),
                "downside": expected_return.get("downside"),
                "upside": expected_return.get("upside"),
                "distribution_available": expected_return.get("distribution_available"),
                "distribution_state": expected_return.get("distribution_state"),
                "distribution_basis": expected_return.get("distribution_basis"),
            },
            "eligibility": {
                "dimensions": dimensions,
                "publication": row.get("publication_evidence"),
                "allocation_eligible": row.get("allocation_eligibility"),
                "blockers": [
                    {
                        "code": b.get("code"),
                        "category": b.get("category"),
                        "summary": b.get("summary"),
                        "minimum_additional_evidence": b.get("minimum_additional_evidence"),
                    }
                    for b in blockers[:8]
                    if isinstance(b, dict)
                ],
            },
        }
        sections.append(section)
    return {
        "schema": "m7_5_6_investment_research_dossier_v1",
        "as_of": report.get("as_of"),
        "company_count": len(sections),
        "companies": sections,
    }


def render_markdown(dossier: dict) -> str:
    lines = [
        "# Milestone 7.5.6 — Private integrated investment research dossier",
        "",
        (
            f"Analytical cutoff: {dossier.get('as_of')}. Full-research companies: {dossier.get('company_count')}. "
            "Generated from the production portfolio report and effective cached research documents; "
            "private portfolio context — do not commit."
        ),
        "",
    ]
    for company in dossier["companies"]:
        lines.append(f"## {company.get('issuer_name') or company.get('issuer_id')} ({company.get('ticker')})")
        lines.append(f"- Business: {company.get('business_model')} (canonical: {company.get('canonical_archetype')}); sector: {company.get('sector') or 'n/a'}")
        valuation = company.get("valuation") or {}
        lines.append(
            f"- Valuation: base {valuation.get('base_value_per_share')} {valuation.get('valuation_currency') or ''} vs market {valuation.get('market_price')} "
            f"({valuation.get('upside_downside_pct')}%); status {valuation.get('status')}; publishable {valuation.get('publishable')}; "
            f"WACC {valuation.get('wacc')}; terminal growth {valuation.get('terminal_growth')}"
        )
        er = company.get("expected_return") or {}
        lines.append(
            f"- Expected return: {er.get('expected_return')} ({er.get('basis') or er.get('canonical_basis')}); "
            f"bounds {er.get('downside')} / {er.get('upside')}; distribution {er.get('distribution_available')} "
            f"({er.get('distribution_state') or er.get('distribution_basis')})"
        )
        if company.get("thesis"):
            lines.append("- Investment thesis / company-specific facts:")
            lines.extend(f"  - {item}" for item in company["thesis"])
        if company.get("counter_thesis"):
            lines.append(f"- Strongest counter-thesis: {company['counter_thesis']}")
        if company.get("risks"):
            lines.append("- Principal risks:")
            lines.extend(f"  - {item}" for item in company["risks"])
        if company.get("opportunities"):
            lines.append("- Opportunities/scenario support:")
            lines.extend(f"  - {item}" for item in company["opportunities"])
        if company.get("management_governance"):
            lines.append("- Management and governance:")
            lines.extend(f"  - {item}" for item in company["management_governance"])
        lines.append(
            f"- Guidance: evidence {((company.get('guidance') or {}).get('evidence_count'))}, "
            f"commitments {((company.get('guidance') or {}).get('commitment_count'))}, credibility {((company.get('guidance') or {}).get('credibility'))}"
        )
        if company.get("dependencies"):
            lines.append("- Material economic dependencies:")
            for edge in company["dependencies"]:
                lines.append(f"  - {edge.get('mechanism')} (quantified={edge.get('quantified')}, method={edge.get('estimation_method')}, line={edge.get('financial_line')})")
        else:
            lines.append("- Material economic dependencies: none quantitatively compiled; qualitative exposures remain in the research dossier.")
        if company.get("research_gaps"):
            lines.append("- Information still worth acquiring / gaps ranked:")
            lines.extend(f"  - {item}" for item in company["research_gaps"])
        eligibility = company.get("eligibility") or {}
        lines.append(f"- Publication: {eligibility.get('publication')}; allocation eligible: {eligibility.get('allocation_eligible')}")
        for blocker in eligibility.get("blockers") or []:
            lines.append(f"  - Blocker {blocker.get('code')} [{blocker.get('category')}]: {blocker.get('summary')}; minimum evidence: {blocker.get('minimum_additional_evidence')}")
        if company.get("company_report"):
            lines.append(f"- Detailed company report: `{company.get('company_report')}`")
        lines.append("")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", default=str(ROOT / ".cache" / "reports" / "portfolio" / "7_5_6" / "portfolio-analyze.json"))
    parser.add_argument("--out-dir", default=str(ROOT / ".cache" / "reports" / "portfolio" / "7_5_6"))
    args = parser.parse_args()
    report = json.loads(Path(args.report).read_text(encoding="utf-8"))
    dossier = build_dossier(report)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "investment_research_dossier.json").write_text(json.dumps(dossier, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (out_dir / "investment_research_dossier.md").write_text(render_markdown(dossier), encoding="utf-8")
    print(f"wrote dossier for {dossier['company_count']} full-research companies to {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
