"""Milestone 7.2E-J — red-flag service orchestration and reporting.

Builds a :class:`CompanyContext` from a normalized input dict, runs the rule registry, the
guidance ledger and thesis assessment, integrates consequences, and renders text / JSON /
Markdown reports. The input dict is the same shape a M4 company-analysis result or a saved
fixture provides, so the service is deterministic and reproducible offline while remaining
wirable to live research.
"""
# pylint: disable=missing-function-docstring, missing-class-docstring, import-outside-toplevel, too-many-arguments, too-few-public-methods, too-many-instance-attributes, too-many-boolean-expressions, invalid-name, redefined-outer-name, chained-comparison, unused-argument, line-too-long

from __future__ import annotations

from .context import CompanyContext
from .engine import evaluate_all, summarise
from .integration import consequence_model, issuer_assessment, portfolio_red_flag_summary
from .ledger import evaluate_commitments, ledger_findings
from .registry import build_default_registry

CATEGORY_SECTIONS = {
    "accounting_and_financial_quality": "Accounting & financial quality",
    "management_and_governance": "Management & governance",
    "capital_allocation": "Capital allocation",
    "guidance_and_promises": "Guidance & promises",
    "business_and_competitive": "Business & competitive",
    "investment_thesis": "Investment thesis",
}


def build_context(payload: dict) -> CompanyContext:
    """Build a CompanyContext from a normalized dict (fixture / M4 result)."""
    return CompanyContext(
        issuer_id=payload["issuer_id"],
        industry=payload.get("industry"),
        segments=payload.get("segments", []),
        facts=payload.get("facts", {}),
        prior_facts=payload.get("prior_facts", {}),
        history=payload.get("history", {}),
        metrics=payload.get("metrics", {}),
        peers=payload.get("peers", {}),
        governance=payload.get("governance", {}),
        guidance=payload.get("guidance", {}),
        capital=payload.get("capital", {}),
        dependencies=payload.get("dependencies", {}),
        conditions=payload.get("conditions", {}),
        business=payload.get("business", {}),
        evidence=payload.get("evidence", {}),
        as_of=payload.get("as_of"),
        period_end=payload.get("period_end"),
        extra=payload.get("extra", {}),
    )


def run_red_flags(payload: dict, *, category_filter: str | None = None) -> dict:
    """Evaluate rules (+ ledger + thesis) and return findings, summary and consequences."""
    ctx = build_context(payload)
    findings = evaluate_all(ctx, build_default_registry())
    # Guidance ledger findings (if commitments supplied).
    commitments = payload.get("commitments") or (payload.get("guidance") or {}).get("commitments") or []
    if commitments:
        ledger = evaluate_commitments(commitments)
        findings.extend(ledger_findings(ledger, ctx.issuer_id))
    else:
        ledger = None
    if category_filter:
        findings = [f for f in findings if f.category == category_filter]
    consequence = consequence_model(findings)
    assessment = issuer_assessment(findings, covered=True)
    return {
        "issuer_id": ctx.issuer_id,
        "as_of": ctx.as_of,
        "industry": ctx.industry,
        "findings": findings,
        "findings_dict": [f.to_dict() for f in findings],
        "summary": summarise(findings),
        "consequence": consequence,
        "assessment": assessment,
        "ledger": ledger,
    }


def render_text(result: dict) -> str:
    lines = [f"Red flags — {result['issuer_id']} (as of {result.get('as_of')}, industry {result.get('industry')})"]
    s = result["summary"]
    lines.append(f"- {s['total']} findings: {s['by_status']}; highest severity {s['highest_severity']}")
    pe = result["consequence"]["purchase_eligibility"]
    lines.append(f"- Purchase eligibility: allowed={pe['automatic_purchase_allowed']}, manual review={pe['requires_manual_review']}, blocking={pe['blocking_causes']}")
    by_cat: dict[str, list] = {}
    for f in result["findings"]:
        by_cat.setdefault(f.category, []).append(f)
    for cat, items in by_cat.items():
        lines.append(f"\n[{CATEGORY_SECTIONS.get(cat, cat)}]")
        for f in items:
            if f.status.value in ("clear", "not_applicable", "unknown"):
                continue
            lines.append(
                f"  - {f.status.value.upper():9s} {f.rule_id} (sev {f.severity.value}, conf {f.confidence.value}, "
                f"mat {f.materiality.value}, {f.claim_category.value}, {f.lifecycle.value}): {f.statement}"
            )
            if f.recommended_investigation:
                lines.append(f"      investigate: {'; '.join(f.recommended_investigation[:2])}")
    return "\n".join(lines) + "\n"


def render_markdown(result: dict) -> str:
    lines = [f"# Red-flag report — {result['issuer_id']}", "", f"As of {result.get('as_of')}; industry {result.get('industry')}. Not an investment recommendation.", ""]
    s = result["summary"]
    lines.append(f"**{s['total']} findings** — {s['by_status']}; highest severity **{s['highest_severity']}**.")
    pe = result["consequence"]["purchase_eligibility"]
    lines.append(f"Purchase eligibility: automatic={'yes' if pe['automatic_purchase_allowed'] else 'NO'}; manual review={pe['requires_manual_review']}.")
    lines.append("\n## Findings\n")
    lines.append("| Status | Rule | Severity | Confidence | Materiality | Claim | Lifecycle | Statement |")
    lines.append("|---|---|---|---|---|---|---|---|")
    for f in result["findings"]:
        if f.status.value in ("clear", "not_applicable"):
            continue
        lines.append(f"| {f.status.value} | {f.rule_id} | {f.severity.value} | {f.confidence.value} | {f.materiality.value} | {f.claim_category.value} | {f.lifecycle.value} | {f.statement} |")
    lines.append("\n## Consequences (by economic cause, no double counting)\n")
    for cause, g in result["consequence"]["by_cause"].items():
        lines.append(f"- **{cause}** — {g['finding_count']} finding(s), max severity {g['max_severity']}, materiality {g['max_materiality']} ({g['representative_rule']})")
    return "\n".join(lines) + "\n"


def run_portfolio_red_flags(holdings_payload: list[dict]) -> dict:
    """Run red-flags per holding and aggregate into a portfolio summary.

    Each holding payload is a normalized company dict plus optional ``nav`` and ``covered``.
    """
    holdings = []
    per_issuer = {}
    for payload in holdings_payload:
        result = run_red_flags(payload)
        per_issuer[payload["issuer_id"]] = result
        holdings.append({"issuer_id": payload["issuer_id"], "nav": payload.get("nav"), "covered": payload.get("covered", True), "findings": result["findings"]})
    summary = portfolio_red_flag_summary(holdings)
    summary["per_issuer"] = {issuer: {"summary": r["summary"], "assessment": r["assessment"]} for issuer, r in per_issuer.items()}
    return summary
