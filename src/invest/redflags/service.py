"""Milestone 7.2E-J — red-flag service orchestration and reporting.

Builds a :class:`CompanyContext` from a normalized input dict, runs the rule registry, the
guidance ledger and thesis assessment, integrates consequences, and renders text / JSON /
Markdown reports. The input dict is the same shape a M4 company-analysis result or a saved
fixture provides, so the service is deterministic and reproducible offline while remaining
wirable to live research.

Coverage is evidence-based (:mod:`redflags.coverage`): the service always computes coverage
over the full registry, and issuer-wide purchase eligibility is preserved even when a
category-filtered view is requested. A category filter never overrides or conceals an
issuer-wide eligibility restriction.
"""
# pylint: disable=missing-function-docstring, missing-class-docstring, import-outside-toplevel, too-many-arguments, too-few-public-methods, too-many-instance-attributes, too-many-boolean-expressions, invalid-name, redefined-outer-name, chained-comparison, unused-argument, line-too-long

from __future__ import annotations

from .context import CompanyContext
from .coverage import assess_coverage, build_research_requests, coverage_gaps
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

# Ranking used to keep the *most restrictive* eligibility when an external gate is applied.
# Ordering is by RESTRICTIVENESS, not by generosity: a verdict of "allowed" must never
# override a missing-evidence or partial-coverage state. Only "limitation" (adequate
# investigation with unsupported optional diagnostics) is equally permissive as "allowed".
_ELIGIBILITY_ORDER = {"allowed": 0, "limitation": 0, "partial_coverage": 1, "insufficient_evidence": 2, "unassessed": 2, "manual_review": 3, "blocked": 4}


def build_context(payload: dict) -> CompanyContext:
    """Build a CompanyContext from a normalized dict (fixture / M4 result / production adapter)."""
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


def _thesis_findings(payload: dict) -> tuple[dict | None, list]:
    """Assess the stored thesis against supplied evidence, returning (assessment, findings)."""
    from .models import Finding
    from .thesis import assess_thesis, thesis_finding

    assessment = payload.get("thesis_assessment")
    if not assessment:
        original = payload.get("thesis") or {}
        evidence = payload.get("thesis_evidence") or {}
        if not (original and evidence):
            return None, []
        assessment = assess_thesis(original, evidence)
    row = thesis_finding(payload["issuer_id"], assessment)
    # thesis_finding returns display extras (material_changes/origin) that are not Finding fields.
    extras = {k: row.pop(k) for k in ("material_changes", "origin") if k in row}
    complete = {
        "rule_version": "1",
        "segment": None,
        "detection": "deterministic_rule",
        "lifecycle": "new",
        "valuation_impact": "none",
        "observation_date": payload.get("period_end"),
        "availability_date": payload.get("as_of"),
        "first_detected": payload.get("as_of"),
        "last_verified": payload.get("as_of"),
        **row,
    }
    complete.setdefault("consequences", [])
    if extras.get("material_changes"):
        complete["consequences"] = list(extras["material_changes"])
    return assessment, [Finding.from_dict(complete)]


def run_red_flags(payload: dict, *, category_filter: str | None = None, external_gate: dict | None = None) -> dict:
    """Evaluate rules (+ ledger + thesis) and return findings, summary, coverage and consequences.

    ``external_gate`` optionally carries an upstream eligibility verdict (e.g. from the unified
    ``invest analyze`` pipeline) as ``{"purchase_eligibility": ..., "reasons": [...]}``. The
    result keeps the *most restrictive* of the red-flag and upstream verdicts.
    """
    ctx = build_context(payload)
    registry = build_default_registry()
    findings = evaluate_all(ctx, registry)
    # Guidance ledger findings (if commitments supplied).
    commitments = payload.get("commitments") or (payload.get("guidance") or {}).get("commitments") or []
    if commitments:
        ledger = evaluate_commitments(commitments)
        findings.extend(ledger_findings(ledger, ctx.issuer_id))
    else:
        ledger = None
    thesis_assessment, thesis_findings = _thesis_findings(payload)
    findings.extend(thesis_findings)

    # Coverage is always over the full registry so a category filter cannot inflate it.
    coverage = assess_coverage(findings, ctx, registry)
    research_requests = build_research_requests(coverage, ctx)
    issuer_wide = issuer_assessment(findings, covered=True, coverage=coverage)
    if external_gate and external_gate.get("purchase_eligibility"):
        issuer_wide = _apply_external_gate(issuer_wide, external_gate)

    view_findings = findings
    view = None
    if category_filter:
        view_findings = [f for f in findings if f.category == category_filter]
        view = {
            "category": category_filter,
            "label": CATEGORY_SECTIONS.get(category_filter, category_filter),
            "finding_count": len(view_findings),
            "consequence": consequence_model(view_findings),
            "issuer_wide_purchase_eligibility": issuer_wide["purchase_eligibility"],
            "issuer_wide_restrictions_hidden_if_read_alone": issuer_wide["purchase_eligibility"] not in ("allowed", "assessed"),
            "note": "This view shows one category only; automatic purchase eligibility is the issuer-wide value and is not changed by filtering.",
        }

    result = {
        "issuer_id": ctx.issuer_id,
        "as_of": ctx.as_of,
        "industry": ctx.industry,
        "findings": view_findings,
        "all_findings": findings,
        "findings_dict": [f.to_dict() for f in view_findings],
        "summary": summarise(findings),
        "view_summary": summarise(view_findings) if category_filter else None,
        "consequence": consequence_model(findings),
        "view_consequence": view["consequence"] if view else None,
        "assessment": issuer_wide,
        "coverage": coverage,
        "coverage_gaps": coverage_gaps(coverage, ctx=ctx),
        "research_requests": research_requests,
        "view": view,
        "ledger": ledger,
        "thesis": thesis_assessment,
    }
    return result


def _apply_external_gate(assessment: dict, external_gate: dict) -> dict:
    current = assessment["purchase_eligibility"]
    upstream = external_gate["purchase_eligibility"]
    merged = current if _ELIGIBILITY_ORDER.get(current, 0) >= _ELIGIBILITY_ORDER.get(upstream, 0) else upstream
    assessment = dict(assessment)
    assessment["purchase_eligibility"] = merged
    assessment["upstream_gate"] = {"purchase_eligibility": upstream, "reasons": external_gate.get("reasons") or []}
    return assessment


def _critical_coverage_summary(coverage: dict) -> str:
    crit = (coverage or {}).get("critical_coverage") or {}
    if not crit:
        return ""
    counts = crit.get("counts") or {}
    assessed = int(counts.get("fully_assessed", 0)) + int(counts.get("partially_assessed", 0))
    unassessed = crit.get("unassessed_rules") or crit.get("not_fully_assessed_rules") or []
    return (
        f"Critical-rule coverage: {crit.get('assessed_fraction')} "
        f"({assessed}/{crit.get('applicable_rules', 0)} applicable critical rules assessed; "
        f"not fully assessed: {', '.join(unassessed) or 'none'})"
    )


def _result_research_requests(result: dict) -> list:
    # Prefer the explicit WP9 field; fall back to extended coverage-gap rows for results
    # constructed before research_requests existed (gaps now carry the same fields).
    return result.get("research_requests") or result.get("coverage_gaps") or []


def _md_cell(value) -> str:
    return str(value if value is not None else "").replace("|", "/").replace("\n", " ")


def render_text(result: dict) -> str:
    lines = [f"Red flags — {result['issuer_id']} (as of {result.get('as_of')}, industry {result.get('industry')})"]
    s = result["summary"]
    lines.append(f"- {s['total']} findings: {s['by_status']}; highest severity {s['highest_severity']}")
    a = result["assessment"]
    cov = result.get("coverage") or {}
    lines.append(f"- Research coverage: {cov.get('overall')} ({cov.get('assessed_fraction')} of applicable rules)")
    critical_line = _critical_coverage_summary(cov)
    if critical_line:
        lines.append(f"- {critical_line}")
    lines.append(f"- Purchase eligibility (issuer-wide): {a['purchase_eligibility']}" + (f" — {a.get('note')}" if a.get("note") else ""))
    if result.get("view"):
        v = result["view"]
        lines.append(f"- [{v['label']} view] shows {v['finding_count']} finding(s); issuer-wide eligibility {v['issuer_wide_purchase_eligibility']}")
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
    requests = _result_research_requests(result)
    if requests:
        lines.append("\nResearch requests (top):")
        for req in requests[:5]:
            required = "; ".join(req.get("required_evidence") or []) or "see coverage gap"
            lines.append(
                f"  - [{req.get('materiality')}] {req.get('rule_id')} ({req.get('state')}; {req.get('diagnostic')}; "
                f"source acquired: {req.get('source_acquired')}): {req.get('research_question')} "
                f"Required evidence: {required}. Likely authoritative source: {req.get('likely_authoritative_source')}. Reason: {req.get('reason')}"
            )
    else:
        lines.append("\nResearch requests: none (every applicable rule is fully assessed or not applicable).")
    return "\n".join(lines) + "\n"


def _coverage_table(coverage: dict) -> list[str]:
    lines = ["| Category | State | Assessed | Applicable rules | Concerns |", "|---|---|---|---|---|"]
    for row in (coverage.get("categories") or {}).values():
        lines.append(f"| {row['label']} | {row['state']} | {row['assessed_fraction']:.0%} | {row['applicable_rules']} | {row['actionable_findings']} |")
    return lines


def render_markdown(result: dict) -> str:
    lines = [f"# Red-flag report — {result['issuer_id']}", "", f"As of {result.get('as_of')}; industry {result.get('industry')}. Not an investment recommendation.", ""]
    s = result["summary"]
    a = result["assessment"]
    cov = result.get("coverage") or {}
    lines.append(f"**{s['total']} findings** — {s['by_status']}; highest severity **{s['highest_severity']}**.")
    lines.append(f"Research coverage: **{cov.get('overall')}** ({cov.get('assessed_fraction')} of applicable rules).")
    critical_line = _critical_coverage_summary(cov)
    if critical_line:
        lines.append(f"{_md_cell(critical_line)}.")
    lines.append(f"Purchase eligibility (issuer-wide): **{a['purchase_eligibility']}** — {a.get('note', '')}.")
    if result.get("view"):
        v = result["view"]
        lines.append(f"This is a *{v['label']}* view; issuer-wide eligibility is **{v['issuer_wide_purchase_eligibility']}** and is not changed by filtering.")
    lines.append("\n## Coverage by diagnostic category\n")
    lines.extend(_coverage_table(cov))
    lines.append("\n## Critical coverage and research requests\n")
    if critical_line:
        lines.append(f"{_md_cell(critical_line)}.")
    requests = _result_research_requests(result)
    if requests:
        lines.append("\nTop Research requests:\n")
        for req in requests[:5]:
            required = "; ".join(req.get("required_evidence") or []) or "see coverage gap"
            lines.append(
                f"- **[{_md_cell(req.get('materiality'))}] {_md_cell(req.get('rule_id'))}** ({_md_cell(req.get('state'))}; "
                f"{_md_cell(req.get('diagnostic'))}; source acquired: {_md_cell(req.get('source_acquired'))}): "
                f"{_md_cell(req.get('research_question'))} Required evidence: {_md_cell(required)}. "
                f"Likely authoritative source: {_md_cell(req.get('likely_authoritative_source'))}. Reason: {_md_cell(req.get('reason'))}"
            )
    else:
        lines.append("- No research requests: every applicable rule is fully assessed or not applicable.")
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
    gaps = result.get("coverage_gaps") or []
    if gaps:
        lines.append("\n## Evidence gaps (highest priority first)\n")
        for gap in gaps:
            lines.append(f"- {gap['rule_id']} ({gap['category']}): {gap['state']}; missing {', '.join(gap['missing']) or 'n/a'}")
    return "\n".join(lines) + "\n"


def run_portfolio_red_flags(holdings_payload: list[dict]) -> dict:
    """Run red-flags per holding and aggregate into a portfolio summary.

    Each holding payload is a normalized company dict plus optional ``nav``,
    ``research_eligible`` and ``coverage``. Issuers appearing more than once are evaluated a
    single time and their NAV summed, so overlapping positions/accounts never double-count.
    """
    by_issuer: dict[str, dict] = {}
    for payload in holdings_payload:
        issuer = payload["issuer_id"]
        row = by_issuer.setdefault(issuer, {"payload": payload, "nav": 0.0, "research_eligible": payload.get("research_eligible", True), "seen": 0})
        row["nav"] += float(payload.get("nav") or 0.0)
        row["seen"] += 1
        row["research_eligible"] = row["research_eligible"] and bool(payload.get("research_eligible", True))
    holdings = []
    per_issuer = {}
    for issuer, row in by_issuer.items():
        payload = dict(row["payload"])
        result = run_red_flags(payload)
        per_issuer[issuer] = result
        holdings.append(
            {
                "issuer_id": issuer,
                "nav": row["nav"],
                "covered": not result["assessment"].get("unassessed"),
                "coverage": result["coverage"],
                "findings": result["all_findings"],
                "research_eligible": row["research_eligible"],
            }
        )
    summary = portfolio_red_flag_summary(holdings)
    summary["per_issuer"] = {
        issuer: {"summary": r["summary"], "assessment": r["assessment"], "coverage": r["coverage"], "research_requests": r.get("research_requests") or []}
        for issuer, r in per_issuer.items()
    }
    summary["issuer_count"] = len(by_issuer)
    return summary
