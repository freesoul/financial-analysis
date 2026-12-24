"""Milestone 7.2E-F — industry-specific rule pack (``IND_*``).

Economically applicable diagnostics for software, semiconductors, banks, REITs, luxury,
energy and pharmaceuticals. Every rule declares ``applicable_industries`` so it is
``NOT_APPLICABLE`` everywhere else; generic industrial ratios are never applied to a bank or
a REIT. When the evidence a rule needs is absent the rule returns ``UNKNOWN`` with an explicit
missing-evidence statement — never ``CLEAR``. Statistical relations are classified as
``estimate``/``statistical_anomaly``, not as misconduct.

Scope shapes (read from ``ctx.business``; the scope names match ``coverage.RULE_EVIDENCE``):

* ``software`` (``IND_SOFTWARE_NRR``/``IND_SOFTWARE_RPO``)::

      {"nrr": 1.05, "rpo_growth": 0.10, "revenue_growth": 0.08,
       "gross_retention": 0.95, "bookings_growth": 0.12, "evidence_ids": [...]}

* ``top_customer_share`` (float, the scope key ``customer_concentration`` used by
  ``IND_SEMI_CUSTOMER_CONCENTRATION``): ``ctx.business["top_customer_share"] = 0.22``.
* ``bank_capital``::

      {"cet1_ratio": 0.12, "tier1_ratio": 0.13, "leverage_ratio": 0.055,
       "min_cet1": 0.07, "min_tier1": 0.085, "evidence_ids": [...]}

* ``bank_asset_quality``::

      {"npl_ratio": 0.02, "npl_coverage_ratio": 1.10,
       "provision_to_loans": 0.008, "charge_off_ratio": 0.005, "evidence_ids": [...]}

* ``bank_funding``::

      {"loan_to_deposit": 0.95, "deposit_growth": 0.04,
       "wholesale_funding_share": 0.20, "uninsured_deposit_share": 0.25, "evidence_ids": [...]}

* ``reit_affo``: ``{"affo_ps": 4.2, "dividend_ps": 3.0, "ffo_ps": 4.6, "affo_growth": 0.05}``
* ``reit_occupancy``: ``{"occupancy": 0.94, "prior_occupancy": 0.95, "same_store_noi_growth": 0.02}``
* ``reit_leases``: ``{"wale_years": 6.5, "lease_expiry_next_2y_share": 0.15,
  "tenant_concentration": 0.10, "renewal_spread": 0.03}``
* ``reit_debt``: ``{"debt_due_next_2y": 500, "liquidity": 800, "net_debt_over_ebitda": 5.0,
  "interest_coverage": 3.0, "weighted_avg_maturity_years": 4.5}``
* ``luxury``: ``{"price_increase": 0.06, "volume_growth": 0.03, "gross_margin": 0.68,
  "prior_gross_margin": 0.67, "asp_growth": 0.05}``
* ``energy_reserves``: ``{"reserve_life_years": 10.0, "replacement_ratio": 1.1,
  "proved_share": 0.80, "reserve_growth": 0.03}``
* ``energy_economics``: ``{"realized_price_per_boe": 55.0, "lifting_cost_per_boe": 18.0,
  "production_growth": 0.02, "fcf_breakeven_price": 40.0}``
* ``patents`` (list, scope key ``patents``): ``[{"drug": "...", "revenue_share": 0.15,
  "expiry_year": 2028}]``
* ``product_concentration``: ``{"top_product_share": 0.25, "top_3_share": 0.55, "product": "..."}``
* ``pipeline``: ``{"late_stage_assets": 4, "phase3_assets": 3, "pipeline_to_revenue": 0.14,
  "recent_approvals": 1}``
* ``regulatory``: ``{"open_investigations": 0, "warning_letters": 0, "clinical_holds": 0,
  "approval_delays": 1, "remediation_status": "closed"}``

``IND_SOFTWARE_SBC``, ``IND_SOFTWARE_CAPDEV``, ``IND_SEMI_INVENTORY``,
``IND_SEMI_CAPEX_DEMAND``, ``IND_LUXURY_INVENTORY`` and ``IND_ENERGY_DIVIDEND_COVERAGE``
read canonical facts (``sbc``, ``revenue``, ``capex_intangible``, ``inventory``, ``capex``,
``operating_cash_flow``, ``dividends_paid``) plus prior-period facts, matching their
``coverage.RULE_EVIDENCE`` profiles.
"""
# pylint: disable=missing-function-docstring, missing-class-docstring, import-outside-toplevel, too-many-arguments, too-few-public-methods, too-many-instance-attributes, too-many-boolean-expressions, invalid-name, redefined-outer-name, chained-comparison, unused-argument, line-too-long, too-many-lines

from __future__ import annotations

from .context import pct_change, safe_div
from .models import ClaimCategory, Confidence, Materiality, RuleDefinition, RuleResult, Severity, Status

CATEGORY = "business_and_competitive"
VERSION = "1"


# ---- shared helpers ------------------------------------------------------------------


def _ev(ctx, *names):
    ids = ctx.evidence_ids(*names)
    return [ctx.evidence[i] for i in ids if i in ctx.evidence]


def _scope_ev(ctx, scope):
    if not isinstance(scope, dict):
        return []
    return [ctx.evidence[i] for i in scope.get("evidence_ids") or [] if i in ctx.evidence]


def _scope(ctx, name) -> dict:
    return (ctx.business or {}).get(name) or {}


def _unknown(statement: str) -> RuleResult:
    return RuleResult(status=Status.UNKNOWN, statement=statement, claim_category=ClaimCategory.MISSING_EVIDENCE)


def _severity(status: Status) -> Severity:
    if status == Status.SERIOUS:
        return Severity.HIGH
    if status == Status.WARNING:
        return Severity.MEDIUM
    return Severity.NONE


def _materiality(status: Status) -> Materiality:
    if status == Status.SERIOUS:
        return Materiality.HIGH
    if status == Status.WARNING:
        return Materiality.MEDIUM
    return Materiality.IMMATERIAL


def _status(flagged: bool, serious: bool) -> Status:
    if serious:
        return Status.SERIOUS
    return Status.WARNING if flagged else Status.CLEAR


def _result(
    status: Status,
    statement: str,
    calculations: dict,
    *,
    claim: ClaimCategory = ClaimCategory.ESTIMATE,
    confidence: Confidence = Confidence.MEDIUM,
    consequences=(),
    innocent=(),
    counter=(),
    investigation=(),
    resolution=(),
    invalidation=(),
    evidence=(),
    input_facts: dict | None = None,
) -> RuleResult:
    return RuleResult(
        status=status,
        severity=_severity(status),
        confidence=confidence,
        materiality=_materiality(status),
        claim_category=claim,
        statement=statement,
        calculations=calculations,
        input_facts=input_facts or {},
        consequences=list(consequences),
        innocent_explanations=list(innocent),
        counterevidence=list(counter),
        recommended_investigation=list(investigation),
        resolution_conditions=list(resolution),
        invalidation_conditions=list(invalidation),
        evidence=list(evidence),
    )


def _year(ctx) -> int | None:
    for value in (ctx.as_of, ctx.period_end):
        digits = "".join(ch for ch in str(value or "") if ch.isdigit())[:4]
        if len(digits) == 4:
            return int(digits)
    return None


# ---- software ------------------------------------------------------------------------


def software_nrr(ctx, th):
    scope = _scope(ctx, "software")
    nrr = scope.get("nrr")
    if nrr is None:
        return _unknown("Net revenue retention (NRR) unavailable; the software scope requires 'nrr'.")
    status = _status(nrr < th["min_nrr"], nrr < th["serious_nrr"])
    gross = scope.get("gross_retention")
    recurring = scope.get("recurring_revenue_share")
    counter = [f"Gross revenue retention {gross:.1%}"] if gross is not None else []
    return _result(
        status,
        f"Net revenue retention {nrr:.1%} (min {th['min_nrr']:.0%}; serious below {th['serious_nrr']:.0%}).",
        {"nrr": nrr, "min_nrr": th["min_nrr"], "serious_nrr": th["serious_nrr"], "gap_to_min": round(nrr - th["min_nrr"], 4), "recurring_revenue_share": recurring},
        consequences=["Sub-100% NRR means the existing customer base shrinks without new sales."],
        innocent=["FX translation of multi-currency subscriptions", "Deliberate exit from low-value accounts", "Seat contraction after enterprise over-provisioning"],
        counter=counter,
        investigation=["Split NRR into expansion, contraction and churn", "Check cohort-level retention by vintage"],
        resolution=[f"NRR above {th['min_nrr']:.0%} for two consecutive periods"],
        invalidation=["Weakness explained by a disclosed divestiture or FX with gross retention stable"],
        evidence=_scope_ev(ctx, scope),
    )


def software_rpo(ctx, th):
    scope = _scope(ctx, "software")
    rpo_growth = scope.get("rpo_growth")
    if rpo_growth is None:
        return _unknown("Remaining performance obligation (RPO) growth unavailable; the software scope requires 'rpo_growth'.")
    revenue_growth = scope.get("revenue_growth")
    if revenue_growth is None:
        revenue_growth = pct_change(ctx.fact("revenue"), ctx.prior("revenue"))
    shortfall = revenue_growth is not None and rpo_growth < revenue_growth - th["max_shortfall_vs_revenue"]
    flagged = rpo_growth < th["min_rpo_growth"] or shortfall
    status = _status(flagged, rpo_growth < th["serious_rpo_growth"])
    bookings = scope.get("bookings_growth")
    counter = [f"Bookings growth {bookings:.1%}"] if bookings is not None else []
    return _result(
        status,
        f"RPO growth {rpo_growth:+.1%}" + (f" vs revenue growth {revenue_growth:+.1%}" if revenue_growth is not None else "") + f" (min {th['min_rpo_growth']:.0%}).",
        {"rpo_growth": rpo_growth, "revenue_growth": round(revenue_growth, 4) if revenue_growth is not None else None, "min_rpo_growth": th["min_rpo_growth"]},
        consequences=["A shrinking backlog points to weakening forward demand."],
        innocent=["Shorter contract terms", "FX translation of backlog", "Lumpy renewals falling just after period end"],
        counter=counter,
        investigation=["Check RPO duration and FX effects", "Compare billings growth with RPO growth"],
        resolution=["RPO growth resumes at or above revenue growth"],
        invalidation=["Decline explained by a disclosed change in contract duration"],
        evidence=_scope_ev(ctx, scope),
    )


def software_sbc(ctx, th):
    sbc, revenue = ctx.fact("sbc"), ctx.fact("revenue")
    sbc_prior, revenue_prior = ctx.prior("sbc"), ctx.prior("revenue")
    share = safe_div(sbc, revenue)
    prior_share = safe_div(sbc_prior, revenue_prior)
    if share is None or prior_share is None:
        return _unknown("SBC and revenue (current and prior) unavailable; cannot compute SBC intensity.")
    delta = share - prior_share
    flagged = share > th["max_share"] or (delta > th["max_increase"] and share > th["max_share"] / 2)
    status = _status(flagged, share > th["serious_share"])
    net_reduction = (ctx.capital or {}).get("net_share_reduction")
    counter = [f"Net share count change {net_reduction:+.1%}"] if net_reduction is not None else []
    return _result(
        status,
        f"Stock-based compensation {share:.1%} of revenue (prior {prior_share:.1%}, change {delta:+.1%}; max {th['max_share']:.0%}).",
        {
            "sbc": sbc,
            "revenue": revenue,
            "sbc_over_revenue": round(share, 4),
            "prior_sbc_over_revenue": round(prior_share, 4),
            "change": round(delta, 4),
            "sbc_growth": round(pct_change(sbc, sbc_prior), 4) if pct_change(sbc, sbc_prior) is not None else None,
        },
        consequences=["High and rising SBC transfers value to employees and dilutes per-share economics."],
        innocent=["Competitive talent market for engineers", "Cash-poor growth stage", "Broad-based equity grants replacing cash bonuses"],
        counter=counter,
        investigation=["Compare SBC to cash compensation and peer medians", "Check whether buybacks merely offset dilution"],
        resolution=[f"SBC/revenue below {th['max_share']:.0%} and stable"],
        invalidation=["SBC growth offset by revenue growth with a flat net share count"],
        evidence=_ev(ctx, "sbc", "revenue"),
        input_facts={"sbc": sbc, "revenue": revenue, "prior_sbc": sbc_prior, "prior_revenue": revenue_prior},
    )


def software_capdev(ctx, th):
    capex_intangible, revenue = ctx.fact("capex_intangible"), ctx.fact("revenue")
    share = safe_div(capex_intangible, revenue)
    if share is None:
        return _unknown("Capitalised development and revenue unavailable; cannot compute capitalised-development intensity.")
    status = _status(share > th["max_share"], share > th["serious_share"])
    return _result(
        status,
        f"Capitalised development {share:.1%} of revenue (max {th['max_share']:.0%}).",
        {"capex_intangible": capex_intangible, "revenue": revenue, "capex_intangible_over_revenue": round(share, 4)},
        consequences=["Aggressive capitalisation can defer costs and flatter near-term earnings."],
        innocent=["Major platform re-architecture with multi-year benefit", "Regulatory capitalisation of internal-use software"],
        counter=["Operating cash flow remains at or above net income"]
        if ctx.fact("operating_cash_flow") is not None and ctx.fact("net_income") is not None and ctx.fact("operating_cash_flow") >= ctx.fact("net_income")
        else [],
        investigation=["Compare capitalised development to amortisation", "Check useful lives and impairment policy"],
        resolution=[f"Capitalised development below {th['max_share']:.0%} of revenue"],
        invalidation=["Capitalised spend is amortised over conservative useful lives with no conversion drag"],
        evidence=_ev(ctx, "capex_intangible", "revenue"),
        input_facts={"capex_intangible": capex_intangible, "revenue": revenue},
    )


# ---- semiconductors ------------------------------------------------------------------


def semi_inventory(ctx, th):
    inventory, revenue = ctx.fact("inventory"), ctx.fact("revenue")
    inventory_prior, revenue_prior = ctx.prior("inventory"), ctx.prior("revenue")
    inventory_growth = pct_change(inventory, inventory_prior)
    revenue_growth = pct_change(revenue, revenue_prior)
    if inventory_growth is None or revenue_growth is None:
        return _unknown("Inventory and revenue history unavailable; cannot compare inventory build with demand.")
    gap = inventory_growth - revenue_growth
    share = safe_div(inventory, revenue)
    prior_share = safe_div(inventory_prior, revenue_prior)
    share_increase = share - prior_share if share is not None and prior_share is not None else None
    flagged = gap > th["max_growth_gap"] or (share_increase is not None and share_increase > th["max_share_increase"])
    status = _status(flagged, gap > th["serious_growth_gap"])
    return _result(
        status,
        f"Inventory grew {inventory_growth:+.1%} vs revenue {revenue_growth:+.1%} (gap {gap:+.1%}; max {th['max_growth_gap']:.0%}).",
        {
            "inventory_growth": round(inventory_growth, 4),
            "revenue_growth": round(revenue_growth, 4),
            "growth_gap": round(gap, 4),
            "inventory_over_revenue": round(share, 4) if share is not None else None,
            "prior_inventory_over_revenue": round(prior_share, 4) if prior_share is not None else None,
            "dio": ctx.metric("dio"),
        },
        claim=ClaimCategory.STATISTICAL_ANOMALY if flagged else ClaimCategory.ESTIMATE,
        consequences=["Inventory outgrowing demand can precede write-downs and pricing pressure."],
        innocent=["Proactive build ahead of a new product ramp", "Foundry lead-time buffer", "Strategic wafer prepayments"],
        counter=["Bookings and backlog are growing faster than revenue"] if flagged else [],
        investigation=["Compare inventory turns with lead times and days of supply", "Check obsolete/aged inventory reserves"],
        resolution=["Inventory growth returns in line with or below revenue growth"],
        invalidation=["Confirmed demand ramp absorbs the inventory without discounting"],
        evidence=_ev(ctx, "inventory"),
        input_facts={"inventory": inventory, "prior_inventory": inventory_prior, "revenue": revenue, "prior_revenue": revenue_prior},
    )


def semi_customer_concentration(ctx, th):
    top_share = (ctx.business or {}).get("top_customer_share")
    if top_share is None:
        return _unknown("Top-customer share unavailable; the customer_concentration scope requires 'top_customer_share'.")
    status = _status(top_share > th["max_top_share"], top_share > th["serious_top_share"])
    return _result(
        status,
        f"Top customer {top_share:.0%} of revenue (max {th['max_top_share']:.0%} for semiconductors).",
        {"top_customer_share": round(top_share, 4), "max_top_share": th["max_top_share"], "serious_top_share": th["serious_top_share"]},
        claim=ClaimCategory.CONFIRMED_FACT,
        consequences=["Semiconductor demand is lumpy and a single large customer can swing utilisation."],
        innocent=["Fabless model serving a few large chip designers", "Long-term supply agreements with lead customers"],
        counter=["Top customer contracted under a multi-year take-or-pay agreement"],
        investigation=["Check contract duration and whether the customer is an end user or a distributor"],
        resolution=["Customer base diversified below the concentration threshold"],
        invalidation=["Concentration mitigated by long-term contracted volumes"],
    )


def semi_capex_demand(ctx, th):
    capex, revenue = ctx.fact("capex"), ctx.fact("revenue")
    capex_prior, revenue_prior = ctx.prior("capex"), ctx.prior("revenue")
    capex_growth = pct_change(capex, capex_prior)
    revenue_growth = pct_change(revenue, revenue_prior)
    if capex_growth is None or revenue_growth is None:
        return _unknown("Capex and revenue history unavailable; cannot test capacity investment against demand.")
    gap = capex_growth - revenue_growth
    share = safe_div(capex, revenue)
    prior_share = safe_div(capex_prior, revenue_prior)
    share_increase = share - prior_share if share is not None and prior_share is not None else None
    flagged = gap > th["max_growth_gap"] or (share_increase is not None and share_increase > th["max_share_increase"])
    status = _status(flagged, gap > th["serious_growth_gap"])
    return _result(
        status,
        f"Capex grew {capex_growth:+.1%} vs revenue {revenue_growth:+.1%} (gap {gap:+.1%}; max {th['max_growth_gap']:.0%}).",
        {
            "capex_growth": round(capex_growth, 4),
            "revenue_growth": round(revenue_growth, 4),
            "growth_gap": round(gap, 4),
            "capex_over_revenue": round(share, 4) if share is not None else None,
            "prior_capex_over_revenue": round(prior_share, 4) if prior_share is not None else None,
        },
        claim=ClaimCategory.STATISTICAL_ANOMALY if flagged else ClaimCategory.ESTIMATE,
        consequences=["Capacity added ahead of demand can depress utilisation and pricing through the cycle."],
        innocent=["New fab construction ahead of a demand ramp", "Government incentives funding capacity", "Node transition requiring new tooling"],
        counter=["Capacity is pre-sold under long-term customer commitments"] if flagged else [],
        investigation=["Compare planned capacity with end-market demand and inventory", "Check take-or-pay support"],
        resolution=["Capex growth converges with revenue growth"],
        invalidation=["Capacity expansion is matched by contracted demand"],
        evidence=_ev(ctx, "capex"),
        input_facts={"capex": capex, "prior_capex": capex_prior, "revenue": revenue, "prior_revenue": revenue_prior},
    )


# ---- banks ---------------------------------------------------------------------------


def bank_capital(ctx, th):
    scope = _scope(ctx, "bank_capital")
    cet1, tier1, leverage = scope.get("cet1_ratio"), scope.get("tier1_ratio"), scope.get("leverage_ratio")
    if cet1 is None and tier1 is None and leverage is None:
        return _unknown("Bank capital ratios unavailable; the bank_capital scope requires cet1_ratio/tier1_ratio/leverage_ratio.")
    min_cet1 = scope.get("min_cet1")
    min_tier1 = scope.get("min_tier1")
    min_cet1 = th["min_cet1"] if min_cet1 is None else min_cet1
    min_tier1 = th["min_tier1"] if min_tier1 is None else min_tier1
    breaches, severe = [], []
    if cet1 is not None:
        if cet1 < min_cet1:
            breaches.append(f"CET1 {cet1:.1%} < {min_cet1:.1%}")
        if cet1 < th["serious_cet1"]:
            severe.append(f"CET1 {cet1:.1%} < {th['serious_cet1']:.1%}")
    if tier1 is not None and tier1 < min_tier1:
        breaches.append(f"Tier 1 {tier1:.1%} < {min_tier1:.1%}")
    if leverage is not None:
        if leverage < th["min_leverage"]:
            breaches.append(f"leverage {leverage:.1%} < {th['min_leverage']:.1%}")
        if leverage < th["serious_leverage"]:
            severe.append(f"leverage {leverage:.1%} < {th['serious_leverage']:.1%}")
    status = _status(bool(breaches), bool(severe))
    parts = []
    if cet1 is not None:
        parts.append(f"CET1 {cet1:.1%} (min {min_cet1:.1%})")
    if tier1 is not None:
        parts.append(f"Tier 1 {tier1:.1%} (min {min_tier1:.1%})")
    if leverage is not None:
        parts.append(f"leverage {leverage:.1%} (min {th['min_leverage']:.1%})")
    return _result(
        status,
        "; ".join(parts) + ".",
        {
            "cet1_ratio": cet1,
            "min_cet1": min_cet1,
            "tier1_ratio": tier1,
            "min_tier1": min_tier1,
            "leverage_ratio": leverage,
            "min_leverage": th["min_leverage"],
            "breaches": breaches,
            "severe": severe,
        },
        claim=ClaimCategory.CONFIRMED_FACT,
        confidence=Confidence.HIGH,
        consequences=["Thin capital limits loss absorption and can trigger dividend/buyback restrictions."],
        innocent=["Recent acquisition or capital return", "Transitional regulatory phase-in", "AOCI/rates impact on securities portfolios"],
        counter=["CET1 above requirement including buffers"] if not breaches else [],
        investigation=["Read the regulatory capital schedule and buffer requirements", "Check the capital plan and stress-test results"],
        resolution=["CET1 restored above the regulatory requirement plus buffers"],
        invalidation=["Breach driven by a disclosed one-off with an approved capital plan"],
        evidence=_scope_ev(ctx, scope),
    )


def bank_asset_quality(ctx, th):
    scope = _scope(ctx, "bank_asset_quality")
    npl, coverage = scope.get("npl_ratio"), scope.get("npl_coverage_ratio")
    provision, charge_off = scope.get("provision_to_loans"), scope.get("charge_off_ratio")
    if npl is None and charge_off is None:
        return _unknown("Bank asset-quality data unavailable; requires npl_ratio or charge_off_ratio in the bank_asset_quality scope.")
    breaches, severe = [], []
    if npl is not None:
        if npl > th["max_npl"]:
            breaches.append(f"NPL {npl:.1%} > {th['max_npl']:.1%}")
        if npl > th["serious_npl"]:
            severe.append(f"NPL {npl:.1%} > {th['serious_npl']:.1%}")
    if coverage is not None:
        if coverage < th["min_coverage"]:
            breaches.append(f"NPL coverage {coverage:.0%} < {th['min_coverage']:.0%}")
        if coverage < th["min_serious_coverage"]:
            severe.append(f"NPL coverage {coverage:.0%} < {th['min_serious_coverage']:.0%}")
    if provision is not None and provision > th["max_provision"]:
        breaches.append(f"provisions {provision:.2%} of loans > {th['max_provision']:.1%}")
    if charge_off is not None:
        if charge_off > th["max_charge_off"]:
            breaches.append(f"charge-offs {charge_off:.2%} > {th['max_charge_off']:.1%}")
        if charge_off > 2 * th["max_charge_off"]:
            severe.append(f"charge-offs {charge_off:.2%} > {2 * th['max_charge_off']:.1%}")
    status = _status(bool(breaches), bool(severe))
    parts = []
    if npl is not None:
        parts.append(f"NPL {npl:.1%} (max {th['max_npl']:.1%})")
    if coverage is not None:
        parts.append(f"NPL coverage {coverage:.0%} (min {th['min_coverage']:.0%})")
    if provision is not None:
        parts.append(f"provisions {provision:.2%} of loans (max {th['max_provision']:.1%})")
    if charge_off is not None:
        parts.append(f"charge-offs {charge_off:.2%} (max {th['max_charge_off']:.1%})")
    return _result(
        status,
        "; ".join(parts) + ".",
        {"npl_ratio": npl, "npl_coverage_ratio": coverage, "provision_to_loans": provision, "charge_off_ratio": charge_off, "breaches": breaches},
        claim=ClaimCategory.CONFIRMED_FACT,
        consequences=["Rising non-performing loans and thin coverage can force provisions that hit capital."],
        innocent=["Cyclical credit normalisation", "Specific commercial-real-estate exposure", "Acquired loan book with legacy NPLs"],
        counter=["NPL coverage above 100%"] if coverage is not None and coverage >= 1.0 else [],
        investigation=["Review the loan-book mix, NPL formation and coverage policy", "Check sector and geography concentration"],
        resolution=["NPL formation and charge-offs fall back within thresholds"],
        invalidation=["Deterioration explained by a disposed legacy portfolio"],
        evidence=_scope_ev(ctx, scope),
    )


def bank_funding(ctx, th):
    scope = _scope(ctx, "bank_funding")
    ldr, deposit_growth = scope.get("loan_to_deposit"), scope.get("deposit_growth")
    wholesale, uninsured = scope.get("wholesale_funding_share"), scope.get("uninsured_deposit_share")
    if ldr is None:
        return _unknown("Loan-to-deposit ratio unavailable; the bank_funding scope requires 'loan_to_deposit'.")
    breaches, severe = [], []
    if ldr > th["max_loan_to_deposit"]:
        breaches.append(f"loan/deposit {ldr:.2f} > {th['max_loan_to_deposit']:.2f}")
    if ldr > th["serious_loan_to_deposit"]:
        severe.append(f"loan/deposit {ldr:.2f} > {th['serious_loan_to_deposit']:.2f}")
    if wholesale is not None:
        if wholesale > th["max_wholesale_share"]:
            breaches.append(f"wholesale funding {wholesale:.0%} > {th['max_wholesale_share']:.0%}")
        if wholesale > th["serious_wholesale_share"]:
            severe.append(f"wholesale funding {wholesale:.0%} > {th['serious_wholesale_share']:.0%}")
    if uninsured is not None:
        if uninsured > th["max_uninsured_share"]:
            breaches.append(f"uninsured deposits {uninsured:.0%} > {th['max_uninsured_share']:.0%}")
        if uninsured > th["serious_uninsured_share"]:
            severe.append(f"uninsured deposits {uninsured:.0%} > {th['serious_uninsured_share']:.0%}")
    if deposit_growth is not None:
        if deposit_growth < th["min_deposit_growth"]:
            breaches.append(f"deposit growth {deposit_growth:+.1%} < {th['min_deposit_growth']:.1%}")
        if deposit_growth < th["serious_deposit_growth"]:
            severe.append(f"deposit growth {deposit_growth:+.1%} < {th['serious_deposit_growth']:.1%}")
    status = _status(bool(breaches), bool(severe))
    return _result(
        status,
        f"Loan/deposit {ldr:.2f}x (max {th['max_loan_to_deposit']:.2f}x)"
        + (f", wholesale funding {wholesale:.0%}" if wholesale is not None else "")
        + (f", uninsured deposits {uninsured:.0%}" if uninsured is not None else "")
        + (f", deposit growth {deposit_growth:+.1%}" if deposit_growth is not None else "")
        + ".",
        {"loan_to_deposit": ldr, "deposit_growth": deposit_growth, "wholesale_funding_share": wholesale, "uninsured_deposit_share": uninsured, "breaches": breaches},
        claim=ClaimCategory.CONFIRMED_FACT,
        consequences=["Reliance on wholesale or uninsured funding raises run risk in stress."],
        innocent=["Seasonal deposit outflows", "Deliberate shift to brokered funding during a lending push"],
        counter=["Deposit base stable and insured share high"] if not breaches else [],
        investigation=["Review deposit mix, maturity profile and unused liquidity facilities"],
        resolution=["Deposit growth recovers and wholesale reliance falls"],
        invalidation=["Funding shift is temporary and liquidity facilities cover the gap"],
        evidence=_scope_ev(ctx, scope),
    )


# ---- REITs ---------------------------------------------------------------------------


def reit_affo(ctx, th):
    scope = _scope(ctx, "reit_affo")
    affo_ps, dividend_ps = scope.get("affo_ps"), scope.get("dividend_ps")
    if affo_ps is None or dividend_ps is None:
        return _unknown("AFFO per share or dividend per share unavailable; the reit_affo scope requires both.")
    if affo_ps <= 0:
        status = Status.SERIOUS
        payout = None
        statement = f"Non-positive AFFO per share {affo_ps:.2f} (declared dividend {dividend_ps:.2f}/share)."
    else:
        payout = safe_div(abs(dividend_ps), affo_ps)
        affo_growth = scope.get("affo_growth")
        flagged = payout > th["max_payout"] or (affo_growth is not None and affo_growth < th["min_affo_growth"])
        status = _status(flagged, payout > th["serious_payout"])
        statement = f"Dividend/AFFO payout {payout:.0%} (max {th['max_payout']:.0%})" + (f"; AFFO growth {affo_growth:+.1%}" if affo_growth is not None else "") + "."
    ffo_ps = scope.get("ffo_ps")
    ffo_payout = safe_div(abs(dividend_ps), ffo_ps) if ffo_ps else None
    return _result(
        status,
        statement,
        {
            "affo_ps": affo_ps,
            "dividend_ps": dividend_ps,
            "affo_payout": round(payout, 4) if payout is not None else None,
            "ffo_ps": ffo_ps,
            "ffo_payout": round(ffo_payout, 4) if ffo_payout is not None else None,
        },
        claim=ClaimCategory.CONFIRMED_FACT,
        consequences=["A payout above AFFO consumes capital and may not be sustainable."],
        innocent=["Development pipeline temporarily diluting AFFO", "Timing of recurring capex", "Non-cash straight-line rent effects"],
        counter=[f"FFO payout {ffo_payout:.0%}"] if ffo_payout is not None else [],
        investigation=["Reconcile issuer AFFO to FFO and recurring capex", "Check the dividend policy and funding sources"],
        resolution=["Dividend covered by AFFO with a margin"],
        invalidation=["Shortfall is temporary and funded from retained cash with a credible plan"],
        evidence=_scope_ev(ctx, scope),
    )


def reit_occupancy(ctx, th):
    scope = _scope(ctx, "reit_occupancy")
    occupancy = scope.get("occupancy")
    if occupancy is None:
        return _unknown("Portfolio occupancy unavailable; the reit_occupancy scope requires 'occupancy'.")
    prior = scope.get("prior_occupancy")
    decline = prior - occupancy if prior is not None else None
    noi_growth = scope.get("same_store_noi_growth")
    flagged = occupancy < th["min_occupancy"] or (decline is not None and decline > th["max_decline"]) or (noi_growth is not None and noi_growth < th["min_noi_growth"])
    serious = occupancy < th["serious_occupancy"] or (decline is not None and decline > th["serious_decline"]) or (noi_growth is not None and noi_growth < th["serious_noi_growth"])
    status = _status(flagged, serious)
    return _result(
        status,
        f"Occupancy {occupancy:.1%}"
        + (f" (prior {prior:.1%}, change {decline:+.1%})" if decline is not None else "")
        + (f"; same-store NOI growth {noi_growth:+.1%}" if noi_growth is not None else "")
        + ".",
        {"occupancy": occupancy, "prior_occupancy": prior, "occupancy_decline": round(decline, 4) if decline is not None else None, "same_store_noi_growth": noi_growth},
        claim=ClaimCategory.CONFIRMED_FACT,
        consequences=["Falling occupancy reduces NOI and can pressure distributions."],
        innocent=["Known tenant move-outs already reflected in guidance", "Property repositioning/renovation", "Seasonal leasing patterns"],
        counter=["Leasing spreads and renewal activity are positive"] if noi_growth is not None and noi_growth >= 0 else [],
        investigation=["Check leasing pipeline, tenant bankruptcies and renewal spreads"],
        resolution=["Occupancy and same-store NOI stabilise"],
        invalidation=["Decline is confined to properties under repositioning"],
        evidence=_scope_ev(ctx, scope),
    )


def reit_leases(ctx, th):
    scope = _scope(ctx, "reit_leases")
    wale, expiry = scope.get("wale_years"), scope.get("lease_expiry_next_2y_share")
    tenant, renewal = scope.get("tenant_concentration"), scope.get("renewal_spread")
    if wale is None or expiry is None:
        return _unknown("WALE and near-term lease-expiry share unavailable; the reit_leases scope requires 'wale_years' and 'lease_expiry_next_2y_share'.")
    flagged = (
        (wale is not None and wale < th["min_wale"])
        or (expiry is not None and expiry > th["max_expiry_share_2y"])
        or (tenant is not None and tenant > th["max_tenant_concentration"])
        or (renewal is not None and renewal < th["min_renewal_spread"])
    )
    serious = (
        (wale is not None and wale < th["serious_wale"]) or (expiry is not None and expiry > th["serious_expiry_share_2y"]) or (tenant is not None and tenant > th["serious_tenant_concentration"])
    )
    status = _status(flagged, serious)
    parts = []
    if wale is not None:
        parts.append(f"WALE {wale:.1f}y (min {th['min_wale']:.1f}y)")
    if expiry is not None:
        parts.append(f"{expiry:.0%} of leases expire in 2y (max {th['max_expiry_share_2y']:.0%})")
    if tenant is not None:
        parts.append(f"top tenant {tenant:.0%} (max {th['max_tenant_concentration']:.0%})")
    if renewal is not None:
        parts.append(f"renewal spread {renewal:+.1%}")
    return _result(
        status,
        "; ".join(parts) + ".",
        {"wale_years": wale, "lease_expiry_next_2y_share": expiry, "tenant_concentration": tenant, "renewal_spread": renewal},
        claim=ClaimCategory.CONFIRMED_FACT,
        consequences=["Short lease terms and large near-term expiries create re-leasing and cash-flow risk."],
        innocent=["Short-lease net-lease portfolio by design", "Near-term expiries already renewed", "Single-tenant net lease structure"],
        counter=["Renewal spreads positive"] if renewal is not None and renewal >= 0 else [],
        investigation=["Check the lease expiry schedule and signed renewals", "Review tenant credit quality"],
        resolution=["WALE extended and near-term expiries pre-leased"],
        invalidation=["Expiring leases are already renewed or backfilled at similar rents"],
        evidence=_scope_ev(ctx, scope),
    )


def reit_refinancing(ctx, th):
    scope = _scope(ctx, "reit_debt")
    due, liquidity = scope.get("debt_due_next_2y"), scope.get("liquidity")
    wam = scope.get("weighted_avg_maturity_years")
    leverage, interest_cover = scope.get("net_debt_over_ebitda"), scope.get("interest_coverage")
    coverage = safe_div(liquidity, due) if due else None
    if coverage is None and wam is None:
        return _unknown("Debt maturity schedule/liquidity or weighted-average maturity unavailable; the reit_debt scope requires debt_due_next_2y+liquidity or weighted_avg_maturity_years.")
    flagged = (
        (coverage is not None and coverage < th["min_liquidity_coverage"])
        or (wam is not None and wam < th["min_wam"])
        or (leverage is not None and leverage > th["max_net_debt_over_ebitda"])
        or (interest_cover is not None and interest_cover < th["min_interest_coverage"])
    )
    serious = (
        (coverage is not None and coverage < th["serious_liquidity_coverage"])
        or (wam is not None and wam < th["serious_wam"])
        or (leverage is not None and leverage > th["serious_net_debt_over_ebitda"])
        or (interest_cover is not None and interest_cover < th["serious_interest_coverage"])
    )
    status = _status(flagged, serious)
    parts = []
    if coverage is not None:
        parts.append(f"liquidity covers {coverage:.2f}x of 2-year maturities (min {th['min_liquidity_coverage']:.1f}x)")
    if wam is not None:
        parts.append(f"weighted-average maturity {wam:.1f}y (min {th['min_wam']:.1f}y)")
    if leverage is not None:
        parts.append(f"net debt/EBITDA {leverage:.1f}x (max {th['max_net_debt_over_ebitda']:.1f}x)")
    if interest_cover is not None:
        parts.append(f"interest cover {interest_cover:.1f}x (min {th['min_interest_coverage']:.1f}x)")
    return _result(
        status,
        "; ".join(parts) + ".",
        {
            "debt_due_next_2y": due,
            "liquidity": liquidity,
            "liquidity_coverage": round(coverage, 4) if coverage is not None else None,
            "weighted_avg_maturity_years": wam,
            "net_debt_over_ebitda": leverage,
            "interest_coverage": interest_cover,
        },
        claim=ClaimCategory.CONFIRMED_FACT,
        consequences=["Refinancing a large maturity wall in a weak market can force asset sales or dilutive equity."],
        innocent=["Debt maturities already refinanced post-period", "Committed credit facilities cover the gap", "Low leverage offsets a short maturity wall"],
        counter=["Interest coverage comfortable and leverage low"] if interest_cover is not None and interest_cover >= 3.0 else [],
        investigation=["Check the debt maturity ladder, covenants and committed facilities"],
        resolution=["Maturity wall reduced or refinanced"],
        invalidation=["Liquidity and committed facilities demonstrably cover near-term maturities"],
        evidence=_scope_ev(ctx, scope),
    )


# ---- luxury --------------------------------------------------------------------------


def luxury_pricing(ctx, th):
    scope = _scope(ctx, "luxury")
    price_increase, volume_growth = scope.get("price_increase"), scope.get("volume_growth")
    if price_increase is None or volume_growth is None:
        return _unknown("Pricing and volume data unavailable; the luxury scope requires 'price_increase' and 'volume_growth'.")
    gross_margin = scope.get("gross_margin", ctx.metric("gross_margin"))
    prior_gross_margin = scope.get("prior_gross_margin", ctx.metric("prior_gross_margin"))
    margin_delta = gross_margin - prior_gross_margin if gross_margin is not None and prior_gross_margin is not None else None
    overpricing = price_increase > th["max_price_increase"] and volume_growth < th["min_volume_growth"]
    discounting = price_increase < th["min_price_change"]
    flagged = overpricing or discounting
    serious = (price_increase > th["serious_price_increase"] and volume_growth < th["serious_volume_growth"]) or (discounting and margin_delta is not None and margin_delta < -0.03)
    status = _status(flagged, serious)
    return _result(
        status,
        f"Price change {price_increase:+.1%} with volume {volume_growth:+.1%}"
        + (f" (gross margin {margin_delta:+.1%})" if margin_delta is not None else "")
        + f"; max price increase {th['max_price_increase']:.0%}.",
        {
            "price_increase": price_increase,
            "volume_growth": volume_growth,
            "gross_margin_delta": round(margin_delta, 4) if margin_delta is not None else None,
            "asp_growth": scope.get("asp_growth"),
            "overpricing": overpricing,
            "discounting": discounting,
        },
        consequences=["Pricing beyond demand tolerance or discounting can both erode a luxury brand's pricing power."],
        innocent=["Price increases lapping a prior-year hike", "FX-driven list-price changes", "Mix shift toward entry-price lines", "Deliberate promotional clearance"],
        counter=["Full-price sell-through stable"] if scope.get("full_price_sell_through") else [],
        investigation=["Split revenue into price, volume and mix", "Check full-price sell-through and promotional intensity"],
        resolution=["Price and volume grow together with stable gross margin"],
        invalidation=["Volume effect attributable to brand investment or launch timing rather than price resistance"],
        evidence=_scope_ev(ctx, scope),
    )


def luxury_inventory(ctx, th):
    inventory, revenue = ctx.fact("inventory"), ctx.fact("revenue")
    inventory_prior, revenue_prior = ctx.prior("inventory"), ctx.prior("revenue")
    inventory_growth = pct_change(inventory, inventory_prior)
    revenue_growth = pct_change(revenue, revenue_prior)
    if inventory_growth is None or revenue_growth is None:
        return _unknown("Inventory and revenue history unavailable; cannot compare inventory build with sales.")
    gap = inventory_growth - revenue_growth
    share = safe_div(inventory, revenue)
    prior_share = safe_div(inventory_prior, revenue_prior)
    share_increase = share - prior_share if share is not None and prior_share is not None else None
    flagged = gap > th["max_growth_gap"] or (share_increase is not None and share_increase > th["max_share_increase"])
    status = _status(flagged, gap > th["serious_growth_gap"])
    return _result(
        status,
        f"Inventory grew {inventory_growth:+.1%} vs revenue {revenue_growth:+.1%} (gap {gap:+.1%}; max {th['max_growth_gap']:.0%}).",
        {
            "inventory_growth": round(inventory_growth, 4),
            "revenue_growth": round(revenue_growth, 4),
            "growth_gap": round(gap, 4),
            "inventory_over_revenue": round(share, 4) if share is not None else None,
        },
        claim=ClaimCategory.STATISTICAL_ANOMALY if flagged else ClaimCategory.ESTIMATE,
        consequences=["Inventory outgrowing sales can signal weakening demand and future markdowns."],
        innocent=["Boutique openings require display stock", "Hand-crafted production lead times", "Launch pipeline build"],
        counter=["Sell-through and aged-inventory levels stable"] if flagged else [],
        investigation=["Check sell-through, markdown and aged inventory", "Compare production plans with demand"],
        resolution=["Inventory growth returns in line with revenue growth"],
        invalidation=["Inventory build is matched by confirmed demand or new-store openings"],
        evidence=_ev(ctx, "inventory", "revenue"),
        input_facts={"inventory": inventory, "prior_inventory": inventory_prior, "revenue": revenue, "prior_revenue": revenue_prior},
    )


# ---- energy --------------------------------------------------------------------------


def energy_reserves(ctx, th):
    scope = _scope(ctx, "energy_reserves")
    life, replacement = scope.get("reserve_life_years"), scope.get("replacement_ratio")
    if life is None and replacement is None:
        return _unknown("Reserve life and replacement ratio unavailable; the energy_reserves scope requires at least one of them.")
    flagged = (life is not None and life < th["min_reserve_life"]) or (replacement is not None and replacement < th["min_replacement_ratio"])
    serious = (life is not None and life < th["serious_reserve_life"]) or (replacement is not None and replacement < th["serious_replacement_ratio"])
    status = _status(flagged, serious)
    parts = []
    if life is not None:
        parts.append(f"reserve life {life:.1f}y (min {th['min_reserve_life']:.1f}y)")
    if replacement is not None:
        parts.append(f"replacement ratio {replacement:.0%} (min {th['min_replacement_ratio']:.0%})")
    proved_share = scope.get("proved_share")
    if proved_share is not None:
        parts.append(f"proved share {proved_share:.0%}")
    return _result(
        status,
        "; ".join(parts) + ".",
        {"reserve_life_years": life, "replacement_ratio": replacement, "proved_share": proved_share, "reserve_growth": scope.get("reserve_growth")},
        consequences=["Depleting reserves without replacement erodes future production and cash flow."],
        innocent=["Lumpy acquisition-driven replacement", "Price-driven reserve revisions", "Divestitures shrinking the reserve base"],
        counter=["Proved developed share high"] if proved_share is not None and proved_share >= 0.7 else [],
        investigation=["Check reserve reports, finding costs and acquisition activity"],
        resolution=["Reserve life and replacement recover above thresholds"],
        invalidation=["Replacement restored by a disclosed acquisition or extension"],
        evidence=_scope_ev(ctx, scope),
    )


def energy_production_economics(ctx, th):
    scope = _scope(ctx, "energy_economics")
    realized, lifting = scope.get("realized_price_per_boe"), scope.get("lifting_cost_per_boe")
    if realized is None or lifting is None or realized == 0:
        return _unknown("Realized price and lifting cost per boe unavailable; the energy_economics scope requires both.")
    margin = (realized - lifting) / realized
    breakeven = scope.get("fcf_breakeven_price")
    production_growth = scope.get("production_growth")
    flagged = margin < th["min_margin"] or (breakeven is not None and realized < breakeven) or (production_growth is not None and production_growth < th["min_production_growth"])
    serious = margin < th["serious_margin"] or (breakeven is not None and realized < breakeven * 0.9) or (production_growth is not None and production_growth < th["serious_production_growth"])
    status = _status(flagged, serious)
    return _result(
        status,
        f"Realized {realized:.2f}/boe vs lifting cost {lifting:.2f}/boe (margin {margin:.1%}; min {th['min_margin']:.0%})"
        + (f"; FCF breakeven {breakeven:.2f}/boe" if breakeven is not None else "")
        + (f"; production growth {production_growth:+.1%}" if production_growth is not None else "")
        + ".",
        {"realized_price_per_boe": realized, "lifting_cost_per_boe": lifting, "margin": round(margin, 4), "fcf_breakeven_price": breakeven, "production_growth": production_growth},
        consequences=["Thin production margins leave little room for price declines or cost inflation."],
        innocent=["Commodity price trough", "Cost inflation in labour and services", "High-cost mature fields"],
        counter=["Hedged realisations above current spot"] if scope.get("hedged") else [],
        investigation=["Check the cost structure, hedges and breakeven sensitivity"],
        resolution=["Margin recovers above threshold"],
        invalidation=["Low margin driven by a temporary price trough with hedges in place"],
        evidence=_scope_ev(ctx, scope),
    )


def energy_dividend_coverage(ctx, th):
    ocf, capex, dividends = ctx.fact("operating_cash_flow"), ctx.fact("capex"), ctx.fact("dividends_paid")
    if ocf is None or capex is None or dividends is None:
        return _unknown("Operating cash flow, capex or dividends unavailable; cannot compute dividend coverage.")
    fcf = ocf - capex
    paid = abs(dividends)
    if paid == 0:
        return _result(
            Status.CLEAR,
            f"No dividend paid; free cash flow {fcf:,.0f}.",
            {"fcf": fcf, "dividends_paid": dividends, "coverage": None},
            claim=ClaimCategory.CONFIRMED_FACT,
            consequences=[],
            innocent=["No dividend policy / full retention"],
            investigation=["Confirm the capital-return policy"],
            resolution=["Not applicable while no dividend is paid"],
            invalidation=["Dividend initiated without FCF coverage"],
            evidence=_ev(ctx, "operating_cash_flow", "capex", "dividends_paid"),
            input_facts={"operating_cash_flow": ocf, "capex": capex, "dividends_paid": dividends},
        )
    coverage = safe_div(fcf, paid)
    status = _status(coverage < th["min_coverage"], coverage < th["serious_coverage"] or fcf < 0)
    return _result(
        status,
        f"Free cash flow {fcf:,.0f} covers dividends {paid:,.0f} at {coverage:.2f}x (min {th['min_coverage']:.2f}x).",
        {"fcf": fcf, "dividends_paid": paid, "coverage": round(coverage, 4), "capex": capex, "operating_cash_flow": ocf},
        claim=ClaimCategory.CONFIRMED_FACT,
        consequences=["A dividend above free cash flow is funded by debt, asset sales or cash reserves."],
        innocent=["Cyclical price trough", "Growth capex spike", "One-off working-capital outflow"],
        counter=["Dividend covered on a through-cycle basis and cash reserves ample"] if fcf < paid else [],
        investigation=["Compare coverage through the cycle and check the funding plan"],
        resolution=["Free cash flow fully covers the dividend"],
        invalidation=["Shortfall is temporary and funded from cash with a stated plan"],
        evidence=_ev(ctx, "operating_cash_flow", "capex", "dividends_paid"),
        input_facts={"operating_cash_flow": ocf, "capex": capex, "dividends_paid": paid},
    )


# ---- pharmaceuticals -----------------------------------------------------------------


def pharma_patent_cliff(ctx, th):
    patents = (ctx.business or {}).get("patents")
    if not patents:
        return _unknown("Patent portfolio unavailable; the patents scope requires a list of {drug, revenue_share, expiry_year}.")
    horizon_year = _year(ctx)
    if horizon_year is None:
        return _unknown("As-of/period date unavailable; cannot determine the patent-cliff horizon.")
    incomplete = [p.get("drug") or "unnamed" for p in patents if p.get("revenue_share") is None or p.get("expiry_year") is None]
    if incomplete:
        return _unknown(f"Patent entries missing revenue_share/expiry_year: {', '.join(incomplete)}.")
    cutoff = horizon_year + th["cliff_horizon_years"]
    at_risk = [p for p in patents if int(p["expiry_year"]) <= cutoff]
    at_risk_share = sum(p["revenue_share"] for p in at_risk)
    status = _status(at_risk_share > th["max_at_risk_share"], at_risk_share > th["serious_at_risk_share"])
    pipeline = _scope(ctx, "pipeline")
    counter = [f"{pipeline['late_stage_assets']} late-stage pipeline asset(s)"] if pipeline.get("late_stage_assets") else []
    return _result(
        status,
        f"{at_risk_share:.1%} of revenue faces patent expiry by {cutoff} (max {th['max_at_risk_share']:.0%}; {len(at_risk)} of {len(patents)} products).",
        {"as_of_year": horizon_year, "cutoff_year": cutoff, "at_risk_share": round(at_risk_share, 4), "at_risk_drugs": [p.get("drug") for p in at_risk], "max_at_risk_share": th["max_at_risk_share"]},
        consequences=["Patent expiry typically brings generic/biosimilar competition and steep revenue erosion."],
        innocent=["Patent settlement or licensing extends exclusivity", "Pipeline launches offset erosion", "Revenue shares are management estimates"],
        counter=counter,
        investigation=["Check patent expiry dates, settlements and launch timing of replacements"],
        resolution=["At-risk revenue share falls below the threshold as replacements launch"],
        invalidation=["Settlement or licensing extends exclusivity beyond the horizon"],
        evidence=[ctx.evidence[i] for patent in patents for i in patent.get("evidence_ids") or [] if i in ctx.evidence],
    )


def pharma_concentration(ctx, th):
    scope = _scope(ctx, "product_concentration")
    top_share = scope.get("top_product_share")
    if top_share is None:
        return _unknown("Top-product share unavailable; the product_concentration scope requires 'top_product_share'.")
    status = _status(top_share > th["max_top_product_share"], top_share > th["serious_top_product_share"])
    product = scope.get("product")
    top_3 = scope.get("top_3_share")
    return _result(
        status,
        (f"{product}: " if product else "") + f"{top_share:.1%} of revenue from the top product (max {th['max_top_product_share']:.0%})" + (f"; top 3 {top_3:.0%}" if top_3 is not None else "") + ".",
        {"product": product, "top_product_share": top_share, "top_3_share": top_3, "max_top_product_share": th["max_top_product_share"]},
        claim=ClaimCategory.CONFIRMED_FACT,
        consequences=["Revenue concentrated in one product is exposed to patent expiry, competition or safety events."],
        innocent=["Single-blockbuster model normal in biopharma", "Recent launch still ramping"],
        counter=["Diversified late-stage pipeline"] if _scope(ctx, "pipeline").get("late_stage_assets") else [],
        investigation=["Check product lifecycle, patent protection and pipeline diversification"],
        resolution=["Revenue diversification improves below the threshold"],
        invalidation=["Concentration mitigated by long exclusivity and a broad pipeline"],
        evidence=_scope_ev(ctx, scope),
    )


def pharma_pipeline(ctx, th):
    scope = _scope(ctx, "pipeline")
    late_stage = scope.get("late_stage_assets")
    if late_stage is None:
        late_stage = scope.get("phase3_assets")
    if late_stage is None:
        return _unknown("Late-stage pipeline size unavailable; the pipeline scope requires 'late_stage_assets' (or 'phase3_assets').")
    pipeline_to_revenue = scope.get("pipeline_to_revenue")
    flagged = late_stage < th["min_late_stage_assets"] or (pipeline_to_revenue is not None and pipeline_to_revenue < th["min_pipeline_to_revenue"])
    status = _status(flagged, late_stage == 0)
    return _result(
        status,
        f"{int(late_stage)} late-stage asset(s) (min {th['min_late_stage_assets']})"
        + (f"; pipeline/revenue {pipeline_to_revenue:.0%} (min {th['min_pipeline_to_revenue']:.0%})" if pipeline_to_revenue is not None else "")
        + ".",
        {"late_stage_assets": late_stage, "pipeline_to_revenue": pipeline_to_revenue, "recent_approvals": scope.get("recent_approvals")},
        consequences=["A thin late-stage pipeline leaves future revenue dependent on early-stage bets or acquisitions."],
        innocent=["Company relies on external licensing/BD for replenishment", "Recent approvals reset the late-stage count", "Early-stage platform with option value"],
        counter=[f"{scope['recent_approvals']} recent approval(s)"] if scope.get("recent_approvals") else [],
        investigation=["Review trial phases, expected readouts and licensing activity"],
        resolution=["Late-stage pipeline replenished"],
        invalidation=["Pipeline replenished via licensing or recent approvals"],
        evidence=_scope_ev(ctx, scope),
    )


def pharma_regulatory(ctx, th):
    scope = _scope(ctx, "regulatory")
    count_keys = ("open_investigations", "warning_letters", "clinical_holds", "approval_delays")
    if not any(scope.get(key) is not None for key in count_keys):
        return _unknown("Regulatory event counts unavailable; the regulatory scope requires at least one of open_investigations/warning_letters/clinical_holds/approval_delays.")
    counts = {
        "open_investigations": _count(scope.get("open_investigations")),
        "warning_letters": _count(scope.get("warning_letters")),
        "clinical_holds": _count(scope.get("clinical_holds")),
        "approval_delays": _count(scope.get("approval_delays")),
    }
    remediation = scope.get("remediation_status")
    flagged = counts["warning_letters"] > th["max_warning_letters"] or counts["open_investigations"] > th["max_open_investigations"] or counts["clinical_holds"] > 0 or counts["approval_delays"] > 0
    serious = counts["clinical_holds"] > 0 or counts["warning_letters"] >= th["serious_warning_letters"] or counts["approval_delays"] >= th["serious_approval_delays"]
    status = _status(flagged, serious)
    summary = ", ".join(f"{name.replace('_', ' ')} {value}" for name, value in counts.items() if value)
    return _result(
        status,
        (f"Regulatory events: {summary}" if summary else "No open regulatory events recorded") + (f"; remediation {remediation}" if remediation else "") + ".",
        {**counts, "remediation_status": remediation},
        claim=ClaimCategory.CONFIRMED_FACT,
        consequences=["Regulatory action can delay approvals, restrict marketing and add remediation cost."],
        innocent=["Routine inspection observations", "Administrative/format deficiencies", "Remediation already verified closed"],
        counter=[f"Remediation status: {remediation}"] if remediation else [],
        investigation=["Read warning letters, Form 483s and clinical-hold notices", "Check remediation milestones"],
        resolution=["All warning letters/holds closed and no new events"],
        invalidation=["Events relate to a divested product or facility"],
        evidence=_scope_ev(ctx, scope),
    )


def _count(value) -> int:
    if value is None:
        return 0
    if isinstance(value, (list, tuple, set)):
        return len(value)
    return int(value)


# ---- pack registration ---------------------------------------------------------------


def register_industry_rules(registry) -> None:
    rules = [
        RuleDefinition(
            "IND_SOFTWARE_NRR",
            VERSION,
            CATEGORY,
            "software_metrics",
            "Software net revenue retention",
            (),
            {"min_nrr": 1.00, "serious_nrr": 0.90},
            software_nrr,
            applicable_industries=frozenset({"software"}),
        ),
        RuleDefinition(
            "IND_SOFTWARE_RPO",
            VERSION,
            CATEGORY,
            "software_metrics",
            "Software RPO growth vs revenue",
            (),
            {"min_rpo_growth": 0.00, "serious_rpo_growth": -0.10, "max_shortfall_vs_revenue": 0.05},
            software_rpo,
            applicable_industries=frozenset({"software"}),
        ),
        RuleDefinition(
            "IND_SOFTWARE_SBC",
            VERSION,
            CATEGORY,
            "software_metrics",
            "Software stock-based-compensation intensity",
            ("sbc", "revenue"),
            {"max_share": 0.10, "serious_share": 0.20, "max_increase": 0.02},
            software_sbc,
            applicable_industries=frozenset({"software"}),
        ),
        RuleDefinition(
            "IND_SOFTWARE_CAPDEV",
            VERSION,
            CATEGORY,
            "software_metrics",
            "Capitalised software development",
            ("capex_intangible", "revenue"),
            {"max_share": 0.15, "serious_share": 0.25},
            software_capdev,
            applicable_industries=frozenset({"software"}),
        ),
        RuleDefinition(
            "IND_SEMI_INVENTORY",
            VERSION,
            CATEGORY,
            "semiconductor_cycle",
            "Semiconductor inventory vs demand",
            ("inventory", "revenue"),
            {"max_growth_gap": 0.25, "serious_growth_gap": 0.50, "max_share_increase": 0.10},
            semi_inventory,
            applicable_industries=frozenset({"semiconductors"}),
        ),
        RuleDefinition(
            "IND_SEMI_CUSTOMER_CONCENTRATION",
            VERSION,
            CATEGORY,
            "semiconductor_cycle",
            "Semiconductor customer concentration",
            (),
            {"max_top_share": 0.20, "serious_top_share": 0.35},
            semi_customer_concentration,
            applicable_industries=frozenset({"semiconductors"}),
        ),
        RuleDefinition(
            "IND_SEMI_CAPEX_DEMAND",
            VERSION,
            CATEGORY,
            "semiconductor_cycle",
            "Semiconductor capex vs demand",
            ("capex", "revenue"),
            {"max_growth_gap": 0.20, "serious_growth_gap": 0.50, "max_share_increase": 0.10},
            semi_capex_demand,
            applicable_industries=frozenset({"semiconductors"}),
        ),
        RuleDefinition(
            "IND_BANK_CAPITAL",
            VERSION,
            CATEGORY,
            "bank_capital",
            "Bank capital adequacy",
            (),
            {"min_cet1": 0.07, "serious_cet1": 0.045, "min_tier1": 0.085, "min_leverage": 0.03, "serious_leverage": 0.02},
            bank_capital,
            applicable_industries=frozenset({"bank"}),
        ),
        RuleDefinition(
            "IND_BANK_ASSET_QUALITY",
            VERSION,
            CATEGORY,
            "bank_asset_quality",
            "Bank asset quality",
            (),
            {"max_npl": 0.03, "serious_npl": 0.06, "min_coverage": 0.80, "min_serious_coverage": 0.50, "max_provision": 0.02, "max_charge_off": 0.015},
            bank_asset_quality,
            applicable_industries=frozenset({"bank"}),
        ),
        RuleDefinition(
            "IND_BANK_FUNDING",
            VERSION,
            CATEGORY,
            "bank_funding",
            "Bank funding structure",
            (),
            {
                "max_loan_to_deposit": 1.10,
                "serious_loan_to_deposit": 1.30,
                "max_wholesale_share": 0.40,
                "serious_wholesale_share": 0.60,
                "max_uninsured_share": 0.40,
                "serious_uninsured_share": 0.60,
                "min_deposit_growth": -0.05,
                "serious_deposit_growth": -0.15,
            },
            bank_funding,
            applicable_industries=frozenset({"bank"}),
        ),
        RuleDefinition(
            "IND_REIT_AFFO",
            VERSION,
            CATEGORY,
            "reit_cashflow",
            "REIT dividend/AFFO coverage",
            (),
            {"max_payout": 0.90, "serious_payout": 1.00, "min_affo_growth": -0.10},
            reit_affo,
            applicable_industries=frozenset({"reit"}),
        ),
        RuleDefinition(
            "IND_REIT_OCCUPANCY",
            VERSION,
            CATEGORY,
            "reit_operations",
            "REIT occupancy and same-store NOI",
            (),
            {"min_occupancy": 0.90, "serious_occupancy": 0.80, "max_decline": 0.02, "serious_decline": 0.05, "min_noi_growth": -0.02, "serious_noi_growth": -0.05},
            reit_occupancy,
            applicable_industries=frozenset({"reit"}),
        ),
        RuleDefinition(
            "IND_REIT_LEASES",
            VERSION,
            CATEGORY,
            "reit_leases",
            "REIT lease profile",
            (),
            {
                "min_wale": 5.0,
                "serious_wale": 3.0,
                "max_expiry_share_2y": 0.25,
                "serious_expiry_share_2y": 0.40,
                "max_tenant_concentration": 0.20,
                "serious_tenant_concentration": 0.35,
                "min_renewal_spread": -0.05,
            },
            reit_leases,
            applicable_industries=frozenset({"reit"}),
        ),
        RuleDefinition(
            "IND_REIT_REFINANCING",
            VERSION,
            CATEGORY,
            "reit_financing",
            "REIT refinancing risk",
            (),
            {
                "max_net_debt_over_ebitda": 6.0,
                "serious_net_debt_over_ebitda": 8.0,
                "min_liquidity_coverage": 1.0,
                "serious_liquidity_coverage": 0.50,
                "min_interest_coverage": 2.0,
                "serious_interest_coverage": 1.5,
                "min_wam": 2.5,
                "serious_wam": 1.5,
            },
            reit_refinancing,
            applicable_industries=frozenset({"reit"}),
        ),
        RuleDefinition(
            "IND_LUXURY_PRICING",
            VERSION,
            CATEGORY,
            "luxury_brand",
            "Luxury pricing vs demand",
            (),
            {"max_price_increase": 0.10, "serious_price_increase": 0.20, "min_volume_growth": 0.0, "serious_volume_growth": -0.05, "min_price_change": -0.02},
            luxury_pricing,
            applicable_industries=frozenset({"luxury"}),
        ),
        RuleDefinition(
            "IND_LUXURY_INVENTORY",
            VERSION,
            CATEGORY,
            "luxury_brand",
            "Luxury inventory vs sales",
            ("inventory", "revenue"),
            {"max_growth_gap": 0.15, "serious_growth_gap": 0.30, "max_share_increase": 0.05},
            luxury_inventory,
            applicable_industries=frozenset({"luxury"}),
        ),
        RuleDefinition(
            "IND_ENERGY_RESERVES",
            VERSION,
            CATEGORY,
            "energy_reserves",
            "Energy reserve life and replacement",
            (),
            {"min_reserve_life": 8.0, "serious_reserve_life": 5.0, "min_replacement_ratio": 0.80, "serious_replacement_ratio": 0.50},
            energy_reserves,
            applicable_industries=frozenset({"energy"}),
        ),
        RuleDefinition(
            "IND_ENERGY_PRODUCTION_ECONOMICS",
            VERSION,
            CATEGORY,
            "energy_economics",
            "Energy production economics",
            (),
            {"min_margin": 0.25, "serious_margin": 0.00, "min_production_growth": -0.10, "serious_production_growth": -0.20},
            energy_production_economics,
            applicable_industries=frozenset({"energy"}),
        ),
        RuleDefinition(
            "IND_ENERGY_DIVIDEND_COVERAGE",
            VERSION,
            CATEGORY,
            "energy_dividend",
            "Energy dividend coverage from FCF",
            ("operating_cash_flow", "capex", "dividends_paid"),
            {"min_coverage": 1.00, "serious_coverage": 0.75},
            energy_dividend_coverage,
            applicable_industries=frozenset({"energy"}),
        ),
        RuleDefinition(
            "IND_PHARMA_PATENT_CLIFF",
            VERSION,
            CATEGORY,
            "pharma_patents",
            "Pharma patent cliff",
            (),
            {"cliff_horizon_years": 3, "max_at_risk_share": 0.20, "serious_at_risk_share": 0.35},
            pharma_patent_cliff,
            applicable_industries=frozenset({"pharma"}),
        ),
        RuleDefinition(
            "IND_PHARMA_CONCENTRATION",
            VERSION,
            CATEGORY,
            "pharma_concentration",
            "Pharma product concentration",
            (),
            {"max_top_product_share": 0.30, "serious_top_product_share": 0.50},
            pharma_concentration,
            applicable_industries=frozenset({"pharma"}),
        ),
        RuleDefinition(
            "IND_PHARMA_PIPELINE",
            VERSION,
            CATEGORY,
            "pharma_pipeline",
            "Pharma late-stage pipeline",
            (),
            {"min_late_stage_assets": 3, "min_pipeline_to_revenue": 0.10},
            pharma_pipeline,
            applicable_industries=frozenset({"pharma"}),
        ),
        RuleDefinition(
            "IND_PHARMA_REGULATORY",
            VERSION,
            CATEGORY,
            "pharma_regulatory",
            "Pharma regulatory actions",
            (),
            {"max_warning_letters": 0, "max_open_investigations": 0, "serious_warning_letters": 2, "serious_approval_delays": 2},
            pharma_regulatory,
            applicable_industries=frozenset({"pharma"}),
        ),
    ]
    for rule in rules:
        registry.register(rule)


__all__ = ["register_industry_rules"]
