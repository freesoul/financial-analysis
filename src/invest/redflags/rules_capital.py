"""Milestone 7.2E-D — capital allocation quality rules.

Evaluates historical management decisions (acquisitions, buybacks vs dilution, dividends,
reinvestment) using point-in-time information available when the decisions were made. Avoids
hindsight: a decision is judged against the information set at the time, and acquisitions are
flagged for repeated value destruction only when later impairments corroborate overpayment.
"""
# pylint: disable=missing-function-docstring, missing-class-docstring, import-outside-toplevel, too-many-arguments, too-few-public-methods, too-many-instance-attributes, too-many-boolean-expressions, invalid-name, redefined-outer-name, chained-comparison, unused-argument, line-too-long

from __future__ import annotations

from .context import safe_div
from .models import ClaimCategory, Confidence, Materiality, RuleDefinition, RuleResult, Severity, Status

CATEGORY = "capital_allocation"


def buyback_vs_dilution(ctx, th):
    cap = ctx.capital or {}
    net_repurchased = cap.get("net_share_reduction")
    spent = cap.get("buyback_spend")
    dilution = cap.get("sbc_dilution")
    if net_repurchased is None and (spent is None or dilution is None):
        return RuleResult(status=Status.UNKNOWN, statement="Buyback/dilution data unavailable.", claim_category=ClaimCategory.MISSING_EVIDENCE)
    if spent and net_repurchased is not None and net_repurchased < th["min_net_reduction"] and dilution is not None and dilution > th["high_dilution"]:
        return RuleResult(
            status=Status.WARNING,
            severity=Severity.MEDIUM,
            confidence=Confidence.MEDIUM,
            materiality=Materiality.MEDIUM,
            claim_category=ClaimCategory.CONFIRMED_FACT,
            statement=f"Buybacks ({spent:,.0f}) largely offset by SBC dilution {dilution:.1%}; net share reduction {net_repurchased:+.1%}.",
            calculations={"buyback_spend": spent, "sbc_dilution": dilution, "net_share_reduction": net_repurchased},
            consequences=["Buybacks that merely neutralise stock-based-compensation dilution do not reward shareholders."],
            innocent_explanations=["Modest anti-dilution buyback within a high-SBC industry"],
            recommended_investigation=["Compare gross buyback to gross SBC issuance"],
            resolution_conditions=["Net share count meaningfully reduced"],
            invalidation_conditions=["Buybacks shown to reduce shares net of dilution"],
        )
    return RuleResult(status=Status.CLEAR, statement="Buybacks reduce shares net of SBC dilution.", claim_category=ClaimCategory.ESTIMATE)


def debt_funded_buyback(ctx, th):
    cap = ctx.capital or {}
    buybacks = cap.get("buyback_spend")
    debt_increase = cap.get("debt_increase_same_period")
    net_debt = ctx.metric("net_debt")
    ebitda = ctx.metric("ebitda")
    if buybacks is None or debt_increase is None:
        return RuleResult(status=Status.UNKNOWN, statement="Buyback/debt-change data unavailable.", claim_category=ClaimCategory.MISSING_EVIDENCE)
    leverage = safe_div(net_debt, ebitda) if (net_debt is not None and ebitda) else None
    flagged = buybacks > 0 and debt_increase > 0 and debt_increase >= th["debt_coverage_share"] * buybacks and (leverage is None or leverage > th["max_leverage"])
    return RuleResult(
        status=Status.WARNING if flagged else Status.CLEAR,
        severity=Severity.MEDIUM if flagged else Severity.NONE,
        confidence=Confidence.MEDIUM,
        materiality=Materiality.MEDIUM if flagged else Materiality.IMMATERIAL,
        claim_category=ClaimCategory.CONFIRMED_FACT if flagged else ClaimCategory.ESTIMATE,
        statement=(f"Buybacks {buybacks:,.0f} largely funded by debt (+{debt_increase:,.0f}); leverage {leverage:.1f}x." if flagged else "Buybacks not primarily debt-funded."),
        calculations={"buyback_spend": buybacks, "debt_increase": debt_increase, "leverage": leverage},
        consequences=["Debt-funded buybacks transfer future risk to creditors and can raise refinancing risk."],
        innocent_explanations=["Cheap debt vs equity", "Lumpy debt refinancing timing"],
        recommended_investigation=["Inspect debt maturity and covenant schedules"],
        resolution_conditions=["Debt-funded buybacks cease and leverage falls"],
        invalidation_conditions=["Buybacks funded from FCF; debt change due to refinancing"],
    )


def acquisition_value_destruction(ctx, th):
    cap = ctx.capital or {}
    acq = cap.get("acquisitions") or []
    if not acq and cap.get("acquisitions_covered") is not True:
        return RuleResult(status=Status.UNKNOWN, statement="Acquisition history unavailable.", claim_category=ClaimCategory.MISSING_EVIDENCE)
    impaired = [a for a in acq if a.get("subsequent_impairment") and a.get("spend")]
    repeated = len(impaired) >= th["repeat_threshold"]
    if not repeated:
        return RuleResult(status=Status.CLEAR, statement=f"{len(acq)} acquisition(s); no repeated impairment pattern.", claim_category=ClaimCategory.CONFIRMED_FACT)
    return RuleResult(
        status=Status.WARNING,
        severity=Severity.MEDIUM,
        confidence=Confidence.MEDIUM,
        materiality=Materiality.MEDIUM,
        claim_category=ClaimCategory.CONFIRMED_FACT,
        statement=f"{len(impaired)} acquisition(s) later impaired (possible repeated overpayment).",
        calculations={"impaired_acquisitions": len(impaired)},
        consequences=["Repeated acquisition impairments suggest poor capital discipline / empire building."],
        innocent_explanations=["Sector-wide downturn after acquisition", "One-off change in strategic direction"],
        recommended_investigation=["Compare acquisition multiples to subsequent impairment timing"],
        resolution_conditions=["No further impairments; acquisitions earn returns above cost of capital"],
        invalidation_conditions=["Impairment traced to exogenous shock affecting the whole sector"],
        evidence=[e for a in impaired for e in a.get("evidence", [])],
    )


def dilution(ctx, th):
    cap = ctx.capital or {}
    net = cap.get("net_share_reduction")
    if net is None:
        return RuleResult(status=Status.UNKNOWN, statement="Share-count history unavailable.", claim_category=ClaimCategory.MISSING_EVIDENCE)
    # net_share_reduction negative => shares increased (dilution).
    dilution_rate = -net
    flag = dilution_rate > th["max_dilution"]
    return RuleResult(
        status=Status.WARNING if flag else Status.CLEAR,
        severity=Severity.MEDIUM if flag else Severity.NONE,
        confidence=Confidence.MEDIUM,
        materiality=Materiality.MEDIUM if flag else Materiality.IMMATERIAL,
        claim_category=ClaimCategory.CONFIRMED_FACT,
        statement=f"Net share count change {net:+.1%} (dilution {dilution_rate:+.1%}).",
        calculations={"net_share_reduction": net},
        consequences=["Excessive dilution erodes per-share value and investor returns."],
        innocent_explanations=["Growth-stage equity raise", "Merger done partly in stock"],
        recommended_investigation=["Separate SBC, equity raise and M&A stock issuance"],
        resolution_conditions=["Dilution below threshold"],
        invalidation_conditions=["Dilution for accretive acquisition with clear per-share benefit"],
    )


def dividend_sustainability(ctx, th):
    fcf = ctx.metric("free_cash_flow")
    if fcf is None and ctx.fact("operating_cash_flow") is not None and ctx.fact("capex") is not None:
        fcf = ctx.fact("operating_cash_flow") - ctx.fact("capex")
    dividends = ctx.capital.get("dividends_paid") or ctx.metric("dividends_paid")
    if fcf is None or dividends is None:
        return RuleResult(status=Status.UNKNOWN, statement="FCF/dividend data unavailable.", claim_category=ClaimCategory.MISSING_EVIDENCE)
    payout = safe_div(abs(dividends), fcf)
    flagged = payout is not None and (payout > th["max_payout"] or (fcf < 0 and dividends > 0))
    return RuleResult(
        status=Status.WARNING if flagged else Status.CLEAR,
        severity=Severity.MEDIUM if flagged else Severity.NONE,
        confidence=Confidence.MEDIUM,
        materiality=Materiality.MEDIUM if flagged else Materiality.IMMATERIAL,
        claim_category=ClaimCategory.CONFIRMED_FACT,
        statement=(f"Dividend / FCF = {payout:.0%} (max {th['max_payout']:.0%})" if payout is not None else f"FCF {fcf:,.0f} with dividends {dividends:,.0f}")
        + (" — payout likely unsustainable." if flagged else "."),
        calculations={"dividend_payout_of_fcf": round(payout, 4) if payout is not None else None, "fcf": fcf, "dividends": dividends},
        consequences=["Dividends exceeding free cash flow may be debt-funded and cut in a downturn."],
        innocent_explanations=["Temporary capex spike", "Strong cash balance funding a transition year"],
        recommended_investigation=["Compare payout to through-cycle FCF"],
        resolution_conditions=["FCF fully covers dividends"],
        invalidation_conditions=["Cash reserves demonstrably cover the gap temporarily"],
    )


def incremental_roic(ctx, th):
    roic_series = ctx.series("roic")
    if len(roic_series) < th["min_periods"] + 1:
        return RuleResult(status=Status.UNKNOWN, statement="Insufficient ROIC history for incremental ROIC.", claim_category=ClaimCategory.MISSING_EVIDENCE)
    first, last = roic_series[0][1], roic_series[-1][1]
    years = len(roic_series) - 1
    # Simplified incremental proxy: change in ROIC over the window (declining reinvestment quality).
    declining = last < first - th["max_decline"]
    return RuleResult(
        status=Status.WARNING if declining else Status.CLEAR,
        severity=Severity.MEDIUM if declining else Severity.NONE,
        confidence=Confidence.MEDIUM,
        materiality=Materiality.MEDIUM if declining else Materiality.IMMATERIAL,
        claim_category=ClaimCategory.ESTIMATE,
        statement=f"ROIC moved {first:.1%} -> {last:.1%} over {years}y (declining reinvestment quality={declining}).",
        calculations={"roic_first": first, "roic_last": last, "years": years},
        trend={"first": first, "last": last, "n": len(roic_series)},
        consequences=["Falling ROIC on a growing asset base signals diminishing returns on reinvestment."],
        innocent_explanations=["Cyclical margin trough", "Front-loaded growth investment"],
        recommended_investigation=["Compute cohort-level incremental returns on new capital"],
        resolution_conditions=["ROIC stabilises or improves"],
        invalidation_conditions=["Decline explained by a disclosed investment cycle"],
    )


def register_capital_rules(registry) -> None:
    V = "1"
    rules = [
        RuleDefinition("CAP_BUYBACK_DILUTION", V, CATEGORY, "buybacks", "Buybacks offset only by dilution", (), {"min_net_reduction": 0.005, "high_dilution": 0.02}, buyback_vs_dilution),
        RuleDefinition("CAP_DEBT_BUYBACK", V, CATEGORY, "buybacks", "Debt-funded buybacks", (), {"debt_coverage_share": 0.5, "max_leverage": 3.0}, debt_funded_buyback),
        RuleDefinition("CAP_ACQUISITIONS", V, CATEGORY, "acquisitions", "Repeated value-destructive acquisitions", (), {"repeat_threshold": 2}, acquisition_value_destruction),
        RuleDefinition("CAP_DILUTION", V, CATEGORY, "equity", "Excessive dilution", (), {"max_dilution": 0.05}, dilution),
        RuleDefinition("CAP_DIVIDEND", V, CATEGORY, "dividends", "Unsustainable dividend payout", (), {"max_payout": 1.0}, dividend_sustainability),
        RuleDefinition("CAP_INCREMENTAL_ROIC", V, CATEGORY, "reinvestment", "Declining incremental ROIC", ("net_income",), {"min_periods": 2, "max_decline": 0.03}, incremental_roic),
    ]
    for rule in rules:
        registry.register(rule)
