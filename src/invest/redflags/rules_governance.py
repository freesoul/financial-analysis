"""Milestone 7.2E-C — management and governance rules.

Deterministic rules over normalized governance records (tenure, turnover, board
independence, dual-class/founder control, compensation vs shareholder outcome, insider
ownership and transactions, pledging, related-party transactions, litigation). Competence is
separated from integrity: poor performance alone is never flagged as dishonesty, routine
departures/insider sales are contextual, and every serious finding requires corroboration
and materiality.
"""
# pylint: disable=missing-function-docstring, missing-class-docstring, import-outside-toplevel, too-many-arguments, too-few-public-methods, too-many-instance-attributes, too-many-boolean-expressions, invalid-name, redefined-outer-name, chained-comparison, unused-argument, line-too-long

from __future__ import annotations

from .models import ClaimCategory, Confidence, Materiality, RuleDefinition, RuleResult, Severity, Status
from .rule_support import build_result, unknown_result

CATEGORY = "management_and_governance"


# Governance-map evidence lookup (ctx.governance["_evidence_ids"]); deliberately not the
# shared fact-based rule_support.evidence_for, whose semantics differ.
def _ev(ctx, key):
    ids = (ctx.governance.get("_evidence_ids") or {}).get(key) or []
    return [ctx.evidence[i] for i in ids if i in ctx.evidence]


def ceo_cfo_turnover(ctx, th):
    turnover = ctx.governance.get("executive_turnover") or []
    unexpected = [t for t in turnover if t.get("unexpected")]
    if not turnover and ctx.governance.get("turnover_covered") is not True:
        return unknown_result("Executive-turnover coverage unavailable.")
    if not unexpected:
        return RuleResult(status=Status.CLEAR, statement="No unexpected CEO/CFO departure in the covered window.", claim_category=ClaimCategory.CONFIRMED_FACT)
    cfo_or_ceo = [t for t in unexpected if str(t.get("role", "")).lower() in {"ceo", "cfo", "chief executive", "chief financial"}]
    repeated = len(cfo_or_ceo) >= th["repeat_threshold"]
    return build_result(
        Status.SERIOUS if repeated else Status.WARNING,
        f"{len(cfo_or_ceo)} unexpected CEO/CFO departure(s); repeated={repeated}.",
        {"unexpected_cfo_ceo": len(cfo_or_ceo)},
        materiality=Materiality.MEDIUM,
        claim=ClaimCategory.CONFIRMED_FACT,
        consequences=["Unexpected senior-finance departures can precede control or reporting problems."],
        innocent=["Retirement", "Lateral move to a better role", "Health or personal reasons"],
        counter=[c for t in cfo_or_ceo for c in (t.get("counterevidence") or [])],
        investigation=["Read the 8-K/6-K Item 5.02 disclosure and departure rationale", "Check for simultaneous control/auditor issues"],
        resolution=["Stable, credible succession and no follow-on control issues"],
        invalidation=["Documented retirement/lateral move corroborated by filings"],
        evidence=[e for t in cfo_or_ceo for e in t.get("evidence", [])],
    )


def board_independence(ctx, th):
    pct = ctx.governance.get("independent_director_pct")
    if pct is None:
        return unknown_result("Board-independence data unavailable.")
    flag = pct < th["min_independent_pct"]
    return build_result(
        Status.WARNING if flag else Status.CLEAR,
        f"Independent directors = {pct:.0%} (min {th['min_independent_pct']:.0%}).",
        {"independent_director_pct": round(pct, 4)},
        claim=ClaimCategory.CONFIRMED_FACT,
        consequences=["Weak board independence reduces oversight of management."],
        innocent=["Controlled company exemption", "Small-cap or founder-led governance norm"],
        investigation=["Review the proxy/remuneration report committee composition"],
        resolution=["Independent majority restored"],
        invalidation=["Independence disclosed as compliant with listing rules given controller"],
    )


def dual_class_founder_control(ctx, th):
    info = ctx.governance.get("voting_structure") or {}
    dual = info.get("dual_class")
    founder = info.get("founder_control_pct")
    if dual is None and founder is None:
        return unknown_result("Voting-structure data unavailable.")
    if not dual and (founder is None or founder < th["max_founder_control"]):
        return RuleResult(status=Status.CLEAR, statement="No dual-class structure or excessive founder control.", claim_category=ClaimCategory.CONFIRMED_FACT)
    return build_result(
        Status.INFORMATIONAL,
        ("Dual-class voting structure present. " if dual else "") + (f"Founder/controller voting power {founder:.0%}." if founder is not None else ""),
        {"dual_class": bool(dual), "founder_control_pct": founder},
        severity=Severity.LOW,
        materiality=Materiality.MEDIUM,
        claim=ClaimCategory.CONFIRMED_FACT,
        consequences=["Concentrated voting power can entrench management and limit minority influence — a structural consideration, not a default red flag."],
        innocent=["Common founder-led structure with long-term orientation"],
        investigation=["Check sunset provisions and related-party approvals"],
        resolution=["Sunset/transition to one-share-one-vote"],
        invalidation=["Strong independent oversight and minority protections in place"],
    )


def compensation_alignment(ctx, th):
    comp = ctx.governance.get("compensation") or {}
    ceo_pay = comp.get("ceo_total_comp")
    tsr = comp.get("tsr_3y")
    pay_ratio = comp.get("pay_vs_peer_median")
    if ceo_pay is None or (tsr is None and pay_ratio is None):
        return unknown_result("Compensation vs shareholder-outcome data unavailable.")
    misaligned = pay_ratio is not None and pay_ratio > th["max_pay_vs_peer"] and tsr is not None and tsr < th["min_tsr"]
    return build_result(
        Status.WARNING if misaligned else Status.CLEAR,
        f"CEO pay {pay_ratio:.2f}x peer median with 3y TSR {tsr:+.1%}." if (pay_ratio is not None and tsr is not None) else "Compensation alignment partly assessed.",
        {"pay_vs_peer_median": pay_ratio, "tsr_3y": tsr},
        claim=ClaimCategory.CONFIRMED_FACT if misaligned else ClaimCategory.ESTIMATE,
        consequences=["High pay despite poor shareholder outcome suggests weak pay-for-performance alignment."],
        innocent=["One-off retention award", "Pay benchmarking against a different peer set"],
        investigation=["Read the CD&A / remuneration report and performance conditions"],
        resolution=["Pay-for-performance alignment demonstrated over a cycle"],
        invalidation=["Awards shown to be performance-contingent with clawbacks"],
    )


def insider_transactions(ctx, th):
    txn = ctx.governance.get("insider_transactions") or []
    if not txn and ctx.governance.get("insider_covered") is not True:
        return unknown_result("Insider-transaction coverage unavailable.")
    discretionary_sales = [t for t in txn if t.get("type") == "sale" and not t.get("scheduled_10b5_1")]
    # Routine/10b5-1 sales are not inherently suspicious; only clustered discretionary sales matter.
    clustered = len(discretionary_sales) >= th["cluster_threshold"]
    if not clustered:
        return RuleResult(status=Status.CLEAR, statement=f"{len(txn)} insider transaction(s); no clustered discretionary selling.", claim_category=ClaimCategory.CONFIRMED_FACT)
    return build_result(
        Status.WARNING,
        f"{len(discretionary_sales)} clustered discretionary insider sale(s) in the window.",
        {"discretionary_sales": len(discretionary_sales), "total_transactions": len(txn)},
        confidence=Confidence.LOW,  # intent cannot be inferred from transactions alone
        claim=ClaimCategory.HYPOTHESIS,
        consequences=["Clustered discretionary selling can, but need not, signal reduced insider confidence."],
        innocent=["Diversification", "Tax/liquidity planning", "Pre-scheduled plans"],
        counter=[c for t in discretionary_sales for c in (t.get("counterevidence") or [])],
        investigation=["Check Form 4 filing reasons and any concurrent insider purchases"],
        resolution=["No further clustered selling and insiders remain materially invested"],
        invalidation=["Sales explained by disclosed diversification/tax planning"],
    )


def insider_pledging(ctx, th):
    pledge = ctx.governance.get("insider_pledged_pct")
    if pledge is None:
        return unknown_result("Insider pledging data unavailable.")
    flag = pledge > th["max_pledged_pct"]
    return build_result(
        Status.WARNING if flag else Status.CLEAR,
        f"Insider shares pledged {pledge:.0%} of holdings (max {th['max_pledged_pct']:.0%}).",
        {"pledged_pct": round(pledge, 4)},
        claim=ClaimCategory.CONFIRMED_FACT,
        consequences=["Pledged shares can force selling under margin calls and signal financial strain."],
        innocent=["Personal liquidity without control intent"],
        investigation=["Review proxy pledging disclosure"],
        resolution=["Pledging reduced below threshold"],
        invalidation=["Pledging fully unwound and disclosed"],
    )


def related_party(ctx, th):
    rpt = ctx.governance.get("related_party_transactions") or []
    material = [r for r in rpt if r.get("material")]
    if not rpt and ctx.governance.get("rpt_covered") is not True:
        return unknown_result("Related-party coverage unavailable.")
    if not material:
        return RuleResult(status=Status.CLEAR, statement=f"{len(rpt)} related-party transaction(s); none flagged material.", claim_category=ClaimCategory.CONFIRMED_FACT)
    return build_result(
        Status.SERIOUS,
        f"{len(material)} material related-party transaction(s).",
        {"material_rpt": len(material)},
        claim=ClaimCategory.CONFIRMED_FACT,
        consequences=["Related-party dealings can transfer value away from minority shareholders."],
        innocent=["Arm's-length transaction approved by independent committee"],
        investigation=["Review independence opinion and terms vs market"],
        resolution=["Terms confirmed arm's-length"],
        invalidation=["Independent-committee process and fair-opinion verified"],
        evidence=[e for r in material for e in r.get("evidence", [])],
    )


def litigation_regulatory(ctx, th):
    events = ctx.governance.get("investigations") or ctx.governance.get("litigation") or []
    severe = [e for e in events if e.get("severity") in ("high", "critical") or e.get("regulator_confirmed")]
    if not events and ctx.governance.get("litigation_covered") is not True:
        return unknown_result("Litigation/regulatory coverage unavailable.")
    if not severe:
        return RuleResult(
            status=Status.CLEAR if events else Status.INFORMATIONAL, statement=f"{len(events)} litigation/regulatory matter(s); none severe.", claim_category=ClaimCategory.CONFIRMED_FACT
        )
    confirmed = any(e.get("regulator_confirmed") for e in severe)
    return build_result(
        Status.SERIOUS if confirmed else Status.WARNING,
        f"{len(severe)} severe litigation/regulatory matter(s); regulator-confirmed={confirmed}.",
        {"severe_matters": len(severe)},
        materiality=Materiality.MEDIUM,
        # Confirmed enforcement can be a fact; an open matter stays an allegation.
        claim=ClaimCategory.CONFIRMED_FACT if confirmed else ClaimCategory.ALLEGATION,
        consequences=["Enforcement/litigation can carry fines, injunctions and reputational damage."],
        innocent=["Routine industry litigation", "Unmeritorious claims"],
        investigation=["Review official enforcement announcements and disclosures"],
        resolution=["Matters resolved without material penalty"],
        invalidation=["Matters dismissed or settled immaterially"],
        evidence=[e for m in severe for e in m.get("evidence", [])],
    )


def register_governance_rules(registry) -> None:
    V = "1"
    rules = [
        RuleDefinition("GOV_EXEC_TURNOVER", V, CATEGORY, "management_stability", "Unexpected CEO/CFO turnover", (), {"repeat_threshold": 2}, ceo_cfo_turnover),
        RuleDefinition("GOV_BOARD_INDEPENDENCE", V, CATEGORY, "board", "Board independence", (), {"min_independent_pct": 0.5}, board_independence),
        RuleDefinition("GOV_VOTING_STRUCTURE", V, CATEGORY, "control", "Dual-class / founder control", (), {"max_founder_control": 0.4}, dual_class_founder_control),
        RuleDefinition("GOV_COMPENSATION", V, CATEGORY, "compensation", "Compensation vs shareholder outcome", (), {"max_pay_vs_peer": 1.5, "min_tsr": 0.0}, compensation_alignment),
        RuleDefinition("GOV_INSIDER_TXN", V, CATEGORY, "insider", "Clustered discretionary insider selling", (), {"cluster_threshold": 3}, insider_transactions),
        RuleDefinition("GOV_PLEDGING", V, CATEGORY, "insider", "Insider share pledging", (), {"max_pledged_pct": 0.25}, insider_pledging),
        RuleDefinition("GOV_RELATED_PARTY", V, CATEGORY, "related_party", "Material related-party transactions", (), {}, related_party),
        RuleDefinition("GOV_LITIGATION", V, CATEGORY, "legal_regulatory", "Severe litigation/regulatory", (), {}, litigation_regulatory),
    ]
    for rule in rules:
        registry.register(rule)
