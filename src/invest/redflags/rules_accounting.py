"""Milestone 7.2E-B — accounting and financial-quality rule pack.

Earnings quality, working capital, balance sheet, profitability and accounting-integrity
rules, plus the diagnostic-model rules (Beneish M, Altman Z, Piotroski F, accruals). Every
rule returns a :class:`RuleResult` carrying exact calculations, input facts, trend, peer
comparison, consequences, innocent explanations, counterevidence, investigation and
resolution/invalidation conditions. A model breach is a ``statistical_anomaly``.
"""
# pylint: disable=missing-function-docstring, missing-class-docstring, import-outside-toplevel, too-many-arguments, too-few-public-methods, too-many-instance-attributes, too-many-boolean-expressions, invalid-name, redefined-outer-name, chained-comparison, unused-argument, line-too-long

from __future__ import annotations

from .context import pct_change, safe_div
from .diagnostics import accrual_ratios, altman_z_score, beneish_m_score, piotroski_f_score
from .models import ClaimCategory, Confidence, Materiality, RuleDefinition, RuleResult, Severity, Status
from .rule_support import build_result, evidence_for, materiality_for_score, materiality_for_status, severity_for_status, status_for, trend, unknown_result

CATEGORY = "accounting_and_financial_quality"


# ---- earnings quality ----------------------------------------------------------------


def cash_conversion(ctx, th):
    ocf, ni = ctx.fact("operating_cash_flow"), ctx.fact("net_income")
    if ocf is None or ni is None or ni <= 0:
        return unknown_result("OCF or positive net income unavailable.")
    ratio = ocf / ni
    flagged = ratio < th["min_ratio"]
    conversions = {"ocf_over_ni": round(ratio, 4)}
    return build_result(
        Status.SERIOUS if ratio < th["critical_ratio"] else (Status.WARNING if flagged else Status.CLEAR),
        f"Operating cash flow / net income = {ratio:.2f} (min {th['min_ratio']:.2f}).",
        conversions,
        materiality=materiality_for_score(max(0.0, th["min_ratio"] - ratio)),
        claim=ClaimCategory.CONFIRMED_FACT if flagged else ClaimCategory.ESTIMATE,
        input_facts={"operating_cash_flow": ocf, "net_income": ni},
        trend=trend(ctx, "ocf_over_ni"),
        consequences=["Weak cash conversion can signal aggressive revenue recognition or receivables build."],
        innocent=["Rapid growth ties cash into working capital", "One-off tax or litigation cash outflow"],
        counter=[f"FCF conversion {ctx.metric('fcf_conversion')}"] if ctx.metric("fcf_conversion") is not None else [],
        investigation=["Decompose OCF into NI, D&A, working-capital and non-cash lines", "Inspect receivables ageing"],
        resolution=[f"OCF/NI recovers above {th['min_ratio']:.2f} for two periods"],
        invalidation=["A verified explanation (e.g., disclosed seasonal build) accounts for the gap"],
        evidence=evidence_for(ctx, "operating_cash_flow", "net_income"),
    )


def fcf_conversion(ctx, th):
    fcf, ni = ctx.metric("free_cash_flow"), ctx.fact("net_income")
    if fcf is None and ctx.fact("operating_cash_flow") is not None and ctx.fact("capex") is not None:
        fcf = ctx.fact("operating_cash_flow") - ctx.fact("capex")
    if fcf is None or ni is None or ni <= 0:
        return unknown_result("FCF or positive net income unavailable.")
    conv = fcf / ni
    flagged = conv < th["min_ratio"]
    return build_result(
        Status.WARNING if flagged else Status.CLEAR,
        f"Free-cash-flow conversion (FCF/NI) = {conv:.2f}.",
        {"fcf_over_ni": round(conv, 4)},
        materiality=materiality_for_score(max(0.0, th["min_ratio"] - conv)),
        input_facts={"free_cash_flow": fcf, "net_income": ni},
        consequences=["Low FCF conversion limits reinvestment and dividend capacity."],
        innocent=["Heavy growth capex", "Cyclical inventory build"],
        investigation=["Separate maintenance vs growth capex"],
        resolution=[f"FCF conversion above {th['min_ratio']:.2f}"],
        invalidation=["Disclosed one-off capex fully explains the shortfall"],
    )


def accruals_rule(ctx, th):
    acc = accrual_ratios(ctx.facts, ctx.prior_facts)
    ratio = acc["cash_flow_accrual_ratio"]
    if ratio is None:
        return unknown_result("Accrual inputs unavailable.")
    flagged = ratio > th["max_accrual"]
    return build_result(
        Status.WARNING if flagged else Status.CLEAR,
        f"Cash-flow accrual ratio (NI-CFO)/TA = {ratio:.3f} (max {th['max_accrual']:.3f}).",
        acc,
        materiality=materiality_for_score(max(0.0, ratio) if flagged else 0.0),
        claim=ClaimCategory.STATISTICAL_ANOMALY if flagged else ClaimCategory.ESTIMATE,
        input_facts={"net_income": ctx.fact("net_income"), "operating_cash_flow": ctx.fact("operating_cash_flow"), "total_assets": ctx.fact("total_assets")},
        consequences=["High positive accruals have historically preceded weaker earnings persistence."],
        innocent=["Revenue growth on credit", "Non-cash gains (fair-value, FX)"],
        counter=[f"Balance-sheet accrual {acc['balance_sheet_accrual_ratio']}"] if acc["balance_sheet_accrual_ratio"] is not None else [],
        investigation=["Review the accrual composition (receivables, inventory, deferred items)"],
        resolution=[f"Accrual ratio below {th['max_accrual']:.3f}"],
        invalidation=["Accruals traced to disclosed non-recurring non-cash items"],
    )


# ---- working capital -----------------------------------------------------------------


def receivables_outpacing_revenue(ctx, th):
    rc, rp = ctx.fact("receivables"), ctx.prior("receivables")
    sc, sp = ctx.fact("revenue"), ctx.prior("revenue")
    rc_g = pct_change(rc, rp)
    rev_g = pct_change(sc, sp)
    if rc_g is None or rev_g is None:
        return unknown_result("Receivables/revenue history unavailable.")
    gap = rc_g - rev_g
    flagged = gap > th["max_gap"]
    return build_result(
        Status.WARNING if flagged else Status.CLEAR,
        f"Receivables grew {rc_g:+.1%} vs revenue {rev_g:+.1%} (gap {gap:+.1%}).",
        {"receivables_growth": round(rc_g, 4), "revenue_growth": round(rev_g, 4), "gap": round(gap, 4)},
        materiality=materiality_for_score(max(0.0, gap)),
        claim=ClaimCategory.CONFIRMED_FACT if flagged else ClaimCategory.ESTIMATE,
        input_facts={"receivables": rc, "prior_receivables": rp, "revenue": sc, "prior_revenue": sp},
        consequences=["Faster receivables growth can indicate channel stuffing or looser credit terms."],
        innocent=["Sales mix shift to longer-terms customers", "New large enterprise contracts"],
        investigation=["Compute DSO", "Check allowance for credit losses"],
        resolution=["Receivables growth returns in line with revenue"],
        invalidation=["Disclosed customer/geography mix explains the rise"],
        evidence=evidence_for(ctx, "receivables", "revenue"),
    )


def cash_conversion_cycle(ctx, th):
    dso, dio, dpo = ctx.metric("dso"), ctx.metric("dio"), ctx.metric("dpo")
    if None in (dso, dio, dpo):
        return unknown_result("DSO/DIO/DPO unavailable.")
    ccc = dso + dio - dpo
    prior_ccc = ctx.metric("prior_cash_conversion_cycle")
    worsening = prior_ccc is not None and (ccc - prior_ccc) > th["max_deterioration"]
    return build_result(
        Status.WARNING if worsening else Status.CLEAR,
        f"Cash conversion cycle = {ccc:.0f} days" + (f"; deteriorated {ccc - prior_ccc:+.0f} days." if prior_ccc is not None else "."),
        {"dso": dso, "dio": dio, "dpo": dpo, "ccc": round(ccc, 2), "prior_ccc": prior_ccc},
        materiality=materiality_for_score((ccc - prior_ccc) if (worsening and prior_ccc is not None) else 0.0),
        consequences=["A lengthening CCC consumes cash and can mask operating stress."],
        innocent=["Seasonal timing", "Deliberate inventory build for demand"],
        investigation=["Trend DSO/DIO/DPO over 3 periods"],
        resolution=["CCC stabilises or improves"],
        invalidation=["Seasonality explains the shift"],
    )


# ---- balance sheet -------------------------------------------------------------------


def leverage(ctx, th):
    nd, ebitda = ctx.metric("net_debt"), ctx.metric("ebitda")
    ratio = safe_div(nd, ebitda) if nd is not None else ctx.metric("net_debt_over_ebitda")
    if ratio is None:
        return unknown_result("Net debt / EBITDA unavailable.")
    limit = th["max_net_debt_over_ebitda"] * th.get("industry_multiplier", 1.0)
    flagged = ratio > limit
    return build_result(
        Status.SERIOUS if ratio > limit * 1.5 else (Status.WARNING if flagged else Status.CLEAR),
        f"Net debt / EBITDA = {ratio:.2f}x (limit {limit:.2f}x for industry).",
        {"net_debt_over_ebitda": round(ratio, 3), "limit": round(limit, 3)},
        confidence=Confidence.HIGH,
        materiality=materiality_for_score(max(0.0, (ratio - limit) / max(limit, 1e-9)) / 4),
        claim=ClaimCategory.CONFIRMED_FACT,
        input_facts={"net_debt": nd, "ebitda": ebitda},
        trend=trend(ctx, "net_debt_over_ebitda"),
        consequences=["High leverage magnifies down-cycle stress and refinancing risk."],
        innocent=["Recently funded value-accretive acquisition", "Leveraged but contracted revenue"],
        investigation=["Inspect debt maturity profile and covenants"],
        resolution=["Leverage falls below the industry limit"],
        invalidation=["Contractual deleveraging path on track"],
    )


def interest_coverage(ctx, th):
    ebit, interest = ctx.fact("ebit"), ctx.fact("interest_expense")
    cov = safe_div(ebit, interest) if interest else None
    if cov is None:
        return unknown_result("EBIT / interest unavailable.")
    flagged = cov < th["min_coverage"]
    return build_result(
        Status.SERIOUS if cov < th["critical_coverage"] else (Status.WARNING if flagged else Status.CLEAR),
        f"EBIT / interest = {cov:.1f}x (min {th['min_coverage']:.1f}x).",
        {"interest_coverage": round(cov, 2)},
        confidence=Confidence.HIGH,
        materiality=Materiality.UNKNOWN,  # preserves the original RuleResult default
        claim=ClaimCategory.CONFIRMED_FACT,
        input_facts={"ebit": ebit, "interest_expense": interest},
        consequences=["Thin interest coverage raises refinancing and going-concern risk."],
        innocent=["Temporary low-rate fixed debt", "Cyclical EBIT trough"],
        investigation=["Check covenant headroom"],
        resolution=[f"Coverage above {th['min_coverage']:.1f}x"],
        invalidation=["EBIT TTM recovered above threshold"],
    )


def goodwill_concentration(ctx, th):
    gw, ta = ctx.fact("goodwill_and_intangibles"), ctx.fact("total_assets")
    share = safe_div(gw, ta)
    if share is None:
        return unknown_result("Goodwill/intangibles or assets unavailable.")
    flagged = share > th["max_share"]
    return build_result(
        Status.WARNING if flagged else Status.CLEAR,
        f"Goodwill & intangibles / assets = {share:.1%} (max {th['max_share']:.0%}).",
        {"goodwill_share": round(share, 4)},
        materiality=materiality_for_score(max(0.0, share)),
        claim=ClaimCategory.CONFIRMED_FACT,
        input_facts={"goodwill_and_intangibles": gw, "total_assets": ta},
        consequences=["Large intangible balances raise impairment and overpayment risk."],
        innocent=["Organic-developed software capitalised", "Recently acquired high-quality brand"],
        investigation=["Review impairment testing assumptions and acquisition history"],
        resolution=[f"Share falls below {th['max_share']:.0%}"],
        invalidation=["Cash-generating-unit headroom disclosed as comfortable"],
    )


# ---- profitability -------------------------------------------------------------------


def roic_below_wacc(ctx, th):
    roic, wacc = ctx.metric("roic"), ctx.metric("wacc")
    if roic is None or wacc is None:
        return unknown_result("ROIC or WACC unavailable.")
    spread = roic - wacc
    flagged = spread < 0
    return build_result(
        Status.WARNING if flagged else Status.CLEAR,
        f"ROIC {roic:.1%} vs WACC {wacc:.1%} (spread {spread:+.1%}).",
        {"roic": round(roic, 4), "wacc": round(wacc, 4), "spread": round(spread, 4)},
        materiality=materiality_for_score(max(0.0, -spread)),
        input_facts={"roic": roic, "wacc": wacc},
        trend=trend(ctx, "roic"),
        consequences=["Persistent returns below cost of capital destroy value."],
        innocent=["Cyclical trough", "Investor-supported loss-leader phase"],
        investigation=["Check incremental ROIC and reinvestment runway"],
        resolution=["ROIC exceeds WACC"],
        invalidation=["Spread turns positive on a sustained basis"],
    )


def margin_deterioration(ctx, th):
    gm, gm_p = ctx.metric("gross_margin"), ctx.metric("prior_gross_margin")
    om, om_p = ctx.metric("operating_margin"), ctx.metric("prior_operating_margin")
    deltas = [d for d in ((gm - gm_p) if None not in (gm, gm_p) else None, (om - om_p) if None not in (om, om_p) else None) if d is not None]
    if not deltas:
        return unknown_result("Margin history unavailable.")
    worst = min(deltas)
    flagged = worst < -th["max_decline"]
    return build_result(
        Status.WARNING if flagged else Status.CLEAR,
        f"Worst year-over-year margin decline = {worst:+.1%} (max allowed decline {th['max_decline']:.1%}).",
        {
            "worst_margin_delta": round(worst, 4),
            "gross_margin_delta": round(gm - gm_p, 4) if None not in (gm, gm_p) else None,
            "operating_margin_delta": round(om - om_p, 4) if None not in (om, om_p) else None,
        },
        materiality=materiality_for_score(max(0.0, -worst)),
        trend=trend(ctx, "operating_margin"),
        consequences=["Margin erosion can signal pricing pressure or cost inflation."],
        innocent=["Input-cost inflation", "One-off product-mix shift"],
        investigation=["Separate price vs volume vs cost effects"],
        resolution=["Margins stabilise"],
        invalidation=["Cost inflation proven temporary and passed through"],
    )


# ---- accounting integrity ------------------------------------------------------------


# --- finding lifecycle helpers (age / remediation / recurrence) --------------------------
# Thresholds: a restatement or ICFR weakness is only an *active* critical restriction while it is
# recent OR not shown to be corrected. Once a corrective filing / remediation is on record and the
# event is older than the historical window (and there is no recurring event inside the window), it
# is a resolved historical issue: reported (never suppressed) but no longer blocks initiation.
_ACTIVE_WINDOW_DAYS = 3 * 365
_HISTORICAL_WINDOW_DAYS = 3 * 365


def _as_of_date(ctx):
    import datetime as _dt

    raw = str(getattr(ctx, "as_of", None) or "")[:10]
    try:
        return _dt.date.fromisoformat(raw)
    except ValueError:
        return None


def _entry_age_days(entry, today):
    import datetime as _dt

    if today is None:
        return None
    for key in ("filed", "filing_date", "date", "published"):
        raw = str(entry.get(key) or "")[:10]
        if not raw:
            continue
        try:
            return (today - _dt.date.fromisoformat(raw)).days
        except ValueError:
            continue
    return None


def _is_remediated(entry) -> bool:
    return any(entry.get(key) for key in ("remediated", "corrective_filing", "corrective_filing_url", "amended", "reissued"))


def _sorted_by_date(events):
    def _key(entry):
        for k in ("filed", "filing_date", "date", "published"):
            if entry.get(k):
                return str(entry[k])
        return ""

    return sorted(events, key=_key)


_FINANCIAL_CATEGORIES = frozenset({"confirmed_accounting_misstatement", "financial_statement_restatement", "non_reliance_financial_statements"})
_CONTROL_CATEGORIES = frozenset({"non_reliance_internal_control", "auditor_opinion_internal_control", "material_weakness_no_misstatement"})
_INVESTIGATION_CATEGORIES = frozenset({"investigation_or_allegation"})


def _event_category(entry: dict) -> str | None:
    cat = entry.get("category")
    if cat:
        return cat
    # Fall back to classifying the stored summary for events persisted before categorisation.
    try:
        from .control_disclosure import classify_disclosure  # pylint: disable=import-outside-toplevel

        return classify_disclosure(str(entry.get("summary") or ""))
    except Exception:  # pylint: disable=broad-except
        return None


def restatement(ctx, th):
    events = _sorted_by_date(ctx.extra.get("restatements") or ctx.governance.get("restatements") or [])
    if not events:
        return RuleResult(
            status=Status.CLEAR if ctx.extra.get("filings_complete") else Status.UNKNOWN,
            statement="No restatement recorded in covered filings." if ctx.extra.get("filings_complete") else "Restatement coverage unavailable.",
            claim_category=ClaimCategory.CONFIRMED_FACT if ctx.extra.get("filings_complete") else ClaimCategory.MISSING_EVIDENCE,
        )
    today = _as_of_date(ctx)
    dated = [(entry, _entry_age_days(entry, today), _event_category(entry)) for entry in events]
    old_events = [(e, a, c) for e, a, c in dated if a is not None and a > _HISTORICAL_WINDOW_DAYS]
    active_open = [(e, c) for e, a, c in dated if (a is None or a <= _ACTIVE_WINDOW_DAYS) and not _is_remediated(e)]
    evidence = [ctx.evidence[i] for entry in events for i in entry.get("evidence_ids", []) if i in ctx.evidence]
    latest = events[-1]
    categories = [c for _, _, c in dated if c]

    # Financial-statement restatement / confirmed misstatement / recent non-reliance on financial
    # statements that is open -> CRITICAL and blocks initiative.
    active_financial = [c for e, c in active_open if c in _FINANCIAL_CATEGORIES]
    # ICFR non-reliance / auditor ICFR opinion / weakness without misstatement / investigation that
    # is open -> SERIOUS manual review (a control-integrity concern, NOT a financial restatement).
    active_control = [c for e, c in active_open if c in _CONTROL_CATEGORIES or c in _INVESTIGATION_CATEGORIES]

    if active_financial:
        matters = Materiality.HIGH
        return build_result(
            Status.CRITICAL,
            f"Active financial-statement restatement / confirmed misstatement on record; latest: {latest.get('summary', 'restatement')[:160]}.",
            {"active_financial": len(active_financial), "categories": sorted(set(active_financial)), "lifecycle_state": "active"},
            severity=Severity.CRITICAL,
            confidence=Confidence.HIGH,
            materiality=matters,
            claim=ClaimCategory.CONFIRMED_FACT,
            consequences=["A financial-statement restatement or confirmed misstatement undermines confidence in the reported numbers."],
            innocent=["Proactive correction of a technical error", "Immaterial reclassification"],
            investigation=["Review the restatement cause, affected periods and corrective filings"],
            resolution=["Restated statements filed and controls remediated"],
            invalidation=["Restatement determined immaterial and fully remediated"],
            evidence=evidence,
        )
    if active_control:
        # Distinct categories reported once; a control weakness without a misstatement is NOT a
        # financial restatement and never blocks initiative on its own.
        kinds = sorted(set(active_control))
        statement = "Active control-integrity concern(s): " + "; ".join(kinds) + f". Latest: {latest.get('summary', '')[:160]}"
        return build_result(
            Status.SERIOUS,
            statement,
            {"active_control": len(active_control), "categories": kinds, "lifecycle_state": "active"},
            confidence=Confidence.HIGH,
            materiality=Materiality.MEDIUM,
            claim=ClaimCategory.CONFIRMED_FACT,
            consequences=["An internal-control weakness or ICFR non-reliance that did not misstate the financial statements is a confidence/controls concern, not a proven misstatement."],
            innocent=["Control deficiency identified and being remediated", "No misstatement resulted"],
            investigation=["Review the remediation plan, the investigation and whether any misstatement is subsequently confirmed"],
            resolution=["Weaknesses remediated and ICFR found effective"],
            invalidation=["Remediation confirmed and no misstatement identified"],
            evidence=evidence,
        )
    # otherwise: historical / remediated
    if old_events or all(_is_remediated(e) for e, _, _ in dated):
        gold = old_events[-1][0] if old_events else events[-1]
        return build_result(
            Status.WARNING,
            f"Historical control/restatement matter on record, subsequently corrected or remediated (latest: {gold.get('summary', 'restatement')[:120]}); no active recurrence.",
            {"old": len(old_events), "categories": sorted(set(categories)), "lifecycle_state": "resolved_historical"},
            confidence=Confidence.HIGH,
            materiality=Materiality.LOW,
            claim=ClaimCategory.CONFIRMED_FACT,
            consequences=["A resolved historical matter is a modest control-quality note, not a current restriction."],
            innocent=["Fully corrected/remediated in later filings"],
            investigation=["Confirm no recurrence since the corrective filing"],
            resolution=["Resolved historical issue; remains noted"],
            invalidation=["Superseded by a newer active event"],
            evidence=evidence,
        )
    # Recent but remediated -> serious watch, not a hard block.
    return build_result(
        Status.SERIOUS,
        f"Recently disclosed control/restatement matter, remediated within the active window; monitor. Latest: {latest.get('summary', '')[:160]}",
        {"categories": sorted(set(categories)), "lifecycle_state": "recent_remediated"},
        confidence=Confidence.HIGH,
        materiality=Materiality.MEDIUM,
        claim=ClaimCategory.CONFIRMED_FACT,
        consequences=["A recent control matter warrants review of remediation even if corrected."],
        innocent=["Proactive correction"],
        investigation=["Confirm remediation and no recurrence"],
        resolution=["No recurrence for the active window"],
        invalidation=["Controls confirmed effective"],
        evidence=evidence,
    )


def auditor_change(ctx, th):
    info = ctx.governance.get("auditor") or {}
    change = info.get("changed_recently")
    reason = (info.get("change_reason") or "").lower()
    if change is None:
        return unknown_result("Auditor history unavailable.")
    if not change:
        return RuleResult(status=Status.CLEAR, statement="No recent auditor change.", claim_category=ClaimCategory.CONFIRMED_FACT)
    resignation = "resign" in reason or "dismiss" in reason
    return build_result(
        Status.SERIOUS if resignation else Status.WARNING,
        f"Auditor change: {info.get('change_reason', 'reason not disclosed')}.",
        {},
        materiality=Materiality.MEDIUM,
        claim=ClaimCategory.CONFIRMED_FACT,
        consequences=["Auditor turnover — especially resignation — can precede control issues."],
        innocent=["Mandatory audit-firm rotation", "Fee dispute"],
        investigation=["Read the auditor-change disclosure and any disagreements"],
        resolution=["New auditor issues an unqualified opinion"],
        invalidation=["Routine rotation with no disagreements"],
    )


def material_weakness(ctx, th):
    events = _sorted_by_date(ctx.governance.get("internal_control_weaknesses") or [])
    if not events and not ctx.extra.get("filings_complete"):
        return unknown_result("Internal-control coverage unavailable.")
    if not events:
        return RuleResult(status=Status.CLEAR, statement="No material weakness reported.", claim_category=ClaimCategory.CONFIRMED_FACT)
    today = _as_of_date(ctx)
    dated = [(e, _entry_age_days(e, today)) for e in events]
    recent_open = [e for e, a in dated if (a is None or a <= _ACTIVE_WINDOW_DAYS) and not _is_remediated(e)]
    if recent_open:
        return build_result(
            Status.SERIOUS,
            f"{len(recent_open)} current material/internal-control weakness(es) reported.",
            {"recent_open": len(recent_open), "lifecycle_state": "active"},
            confidence=Confidence.HIGH,
            materiality=Materiality.MEDIUM,
            claim=ClaimCategory.CONFIRMED_FACT,
            consequences=["Weaknesses raise the risk that reported numbers are unreliable."],
            innocent=["Recently adopted new system"],
            investigation=["Review remediation plan and status"],
            resolution=["Weakness remediated per management"],
            invalidation=["Independent remediation confirmed"],
        )
    # all weaknesses are old and/or evidenced as remediated -> historical, not an active restriction
    return build_result(
        Status.WARNING,
        f"Historical internal-control weakness(es) on record, remediated and/or outside the active window (n={len(events)}).",
        {"historical": len(events), "lifecycle_state": "resolved_historical"},
        confidence=Confidence.HIGH,
        materiality=Materiality.LOW,
        claim=ClaimCategory.CONFIRMED_FACT,
        consequences=["A remediated historical weakness is a modest control-quality note, not a current restriction."],
        innocent=["Remediated in a later period"],
        investigation=["Confirm remediation disclosure"],
        resolution=["Resolved historical issue; remains noted"],
        invalidation=["Superseded by a newer weakness"],
    )


# ---- diagnostic models ---------------------------------------------------------------


def _diag_result(model_out, *, name, band=None, band_levels=None, extra=None):
    if model_out.get("status") == "refused":
        return RuleResult(status=Status.UNKNOWN, statement=f"{name} refused: {model_out['reason']}", claim_category=ClaimCategory.MISSING_EVIDENCE, calculations={"model": model_out})
    level = model_out.get("band")
    severe = level in (band_levels or ["possible_manipulator", "distress"]) if band_levels else False
    status = status_for(severe, False)
    return RuleResult(
        status=status,
        severity=severity_for_status(status),
        confidence=Confidence.LOW,  # model outputs are indicative, not decisive
        materiality=materiality_for_status(status),
        claim_category=ClaimCategory.STATISTICAL_ANOMALY,
        statement=f"{name}: {model_out.get('score')} -> {level}." + (f" {model_out['interpretation']}" if model_out.get("interpretation") else ""),
        calculations={"model": model_out},
        consequences=["A model breach is a statistical anomaly that warrants investigation, not proof of misconduct."],
        innocent_explanations=["Industry-specific accounting", "High-growth accrual dynamics", "Model developed on a different population"],
        recommended_investigation=["Cross-check with cash-flow quality and disclosure review"],
        resolution_conditions=["Anomaly not corroborated by other evidence across periods"],
        invalidation_conditions=["Adequate explanation and no corroborating anomalies"],
        **(extra or {}),
    )


# ---- pack registration ---------------------------------------------------------------


def register_accounting_rules(registry) -> None:
    V = "1"
    rules = [
        RuleDefinition("ACC_CASH_CONVERSION", V, CATEGORY, "earnings_quality", "OCF vs net income", ("operating_cash_flow", "net_income"), {"min_ratio": 0.85, "critical_ratio": 0.6}, cash_conversion),
        RuleDefinition("ACC_FCF_CONVERSION", V, CATEGORY, "earnings_quality", "Free cash flow conversion", ("net_income",), {"min_ratio": 0.6}, fcf_conversion),
        RuleDefinition("ACC_ACCRUALS", V, CATEGORY, "earnings_quality", "Accrual quality", ("net_income", "operating_cash_flow", "total_assets"), {"max_accrual": 0.10}, accruals_rule),
        RuleDefinition("ACC_RECEIVABLES", V, CATEGORY, "working_capital", "Receivables vs revenue growth", ("receivables",), {"max_gap": 0.10}, receivables_outpacing_revenue),
        RuleDefinition("ACC_CASH_CYCLE", V, CATEGORY, "working_capital", "Cash conversion cycle", (), {"max_deterioration": 15.0}, cash_conversion_cycle),
        RuleDefinition(
            "ACC_LEVERAGE",
            V,
            CATEGORY,
            "balance_sheet",
            "Net debt / EBITDA",
            (),
            {"max_net_debt_over_ebitda": 3.5, "industry_multiplier": 1.0},
            leverage,
            industry_adjustments={"reit": {"max_net_debt_over_ebitda": 6.0}, "utility": {"max_net_debt_over_ebitda": 4.5}, "airline": {"max_net_debt_over_ebitda": 4.5}},
        ),
        RuleDefinition("ACC_INTEREST_COVERAGE", V, CATEGORY, "balance_sheet", "Interest coverage", ("ebit", "interest_expense"), {"min_coverage": 3.0, "critical_coverage": 1.5}, interest_coverage),
        RuleDefinition("ACC_GOODWILL", V, CATEGORY, "balance_sheet", "Goodwill & intangible concentration", (), {"max_share": 0.40}, goodwill_concentration),
        RuleDefinition("ACC_ROIC_WACC", V, CATEGORY, "profitability", "ROIC below cost of capital", (), {}, roic_below_wacc),
        RuleDefinition("ACC_MARGINS", V, CATEGORY, "profitability", "Margin deterioration", (), {"max_decline": 0.03}, margin_deterioration),
        RuleDefinition("ACC_RESTATEMENT", V, CATEGORY, "accounting_integrity", "Restatement", (), {}, restatement),
        RuleDefinition("ACC_AUDITOR_CHANGE", V, CATEGORY, "accounting_integrity", "Auditor change/resignation", (), {}, auditor_change),
        RuleDefinition("ACC_MATERIAL_WEAKNESS", V, CATEGORY, "accounting_integrity", "Internal-control weakness", (), {}, material_weakness),
        RuleDefinition(
            "MODEL_BENEISH_M",
            V,
            CATEGORY,
            "diagnostic_model",
            "Beneish M-Score",
            ("revenue",),
            {},
            lambda ctx, th: _diag_result(beneish_m_score(ctx.facts, ctx.prior_facts, industry=ctx.industry), name="Beneish M-Score", band_levels=["possible_manipulator"]),
            diagnostic_model=True,
            excluded_industries=frozenset({"bank", "insurance", "reit"}),
        ),
        RuleDefinition(
            "MODEL_ALTMAN_Z",
            V,
            CATEGORY,
            "diagnostic_model",
            "Altman Z-Score",
            ("total_assets",),
            {},
            lambda ctx, th: _diag_result(
                altman_z_score(ctx.facts, industry=ctx.industry, variant=ctx.extra.get("altman_variant", "public_manufacturing"), market_value_equity=ctx.extra.get("market_value_equity")),
                name="Altman Z-Score",
                band_levels=["distress"],
            ),
            diagnostic_model=True,
            excluded_industries=frozenset({"bank", "insurance", "reit"}),
        ),
        RuleDefinition(
            "MODEL_PIOTROSKI_F",
            V,
            CATEGORY,
            "diagnostic_model",
            "Piotroski F-Score",
            ("net_income",),
            {},
            lambda ctx, th: _diag_result(piotroski_f_score(ctx.facts, ctx.prior_facts, industry=ctx.industry), name="Piotroski F-Score", band_levels=["weak"]),
            diagnostic_model=True,
            excluded_industries=frozenset({"bank", "insurance", "reit"}),
        ),
    ]
    for rule in rules:
        registry.register(rule)
