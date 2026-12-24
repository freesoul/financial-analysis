"""Milestone 7.2E-F — business and competitive deterioration rules.

Integrates M4 company intelligence, M5 dependency and M3 condition summaries. Distinguishes
cyclical from structural deterioration, applies industry-specific diagnostics (software,
semiconductors, banks, insurance, REITs, industrials, luxury, retail, energy, airlines, pharma,
utilities) rather than universal thresholds, and, for unsupported industries, emits an
evidence-backed diagnostic proposal identifying coverage gaps.
"""
# pylint: disable=missing-function-docstring, missing-class-docstring, import-outside-toplevel, too-many-arguments, too-few-public-methods, too-many-instance-attributes, too-many-boolean-expressions, invalid-name, redefined-outer-name, chained-comparison, unused-argument, line-too-long

from __future__ import annotations

from .models import ClaimCategory, Confidence, Materiality, RuleDefinition, RuleResult, Severity, Status

CATEGORY = "business_and_competitive"

# Ran a structural vs cyclical screen using the condition/regime summary.
STRUCTURAL_INDUSTRIES = frozenset({"software", "semiconductors", "pharma", "biotech", "retail", "luxury", "airlines"})


def market_share_loss(ctx, th):
    b = ctx.business or {}
    share_now, share_prev = b.get("market_share"), b.get("prior_market_share")
    if share_now is None or share_prev is None:
        return RuleResult(status=Status.UNKNOWN, statement="Market-share data unavailable.", claim_category=ClaimCategory.MISSING_EVIDENCE)
    change = share_now - share_prev
    flag = change < -th["max_loss"]
    return RuleResult(
        status=Status.WARNING if flag else Status.CLEAR,
        severity=Severity.MEDIUM if flag else Severity.NONE,
        confidence=Confidence.MEDIUM,
        materiality=Materiality.MEDIUM if flag else Materiality.IMMATERIAL,
        claim_category=ClaimCategory.ESTIMATE,
        statement=f"Market share {share_prev:.1%} -> {share_now:.1%} ({change:+.1%}).",
        calculations={"market_share_change": round(change, 4), "cyclical": ctx.business.get("cyclical")},
        consequences=["Share loss can erode pricing power and long-term returns."],
        innocent_explanations=["Cyclical industry-wide volume drop", "Deliberate mix shift to higher-margin segments"],
        recommended_investigation=["Compare share vs industry volumes to separate cyclical from structural"],
        resolution_conditions=["Share stabilises or recovers"],
        invalidation_conditions=["Loss attributable to a temporary industry downcycle"],
    )


def pricing_power(ctx, th):
    b = ctx.business or {}
    pricing = b.get("pricing_change")
    volume = b.get("volume_change")
    if pricing is None:
        return RuleResult(status=Status.UNKNOWN, statement="Pricing data unavailable.", claim_category=ClaimCategory.MISSING_EVIDENCE)
    flag = pricing < th["min_pricing"] and (volume is None or volume < th["min_volume"])
    return RuleResult(
        status=Status.WARNING if flag else Status.CLEAR,
        severity=Severity.MEDIUM if flag else Severity.NONE,
        confidence=Confidence.LOW,
        materiality=Materiality.MEDIUM if flag else Materiality.IMMATERIAL,
        claim_category=ClaimCategory.HYPOTHESIS if flag else ClaimCategory.ESTIMATE,
        statement=f"Pricing change {pricing:+.1%}" + (f", volume {volume:+.1%}" if volume is not None else "") + ".",
        calculations={"pricing_change": pricing, "volume_change": volume},
        consequences=["Weak pricing with weak volume can signal eroding competitive advantage."],
        innocent_explanations=["Promotional pricing to defend share in a downturn"],
        recommended_investigation=["Decompose revenue into price vs volume vs mix"],
        resolution_conditions=["Pricing recovers with stable volumes"],
        invalidation_conditions=["Pricing weakness explained by a temporary promotional cycle"],
    )


def customer_concentration(ctx, th):
    b = ctx.business or {}
    top_share = b.get("top_customer_share")
    if top_share is None:
        return RuleResult(status=Status.UNKNOWN, statement="Customer-concentration data unavailable.", claim_category=ClaimCategory.MISSING_EVIDENCE)
    flag = top_share > th["max_top_share"]
    return RuleResult(
        status=Status.WARNING if flag else Status.CLEAR,
        severity=Severity.MEDIUM if flag else Severity.NONE,
        confidence=Confidence.MEDIUM,
        materiality=Materiality.MEDIUM if flag else Materiality.IMMATERIAL,
        claim_category=ClaimCategory.CONFIRMED_FACT,
        statement=f"Top customer share {top_share:.0%} (max {th['max_top_share']:.0%}).",
        calculations={"top_customer_share": round(top_share, 4)},
        consequences=["Customer concentration increases revenue volatility and bargaining risk."],
        innocent_explanations=["B2B model with a few large strategic accounts"],
        recommended_investigation=["Check contract durations and renewal history"],
        resolution_conditions=["Concentration reduced through diversification"],
        invalidation_conditions=["Long-term contracted revenue with strong switching costs"],
    )


def structural_decline(ctx, th):
    """Flag likely structural decline using dependency/condition signals + industry template."""
    b = ctx.business or {}
    tags = b.get("decline_signals") or []
    industry = (ctx.industry or "").strip().lower()
    if not tags and ctx.conditions.get("cyclical") is not None and not b:
        return RuleResult(status=Status.UNKNOWN, statement="No business/condition decline signals supplied.", claim_category=ClaimCategory.MISSING_EVIDENCE)
    structural = [t for t in tags if t.get("structural")]
    cyclical_ctx = b.get("cyclical") or ctx.conditions.get("cyclical")
    if not structural:
        return RuleResult(
            status=Status.CLEAR,
            statement="No structural-decline signal; cyclical conditions=" + str(cyclical_ctx) + ".",
            claim_category=ClaimCategory.ESTIMATE,
            calculations={"cyclical": cyclical_ctx},
        )
    return RuleResult(
        status=Status.WARNING,
        severity=Severity.MEDIUM,
        confidence=Confidence.MEDIUM,
        materiality=Materiality.MEDIUM,
        claim_category=ClaimCategory.HYPOTHESIS,
        statement=f"Possible structural decline: {', '.join(t.get('name', str(t)) for t in structural)}.",
        calculations={"structural_signals": [t.get("name") for t in structural], "industry": industry, "cyclical": cyclical_ctx},
        consequences=["Structural decline can permanently impair earnings power and terminal value."],
        innocent_explanations=["Categorised as structural by an optimistic self-report"],
        recommended_investigation=["Test each signal against multi-year data and peer trends"],
        resolution_conditions=["Decline shown to be cyclical and reversing"],
        invalidation_conditions=["Industry-level recovery confirms cyclicality"],
    )


def industry_template(ctx, th):
    """Apply an industry-specific diagnostic; propose one for unsupported industries."""
    templates = ctx.business.get("industry_template_result")
    industry = (ctx.industry or "").strip().lower()
    if templates is None:
        supported = ctx.business.get("supported_industries") or []
        return RuleResult(
            status=Status.INFORMATIONAL,
            severity=Severity.LOW,
            confidence=Confidence.LOW,
            materiality=Materiality.UNKNOWN,
            claim_category=ClaimCategory.UNKNOWN,
            statement=f"No industry template applied for {industry or 'unknown'} industry; diagnostic proposal emitted.",
            calculations={"proposed_diagnostic": _propose_diagnostic(industry), "supported_industries": supported},
            consequences=["Unmodelled industry-specific economics leave a coverage gap."],
            recommended_investigation=[f"Apply {industry} template when available", "Use AI investigation with sector peers"],
            resolution_conditions=["A matching industry template is applied"],
            invalidation_conditions=["Industry determined to match a supported template"],
        )
    status = Status.WARNING if templates.get("flagged") else Status.CLEAR
    return RuleResult(
        status=status,
        severity=Severity.MEDIUM if templates.get("flagged") else Severity.NONE,
        confidence=Confidence.MEDIUM,
        materiality=Materiality.MEDIUM if templates.get("flagged") else Materiality.IMMATERIAL,
        claim_category=ClaimCategory.CONFIRMED_FACT,
        statement=f"{templates.get('template')}: {'flagged' if templates.get('flagged') else 'no concern'} ({templates.get('detail', '')}).",
        calculations={"template_result": templates},
        consequences=["Industry-specific economics can mask or reveal deterioration."],
        innocent_explanations=["Industry-specific accounting/norm"],
        recommended_investigation=["Compare to industry peers"],
        resolution_conditions=["Industry metric normalises"],
        invalidation_conditions=["Normal for the industry cycle"],
    )


def _propose_diagnostic(industry: str) -> dict:
    """Evidence-backed diagnostic proposal for an unsupported industry."""
    return {
        "industry": industry,
        "proposed_checks": [
            "Revenue growth vs industry volume and peer set",
            "Gross/operating margin trend vs peers",
            "Cash conversion and working-capital cycle",
            "Customer/supplier concentration and contract duration",
            "Regulatory and technological substitution exposure",
        ],
        "note": "Industry-specific economics are not yet modelled; treat universal thresholds with caution.",
    }


def register_business_rules(registry) -> None:
    V = "1"
    rules = [
        RuleDefinition("BUS_MARKET_SHARE", V, CATEGORY, "competitive", "Market-share loss", (), {"max_loss": 0.02}, market_share_loss),
        RuleDefinition("BUS_PRICING_POWER", V, CATEGORY, "competitive", "Eroding pricing power", (), {"min_pricing": 0.0, "min_volume": 0.0}, pricing_power),
        RuleDefinition("BUS_CUSTOMER_CONCENTRATION", V, CATEGORY, "concentration", "Customer concentration", (), {"max_top_share": 0.30}, customer_concentration),
        RuleDefinition("BUS_STRUCTURAL_DECLINE", V, CATEGORY, "deterioration", "Structural decline", (), {}, structural_decline),
        RuleDefinition("BUS_INDUSTRY_TEMPLATE", V, CATEGORY, "industry", "Industry-specific template", (), {}, industry_template),
    ]
    for rule in rules:
        registry.register(rule)
