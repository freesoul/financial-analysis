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

CATEGORY = "accounting_and_financial_quality"


def _ev(ctx, *names):
    """Build evidence refs from fact evidence ids for the given fact names."""
    ids = ctx.evidence_ids(*names)
    return [ctx.evidence[i] for i in ids if i in ctx.evidence]


def _materiality(score: float) -> Materiality:
    if score >= 0.15:
        return Materiality.HIGH
    if score >= 0.07:
        return Materiality.MEDIUM
    if score > 0:
        return Materiality.LOW
    return Materiality.IMMATERIAL


# ---- earnings quality ----------------------------------------------------------------


def cash_conversion(ctx, th):
    ocf, ni = ctx.fact("operating_cash_flow"), ctx.fact("net_income")
    if ocf is None or ni is None or ni <= 0:
        return RuleResult(status=Status.UNKNOWN, statement="OCF or positive net income unavailable.", claim_category=ClaimCategory.MISSING_EVIDENCE)
    ratio = ocf / ni
    flagged = ratio < th["min_ratio"]
    conversions = {"ocf_over_ni": round(ratio, 4)}
    return RuleResult(
        status=Status.SERIOUS if ratio < th["critical_ratio"] else (Status.WARNING if flagged else Status.CLEAR),
        severity=Severity.HIGH if ratio < th["critical_ratio"] else (Severity.MEDIUM if flagged else Severity.NONE),
        confidence=Confidence.MEDIUM,
        materiality=_materiality(max(0.0, th["min_ratio"] - ratio)),
        claim_category=ClaimCategory.CONFIRMED_FACT if flagged else ClaimCategory.ESTIMATE,
        statement=f"Operating cash flow / net income = {ratio:.2f} (min {th['min_ratio']:.2f}).",
        calculations=conversions,
        input_facts={"operating_cash_flow": ocf, "net_income": ni},
        trend=_trend(ctx, "ocf_over_ni"),
        consequences=["Weak cash conversion can signal aggressive revenue recognition or receivables build."],
        innocent_explanations=["Rapid growth ties cash into working capital", "One-off tax or litigation cash outflow"],
        counterevidence=[f"FCF conversion {ctx.metric('fcf_conversion')}"] if ctx.metric("fcf_conversion") is not None else [],
        recommended_investigation=["Decompose OCF into NI, D&A, working-capital and non-cash lines", "Inspect receivables ageing"],
        resolution_conditions=[f"OCF/NI recovers above {th['min_ratio']:.2f} for two periods"],
        invalidation_conditions=["A verified explanation (e.g., disclosed seasonal build) accounts for the gap"],
        evidence=_ev(ctx, "operating_cash_flow", "net_income"),
    )


def fcf_conversion(ctx, th):
    fcf, ni = ctx.metric("free_cash_flow"), ctx.fact("net_income")
    if fcf is None and ctx.fact("operating_cash_flow") is not None and ctx.fact("capex") is not None:
        fcf = ctx.fact("operating_cash_flow") - ctx.fact("capex")
    if fcf is None or ni is None or ni <= 0:
        return RuleResult(status=Status.UNKNOWN, statement="FCF or positive net income unavailable.", claim_category=ClaimCategory.MISSING_EVIDENCE)
    conv = fcf / ni
    flagged = conv < th["min_ratio"]
    return RuleResult(
        status=Status.WARNING if flagged else Status.CLEAR,
        severity=Severity.MEDIUM if flagged else Severity.NONE,
        confidence=Confidence.MEDIUM,
        materiality=_materiality(max(0.0, th["min_ratio"] - conv)),
        claim_category=ClaimCategory.ESTIMATE,
        statement=f"Free-cash-flow conversion (FCF/NI) = {conv:.2f}.",
        calculations={"fcf_over_ni": round(conv, 4)},
        input_facts={"free_cash_flow": fcf, "net_income": ni},
        consequences=["Low FCF conversion limits reinvestment and dividend capacity."],
        innocent_explanations=["Heavy growth capex", "Cyclical inventory build"],
        recommended_investigation=["Separate maintenance vs growth capex"],
        resolution_conditions=[f"FCF conversion above {th['min_ratio']:.2f}"],
        invalidation_conditions=["Disclosed one-off capex fully explains the shortfall"],
    )


def accruals_rule(ctx, th):
    acc = accrual_ratios(ctx.facts, ctx.prior_facts)
    ratio = acc["cash_flow_accrual_ratio"]
    if ratio is None:
        return RuleResult(status=Status.UNKNOWN, statement="Accrual inputs unavailable.", claim_category=ClaimCategory.MISSING_EVIDENCE)
    flagged = ratio > th["max_accrual"]
    return RuleResult(
        status=Status.WARNING if flagged else Status.CLEAR,
        severity=Severity.MEDIUM if flagged else Severity.NONE,
        confidence=Confidence.MEDIUM,
        materiality=_materiality(max(0.0, ratio) if flagged else 0.0),
        claim_category=ClaimCategory.STATISTICAL_ANOMALY if flagged else ClaimCategory.ESTIMATE,
        statement=f"Cash-flow accrual ratio (NI-CFO)/TA = {ratio:.3f} (max {th['max_accrual']:.3f}).",
        calculations=acc,
        input_facts={"net_income": ctx.fact("net_income"), "operating_cash_flow": ctx.fact("operating_cash_flow"), "total_assets": ctx.fact("total_assets")},
        consequences=["High positive accruals have historically preceded weaker earnings persistence."],
        innocent_explanations=["Revenue growth on credit", "Non-cash gains (fair-value, FX)"],
        counterevidence=[f"Balance-sheet accrual {acc['balance_sheet_accrual_ratio']}"] if acc["balance_sheet_accrual_ratio"] is not None else [],
        recommended_investigation=["Review the accrual composition (receivables, inventory, deferred items)"],
        resolution_conditions=[f"Accrual ratio below {th['max_accrual']:.3f}"],
        invalidation_conditions=["Accruals traced to disclosed non-recurring non-cash items"],
    )


# ---- working capital -----------------------------------------------------------------


def receivables_outpacing_revenue(ctx, th):
    rc, rp = ctx.fact("receivables"), ctx.prior("receivables")
    sc, sp = ctx.fact("revenue"), ctx.prior("revenue")
    rc_g = pct_change(rc, rp)
    rev_g = pct_change(sc, sp)
    if rc_g is None or rev_g is None:
        return RuleResult(status=Status.UNKNOWN, statement="Receivables/revenue history unavailable.", claim_category=ClaimCategory.MISSING_EVIDENCE)
    gap = rc_g - rev_g
    flagged = gap > th["max_gap"]
    return RuleResult(
        status=Status.WARNING if flagged else Status.CLEAR,
        severity=Severity.MEDIUM if flagged else Severity.NONE,
        confidence=Confidence.MEDIUM,
        materiality=_materiality(max(0.0, gap)),
        claim_category=ClaimCategory.CONFIRMED_FACT if flagged else ClaimCategory.ESTIMATE,
        statement=f"Receivables grew {rc_g:+.1%} vs revenue {rev_g:+.1%} (gap {gap:+.1%}).",
        calculations={"receivables_growth": round(rc_g, 4), "revenue_growth": round(rev_g, 4), "gap": round(gap, 4)},
        input_facts={"receivables": rc, "prior_receivables": rp, "revenue": sc, "prior_revenue": sp},
        consequences=["Faster receivables growth can indicate channel stuffing or looser credit terms."],
        innocent_explanations=["Sales mix shift to longer-terms customers", "New large enterprise contracts"],
        recommended_investigation=["Compute DSO", "Check allowance for credit losses"],
        resolution_conditions=["Receivables growth returns in line with revenue"],
        invalidation_conditions=["Disclosed customer/geography mix explains the rise"],
        evidence=_ev(ctx, "receivables", "revenue"),
    )


def cash_conversion_cycle(ctx, th):
    dso, dio, dpo = ctx.metric("dso"), ctx.metric("dio"), ctx.metric("dpo")
    if None in (dso, dio, dpo):
        return RuleResult(status=Status.UNKNOWN, statement="DSO/DIO/DPO unavailable.", claim_category=ClaimCategory.MISSING_EVIDENCE)
    ccc = dso + dio - dpo
    prior_ccc = ctx.metric("prior_cash_conversion_cycle")
    worsening = prior_ccc is not None and (ccc - prior_ccc) > th["max_deterioration"]
    return RuleResult(
        status=Status.WARNING if worsening else Status.CLEAR,
        severity=Severity.MEDIUM if worsening else Severity.NONE,
        confidence=Confidence.MEDIUM,
        materiality=_materiality((ccc - prior_ccc) if (worsening and prior_ccc is not None) else 0.0),
        claim_category=ClaimCategory.ESTIMATE,
        statement=f"Cash conversion cycle = {ccc:.0f} days" + (f"; deteriorated {ccc - prior_ccc:+.0f} days." if prior_ccc is not None else "."),
        calculations={"dso": dso, "dio": dio, "dpo": dpo, "ccc": round(ccc, 2), "prior_ccc": prior_ccc},
        consequences=["A lengthening CCC consumes cash and can mask operating stress."],
        innocent_explanations=["Seasonal timing", "Deliberate inventory build for demand"],
        recommended_investigation=["Trend DSO/DIO/DPO over 3 periods"],
        resolution_conditions=["CCC stabilises or improves"],
        invalidation_conditions=["Seasonality explains the shift"],
    )


# ---- balance sheet -------------------------------------------------------------------


def leverage(ctx, th):
    nd, ebitda = ctx.metric("net_debt"), ctx.metric("ebitda")
    ratio = safe_div(nd, ebitda) if nd is not None else ctx.metric("net_debt_over_ebitda")
    if ratio is None:
        return RuleResult(status=Status.UNKNOWN, statement="Net debt / EBITDA unavailable.", claim_category=ClaimCategory.MISSING_EVIDENCE)
    limit = th["max_net_debt_over_ebitda"] * th.get("industry_multiplier", 1.0)
    flagged = ratio > limit
    return RuleResult(
        status=Status.SERIOUS if ratio > limit * 1.5 else (Status.WARNING if flagged else Status.CLEAR),
        severity=Severity.HIGH if ratio > limit * 1.5 else (Severity.MEDIUM if flagged else Severity.NONE),
        confidence=Confidence.HIGH,
        materiality=_materiality(max(0.0, (ratio - limit) / max(limit, 1e-9)) / 4),
        claim_category=ClaimCategory.CONFIRMED_FACT,
        statement=f"Net debt / EBITDA = {ratio:.2f}x (limit {limit:.2f}x for industry).",
        calculations={"net_debt_over_ebitda": round(ratio, 3), "limit": round(limit, 3)},
        input_facts={"net_debt": nd, "ebitda": ebitda},
        trend=_trend(ctx, "net_debt_over_ebitda"),
        consequences=["High leverage magnifies down-cycle stress and refinancing risk."],
        innocent_explanations=["Recently funded value-accretive acquisition", "Leveraged but contracted revenue"],
        recommended_investigation=["Inspect debt maturity profile and covenants"],
        resolution_conditions=["Leverage falls below the industry limit"],
        invalidation_conditions=["Contractual deleveraging path on track"],
    )


def interest_coverage(ctx, th):
    ebit, interest = ctx.fact("ebit"), ctx.fact("interest_expense")
    cov = safe_div(ebit, interest) if interest else None
    if cov is None:
        return RuleResult(status=Status.UNKNOWN, statement="EBIT / interest unavailable.", claim_category=ClaimCategory.MISSING_EVIDENCE)
    flagged = cov < th["min_coverage"]
    return RuleResult(
        status=Status.SERIOUS if cov < th["critical_coverage"] else (Status.WARNING if flagged else Status.CLEAR),
        severity=Severity.HIGH if cov < th["critical_coverage"] else (Severity.MEDIUM if flagged else Severity.NONE),
        confidence=Confidence.HIGH,
        claim_category=ClaimCategory.CONFIRMED_FACT,
        statement=f"EBIT / interest = {cov:.1f}x (min {th['min_coverage']:.1f}x).",
        calculations={"interest_coverage": round(cov, 2)},
        input_facts={"ebit": ebit, "interest_expense": interest},
        consequences=["Thin interest coverage raises refinancing and going-concern risk."],
        innocent_explanations=["Temporary low-rate fixed debt", "Cyclical EBIT trough"],
        recommended_investigation=["Check covenant headroom"],
        resolution_conditions=[f"Coverage above {th['min_coverage']:.1f}x"],
        invalidation_conditions=["EBIT TTM recovered above threshold"],
    )


def goodwill_concentration(ctx, th):
    gw, ta = ctx.fact("goodwill_and_intangibles"), ctx.fact("total_assets")
    share = safe_div(gw, ta)
    if share is None:
        return RuleResult(status=Status.UNKNOWN, statement="Goodwill/intangibles or assets unavailable.", claim_category=ClaimCategory.MISSING_EVIDENCE)
    flagged = share > th["max_share"]
    return RuleResult(
        status=Status.WARNING if flagged else Status.CLEAR,
        severity=Severity.MEDIUM if flagged else Severity.NONE,
        confidence=Confidence.MEDIUM,
        materiality=_materiality(max(0.0, share)),
        claim_category=ClaimCategory.CONFIRMED_FACT,
        statement=f"Goodwill & intangibles / assets = {share:.1%} (max {th['max_share']:.0%}).",
        calculations={"goodwill_share": round(share, 4)},
        input_facts={"goodwill_and_intangibles": gw, "total_assets": ta},
        consequences=["Large intangible balances raise impairment and overpayment risk."],
        innocent_explanations=["Organic-developed software capitalised", "Recently acquired high-quality brand"],
        recommended_investigation=["Review impairment testing assumptions and acquisition history"],
        resolution_conditions=[f"Share falls below {th['max_share']:.0%}"],
        invalidation_conditions=["Cash-generating-unit headroom disclosed as comfortable"],
    )


# ---- profitability -------------------------------------------------------------------


def roic_below_wacc(ctx, th):
    roic, wacc = ctx.metric("roic"), ctx.metric("wacc")
    if roic is None or wacc is None:
        return RuleResult(status=Status.UNKNOWN, statement="ROIC or WACC unavailable.", claim_category=ClaimCategory.MISSING_EVIDENCE)
    spread = roic - wacc
    flagged = spread < 0
    return RuleResult(
        status=Status.WARNING if flagged else Status.CLEAR,
        severity=Severity.MEDIUM if flagged else Severity.NONE,
        confidence=Confidence.MEDIUM,
        materiality=_materiality(max(0.0, -spread)),
        claim_category=ClaimCategory.ESTIMATE,
        statement=f"ROIC {roic:.1%} vs WACC {wacc:.1%} (spread {spread:+.1%}).",
        calculations={"roic": round(roic, 4), "wacc": round(wacc, 4), "spread": round(spread, 4)},
        input_facts={"roic": roic, "wacc": wacc},
        trend=_trend(ctx, "roic"),
        consequences=["Persistent returns below cost of capital destroy value."],
        innocent_explanations=["Cyclical trough", "Investor-supported loss-leader phase"],
        recommended_investigation=["Check incremental ROIC and reinvestment runway"],
        resolution_conditions=["ROIC exceeds WACC"],
        invalidation_conditions=["Spread turns positive on a sustained basis"],
    )


def margin_deterioration(ctx, th):
    gm, gm_p = ctx.metric("gross_margin"), ctx.metric("prior_gross_margin")
    om, om_p = ctx.metric("operating_margin"), ctx.metric("prior_operating_margin")
    deltas = [d for d in ((gm - gm_p) if None not in (gm, gm_p) else None, (om - om_p) if None not in (om, om_p) else None) if d is not None]
    if not deltas:
        return RuleResult(status=Status.UNKNOWN, statement="Margin history unavailable.", claim_category=ClaimCategory.MISSING_EVIDENCE)
    worst = min(deltas)
    flagged = worst < -th["max_decline"]
    return RuleResult(
        status=Status.WARNING if flagged else Status.CLEAR,
        severity=Severity.MEDIUM if flagged else Severity.NONE,
        confidence=Confidence.MEDIUM,
        materiality=_materiality(max(0.0, -worst)),
        claim_category=ClaimCategory.ESTIMATE,
        statement=f"Worst year-over-year margin decline = {worst:+.1%} (max allowed decline {th['max_decline']:.1%}).",
        calculations={
            "worst_margin_delta": round(worst, 4),
            "gross_margin_delta": round(gm - gm_p, 4) if None not in (gm, gm_p) else None,
            "operating_margin_delta": round(om - om_p, 4) if None not in (om, om_p) else None,
        },
        trend=_trend(ctx, "operating_margin"),
        consequences=["Margin erosion can signal pricing pressure or cost inflation."],
        innocent_explanations=["Input-cost inflation", "One-off product-mix shift"],
        recommended_investigation=["Separate price vs volume vs cost effects"],
        resolution_conditions=["Margins stabilise"],
        invalidation_conditions=["Cost inflation proven temporary and passed through"],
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
        return RuleResult(
            status=Status.CRITICAL,
            severity=Severity.CRITICAL,
            confidence=Confidence.HIGH,
            materiality=matters,
            claim_category=ClaimCategory.CONFIRMED_FACT,
            statement=f"Active financial-statement restatement / confirmed misstatement on record; latest: {latest.get('summary', 'restatement')[:160]}.",
            calculations={"active_financial": len(active_financial), "categories": sorted(set(active_financial)), "lifecycle_state": "active"},
            consequences=["A financial-statement restatement or confirmed misstatement undermines confidence in the reported numbers."],
            innocent_explanations=["Proactive correction of a technical error", "Immaterial reclassification"],
            recommended_investigation=["Review the restatement cause, affected periods and corrective filings"],
            resolution_conditions=["Restated statements filed and controls remediated"],
            invalidation_conditions=["Restatement determined immaterial and fully remediated"],
            evidence=evidence,
        )
    if active_control:
        # Distinct categories reported once; a control weakness without a misstatement is NOT a
        # financial restatement and never blocks initiative on its own.
        kinds = sorted(set(active_control))
        statement = "Active control-integrity concern(s): " + "; ".join(kinds) + f". Latest: {latest.get('summary', '')[:160]}"
        return RuleResult(
            status=Status.SERIOUS,
            severity=Severity.HIGH,
            confidence=Confidence.HIGH,
            materiality=Materiality.MEDIUM,
            claim_category=ClaimCategory.CONFIRMED_FACT,
            statement=statement,
            calculations={"active_control": len(active_control), "categories": kinds, "lifecycle_state": "active"},
            consequences=["An internal-control weakness or ICFR non-reliance that did not misstate the financial statements is a confidence/controls concern, not a proven misstatement."],
            innocent_explanations=["Control deficiency identified and being remediated", "No misstatement resulted"],
            recommended_investigation=["Review the remediation plan, the investigation and whether any misstatement is subsequently confirmed"],
            resolution_conditions=["Weaknesses remediated and ICFR found effective"],
            invalidation_conditions=["Remediation confirmed and no misstatement identified"],
            evidence=evidence,
        )
    # otherwise: historical / remediated
    if old_events or all(_is_remediated(e) for e, _, _ in dated):
        gold = old_events[-1][0] if old_events else events[-1]
        return RuleResult(
            status=Status.WARNING,
            severity=Severity.MEDIUM,
            confidence=Confidence.HIGH,
            materiality=Materiality.LOW,
            claim_category=ClaimCategory.CONFIRMED_FACT,
            statement=(f"Historical control/restatement matter on record, subsequently corrected or remediated (latest: {gold.get('summary', 'restatement')[:120]}); no active recurrence."),
            calculations={"old": len(old_events), "categories": sorted(set(categories)), "lifecycle_state": "resolved_historical"},
            consequences=["A resolved historical matter is a modest control-quality note, not a current restriction."],
            innocent_explanations=["Fully corrected/remediated in later filings"],
            recommended_investigation=["Confirm no recurrence since the corrective filing"],
            resolution_conditions=["Resolved historical issue; remains noted"],
            invalidation_conditions=["Superseded by a newer active event"],
            evidence=evidence,
        )
    # Recent but remediated -> serious watch, not a hard block.
    return RuleResult(
        status=Status.SERIOUS,
        severity=Severity.HIGH,
        confidence=Confidence.HIGH,
        materiality=Materiality.MEDIUM,
        claim_category=ClaimCategory.CONFIRMED_FACT,
        statement=f"Recently disclosed control/restatement matter, remediated within the active window; monitor. Latest: {latest.get('summary', '')[:160]}",
        calculations={"categories": sorted(set(categories)), "lifecycle_state": "recent_remediated"},
        consequences=["A recent control matter warrants review of remediation even if corrected."],
        innocent_explanations=["Proactive correction"],
        recommended_investigation=["Confirm remediation and no recurrence"],
        resolution_conditions=["No recurrence for the active window"],
        invalidation_conditions=["Controls confirmed effective"],
        evidence=evidence,
    )


def auditor_change(ctx, th):
    info = ctx.governance.get("auditor") or {}
    change = info.get("changed_recently")
    reason = (info.get("change_reason") or "").lower()
    if change is None:
        return RuleResult(status=Status.UNKNOWN, statement="Auditor history unavailable.", claim_category=ClaimCategory.MISSING_EVIDENCE)
    if not change:
        return RuleResult(status=Status.CLEAR, statement="No recent auditor change.", claim_category=ClaimCategory.CONFIRMED_FACT)
    resignation = "resign" in reason or "dismiss" in reason
    return RuleResult(
        status=Status.SERIOUS if resignation else Status.WARNING,
        severity=Severity.HIGH if resignation else Severity.MEDIUM,
        confidence=Confidence.MEDIUM,
        materiality=Materiality.MEDIUM,
        claim_category=ClaimCategory.CONFIRMED_FACT,
        statement=f"Auditor change: {info.get('change_reason', 'reason not disclosed')}.",
        calculations={},
        consequences=["Auditor turnover — especially resignation — can precede control issues."],
        innocent_explanations=["Mandatory audit-firm rotation", "Fee dispute"],
        recommended_investigation=["Read the auditor-change disclosure and any disagreements"],
        resolution_conditions=["New auditor issues an unqualified opinion"],
        invalidation_conditions=["Routine rotation with no disagreements"],
    )


def material_weakness(ctx, th):
    events = _sorted_by_date(ctx.governance.get("internal_control_weaknesses") or [])
    if not events and not ctx.extra.get("filings_complete"):
        return RuleResult(status=Status.UNKNOWN, statement="Internal-control coverage unavailable.", claim_category=ClaimCategory.MISSING_EVIDENCE)
    if not events:
        return RuleResult(status=Status.CLEAR, statement="No material weakness reported.", claim_category=ClaimCategory.CONFIRMED_FACT)
    today = _as_of_date(ctx)
    dated = [(e, _entry_age_days(e, today)) for e in events]
    recent_open = [e for e, a in dated if (a is None or a <= _ACTIVE_WINDOW_DAYS) and not _is_remediated(e)]
    if recent_open:
        return RuleResult(
            status=Status.SERIOUS,
            severity=Severity.HIGH,
            confidence=Confidence.HIGH,
            materiality=Materiality.MEDIUM,
            claim_category=ClaimCategory.CONFIRMED_FACT,
            statement=f"{len(recent_open)} current material/internal-control weakness(es) reported.",
            calculations={"recent_open": len(recent_open), "lifecycle_state": "active"},
            consequences=["Weaknesses raise the risk that reported numbers are unreliable."],
            innocent_explanations=["Recently adopted new system"],
            recommended_investigation=["Review remediation plan and status"],
            resolution_conditions=["Weakness remediated per management"],
            invalidation_conditions=["Independent remediation confirmed"],
        )
    # all weaknesses are old and/or evidenced as remediated -> historical, not an active restriction
    return RuleResult(
        status=Status.WARNING,
        severity=Severity.MEDIUM,
        confidence=Confidence.HIGH,
        materiality=Materiality.LOW,
        claim_category=ClaimCategory.CONFIRMED_FACT,
        statement=f"Historical internal-control weakness(es) on record, remediated and/or outside the active window (n={len(events)}).",
        calculations={"historical": len(events), "lifecycle_state": "resolved_historical"},
        consequences=["A remediated historical weakness is a modest control-quality note, not a current restriction."],
        innocent_explanations=["Remediated in a later period"],
        recommended_investigation=["Confirm remediation disclosure"],
        resolution_conditions=["Resolved historical issue; remains noted"],
        invalidation_conditions=["Superseded by a newer weakness"],
    )


# ---- diagnostic models ---------------------------------------------------------------


def _diag_result(model_out, *, name, band=None, band_levels=None, extra=None):
    if model_out.get("status") == "refused":
        return RuleResult(status=Status.UNKNOWN, statement=f"{name} refused: {model_out['reason']}", claim_category=ClaimCategory.MISSING_EVIDENCE, calculations={"model": model_out})
    level = model_out.get("band")
    severe = level in (band_levels or ["possible_manipulator", "distress"]) if band_levels else False
    return RuleResult(
        status=Status.WARNING if severe else Status.CLEAR,
        severity=Severity.MEDIUM if severe else Severity.NONE,
        confidence=Confidence.LOW,  # model outputs are indicative, not decisive
        materiality=Materiality.MEDIUM if severe else Materiality.IMMATERIAL,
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


def _trend(ctx, metric_name):
    series = ctx.series(metric_name)
    if len(series) < 2:
        return {}
    vals = [v for _, v in series if v is not None]
    if len(vals) < 2:
        return {}
    return {"direction": "up" if vals[-1] > vals[0] else ("down" if vals[-1] < vals[0] else "flat"), "first": vals[0], "last": vals[-1], "n": len(vals)}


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
