"""Milestone 7.2E-L — evidence-based research-coverage assessment.

Coverage answers one question per diagnostic category and per applicable rule: *how much
evidence actually backs the determination?* It is deliberately separate from the finding
status. A nonempty list of ``unknown`` findings is **not** coverage: it records that evidence
was needed and missing. The five coverage states are:

* ``fully_assessed``      — every evidence component needed was available and assessed.
* ``partially_assessed``  — some components were available and assessed; others are missing.
* ``insufficient_evidence`` — evidence was retrieved but is too thin/incompatible to conclude.
* ``unassessed``          — no usable evidence was retrieved at all.
* ``not_applicable``      — the diagnostic does not apply to the issuer (e.g. a model refused
  because the issuer is a bank).

Each rule declares an *evidence requirement profile* (which record families it needs:
statements, comparatives, working capital, market value, governance filings, insider
filings, internal-control filings, guidance disclosures, industry data). The profile is
evaluated against the context, so "no CEO/CFO turnover" only counts as a fully assessed
``clear`` when the governance records it depends on were actually retrieved.

Purchase eligibility is derived from coverage, in addition to the consequence model:

* no coverage at all                          -> ``unassessed``
* only insufficient/unassessed evidence       -> ``insufficient_evidence``
* some, but not most, of the required evidence -> ``partial_coverage``
* usable coverage, no concerns                 -> ``allowed``
* coverage-dependent restrictions               -> ``manual_review`` / ``blocked``

Category-filtered views never change the issuer-wide eligibility: the caller always receives
an ``issuer_wide`` block computed over all findings, plus a ``view`` block that only explains
how the filtered subset maps to it.
"""
# pylint: disable=missing-function-docstring, missing-class-docstring, import-outside-toplevel, too-many-arguments, too-few-public-methods, too-many-instance-attributes, too-many-boolean-expressions, invalid-name, redefined-outer-name, chained-comparison, unused-argument, line-too-long

from __future__ import annotations

from dataclasses import dataclass

from .models import ACTIONABLE_STATUSES, Status

FULLY_ASSESSED = "fully_assessed"
PARTIALLY_ASSESSED = "partially_assessed"
INSUFFICIENT_EVIDENCE = "insufficient_evidence"
UNASSESSED = "unassessed"
NOT_APPLICABLE = "not_applicable"

COVERAGE_STATES = (FULLY_ASSESSED, PARTIALLY_ASSESSED, INSUFFICIENT_EVIDENCE, UNASSESSED, NOT_APPLICABLE)

# Fraction of required components that must be present for "fully" vs "partially".
FULL_THRESHOLD = 1.0
UNASSESSED_THRESHOLD = 0.0  # zero components => unassessed

CATEGORY_LABELS = {
    "accounting_and_financial_quality": "Financial statement diagnostics",
    "management_and_governance": "Governance & management",
    "capital_allocation": "Capital allocation",
    "guidance_and_promises": "Guidance credibility",
    "business_and_competitive": "Business & industry risks",
    "investment_thesis": "Thesis monitoring",
}


@dataclass
class EvidenceProfile:
    """Which record families a rule needs to reach a defensible conclusion.

    Every key is optional; an empty profile means "always assessable". The special
    ``series:<metric>[=<min_points>]`` form requires an ordered history of a metric.
    """

    facts: tuple[str, ...] = ()
    prior_facts: tuple[str, ...] = ()
    metrics: tuple[str, ...] = ()
    series: tuple[str, ...] = ()
    scopes: tuple[str, ...] = ()  # context sub-dicts that must carry evidence, e.g. "governance"
    notes: str = ""

    def components(self) -> int:
        return len(self.facts) + len(self.prior_facts) + len(self.metrics) + len(self.series) + len(self.scopes)


# Evidence profiles keyed by rule id. Rules absent here fall back to a conservative profile
# derived from their ``required_inputs`` (facts) only.
RULE_EVIDENCE: dict[str, EvidenceProfile] = {
    # --- accounting / financial quality -------------------------------------------------
    "ACC_CASH_CONVERSION": EvidenceProfile(facts=("operating_cash_flow", "net_income")),
    "ACC_FCF_CONVERSION": EvidenceProfile(facts=("net_income", "operating_cash_flow", "capex")),
    "ACC_ACCRUALS": EvidenceProfile(facts=("net_income", "operating_cash_flow", "total_assets")),
    "ACC_RECEIVABLES": EvidenceProfile(facts=("receivables", "revenue"), prior_facts=("receivables", "revenue")),
    "ACC_CASH_CYCLE": EvidenceProfile(metrics=("dso", "dio", "dpo")),
    "ACC_LEVERAGE": EvidenceProfile(metrics=("net_debt", "ebitda")),
    "ACC_INTEREST_COVERAGE": EvidenceProfile(facts=("ebit", "interest_expense")),
    "ACC_GOODWILL": EvidenceProfile(facts=("goodwill_and_intangibles", "total_assets")),
    "ACC_ROIC_WACC": EvidenceProfile(metrics=("roic", "wacc")),
    "ACC_MARGINS": EvidenceProfile(metrics=("gross_margin", "prior_gross_margin", "operating_margin", "prior_operating_margin")),
    "ACC_RESTATEMENT": EvidenceProfile(scopes=("accounting_integrity",)),
    "ACC_AUDITOR_CHANGE": EvidenceProfile(scopes=("auditor",), metrics=("auditor_changed_recently",)),
    "ACC_MATERIAL_WEAKNESS": EvidenceProfile(scopes=("internal_control",)),
    "MODEL_BENEISH_M": EvidenceProfile(facts=("revenue",), prior_facts=("revenue",)),
    "MODEL_ALTMAN_Z": EvidenceProfile(facts=("total_assets", "working_capital", "retained_earnings", "ebit", "total_liabilities")),
    "MODEL_PIOTROSKI_F": EvidenceProfile(facts=("net_income", "total_assets", "operating_cash_flow", "total_liabilities"), prior_facts=("net_income", "total_assets")),
    # --- governance ---------------------------------------------------------------------
    "GOV_EXEC_TURNOVER": EvidenceProfile(scopes=("executive_changes",)),
    "GOV_BOARD_INDEPENDENCE": EvidenceProfile(scopes=("independent_director_pct",)),
    "GOV_VOTING_STRUCTURE": EvidenceProfile(scopes=("voting_structure",)),
    "GOV_COMPENSATION": EvidenceProfile(scopes=("compensation",)),
    "GOV_INSIDER_TXN": EvidenceProfile(scopes=("insider_transactions",)),
    "GOV_PLEDGING": EvidenceProfile(scopes=("insider_pledged_pct",)),
    "GOV_RELATED_PARTY": EvidenceProfile(scopes=("related_party",)),
    "GOV_LITIGATION": EvidenceProfile(scopes=("litigation",)),
    # --- capital allocation -------------------------------------------------------------
    "CAP_BUYBACK_DILUTION": EvidenceProfile(scopes=("capital_buybacks",), facts=("sbc", "diluted_shares")),
    "CAP_DEBT_BUYBACK": EvidenceProfile(scopes=("capital_debt",)),
    "CAP_ACQUISITIONS": EvidenceProfile(scopes=("capital_acquisitions",)),
    "CAP_DILUTION": EvidenceProfile(scopes=("capital_shares",)),
    "CAP_DIVIDEND": EvidenceProfile(facts=("dividends_paid", "net_income", "operating_cash_flow")),
    "CAP_INCREMENTAL_ROIC": EvidenceProfile(facts=("net_income", "total_assets", "total_debt"), prior_facts=("net_income", "total_assets", "total_debt")),
    # --- business / industry ------------------------------------------------------------
    "BUS_MARKET_SHARE": EvidenceProfile(scopes=("market_share",)),
    "BUS_PRICING_POWER": EvidenceProfile(scopes=("pricing",)),
    "BUS_CUSTOMER_CONCENTRATION": EvidenceProfile(scopes=("customer_concentration",)),
    "BUS_STRUCTURAL_DECLINE": EvidenceProfile(scopes=("decline_signals",)),
    "BUS_INDUSTRY_TEMPLATE": EvidenceProfile(scopes=("industry_data",)),
    # --- industry-specific templates ----------------------------------------------------
    "IND_SOFTWARE_NRR": EvidenceProfile(scopes=("software",)),
    "IND_SOFTWARE_RPO": EvidenceProfile(scopes=("software",)),
    "IND_SOFTWARE_SBC": EvidenceProfile(facts=("sbc", "revenue"), prior_facts=("sbc", "revenue")),
    "IND_SOFTWARE_CAPDEV": EvidenceProfile(facts=("capex_intangible", "revenue")),
    "IND_SEMI_INVENTORY": EvidenceProfile(facts=("inventory",), prior_facts=("inventory", "revenue")),
    "IND_SEMI_CUSTOMER_CONCENTRATION": EvidenceProfile(scopes=("customer_concentration",)),
    "IND_SEMI_CAPEX_DEMAND": EvidenceProfile(facts=("capex",), prior_facts=("capex", "revenue")),
    "IND_BANK_CAPITAL": EvidenceProfile(scopes=("bank_capital",)),
    "IND_BANK_ASSET_QUALITY": EvidenceProfile(scopes=("bank_asset_quality",)),
    "IND_BANK_FUNDING": EvidenceProfile(scopes=("bank_funding",)),
    "IND_REIT_AFFO": EvidenceProfile(scopes=("reit_affo",)),
    "IND_REIT_OCCUPANCY": EvidenceProfile(scopes=("reit_occupancy",)),
    "IND_REIT_LEASES": EvidenceProfile(scopes=("reit_leases",)),
    "IND_REIT_REFINANCING": EvidenceProfile(scopes=("reit_debt",)),
    "IND_LUXURY_PRICING": EvidenceProfile(scopes=("luxury",)),
    "IND_LUXURY_INVENTORY": EvidenceProfile(facts=("inventory", "revenue"), prior_facts=("inventory", "revenue")),
    "IND_ENERGY_RESERVES": EvidenceProfile(scopes=("energy_reserves",)),
    "IND_ENERGY_PRODUCTION_ECONOMICS": EvidenceProfile(scopes=("energy_economics",)),
    "IND_ENERGY_DIVIDEND_COVERAGE": EvidenceProfile(facts=("operating_cash_flow", "capex", "dividends_paid")),
    "IND_PHARMA_PATENT_CLIFF": EvidenceProfile(scopes=("patents",)),
    "IND_PHARMA_CONCENTRATION": EvidenceProfile(scopes=("product_concentration",)),
    "IND_PHARMA_PIPELINE": EvidenceProfile(scopes=("pipeline",)),
    "IND_PHARMA_REGULATORY": EvidenceProfile(scopes=("regulatory",)),
}


def _present_fact(ctx, name: str) -> bool:
    return ctx.facts.get(name) is not None


def _present_prior(ctx, name: str) -> bool:
    return (ctx.prior_facts or {}).get(name) is not None


def _present_metric(ctx, name: str) -> bool:
    return (ctx.metrics or {}).get(name) is not None


def _present_series(ctx, spec: str) -> bool:
    min_points = 2
    name = spec
    if "=" in spec:
        name, _, raw = spec.partition("=")
        try:
            min_points = int(raw)
        except ValueError:
            min_points = 2
    points = [v for _, v in ctx.series(name) if v is not None]
    return len(points) >= min_points


SCOPE_SHAPE = {
    "executive_changes": "executive_turnover",
    "board": "board",
    "voting_structure": "voting_structure",
    "compensation": "compensation",
    "insider_transactions": "insider_transactions",
    "pledging": "pledging",
    "related_party": "related_party_transactions",
    "litigation": "litigation",
}


def _present_scope(ctx, scope: str) -> bool:
    """A governance/business scope is present when the records were actually retrieved."""
    gov = ctx.governance or {}
    bus = ctx.business or {}
    extra = ctx.extra or {}
    # Governance filings coverage flag declared by the acquisition layer.
    filings = extra.get("governance_filings") or {}
    if scope == "accounting_integrity":
        return bool(filings.get("annual_reports_retrieved")) or bool(gov.get("accounting_integrity_covered", gov.get("restatements") is not None))
    if scope == "auditor":
        return bool(gov.get("auditor")) or bool(filings.get("annual_reports_retrieved"))
    if scope == "internal_control":
        return bool(gov.get("internal_control_weaknesses") is not None) or bool(filings.get("internal_control_retrieved"))
    cap = ctx.capital or {}
    if scope in ("independent_director_pct", "insider_pledged_pct"):
        return gov.get(scope) is not None
    if scope == "capital_buybacks":
        return cap.get("buyback_spend") is not None or cap.get("net_share_reduction") is not None
    if scope == "capital_debt":
        return cap.get("debt_increase_same_period") is not None and cap.get("buyback_spend") is not None
    if scope == "capital_acquisitions":
        return cap.get("acquisitions_covered") is True or bool(cap.get("acquisitions"))
    if scope == "capital_shares":
        return cap.get("net_share_reduction") is not None
    if scope in SCOPE_SHAPE:
        shape = SCOPE_SHAPE[scope]
        value = gov.get(shape)
        if scope in ("board", "voting_structure", "compensation"):
            return bool(value) or bool(gov.get("independent_director_pct") is not None and scope == "board")
        # list-scopes: coverage is declared explicitly by the acquisition layer.
        covered_flag = {
            "executive_changes": "turnover_covered",
            "insider_transactions": "insider_covered",
            "pledging": "pledging_covered",
            "related_party": "rpt_covered",
            "litigation": "litigation_covered",
        }[scope]
        return value is not None and bool(gov.get(covered_flag, True))
    if scope == "auditor_changed_recently":
        return bool(gov.get("auditor")) and gov.get("auditor", {}).get("changed_recently") is not None
    if scope == "independent_director_pct":
        return gov.get("independent_director_pct") is not None
    if scope == "insider_pledged_pct":
        return gov.get("insider_pledged_pct") is not None
    # business scopes are evidence sub-dicts.
    key = {
        "market_share": "market_share",
        "pricing": "pricing_change",
        "customer_concentration": "top_customer_share",
        "decline_signals": "decline_signals",
    }.get(scope)
    if key:
        return bus.get(key) is not None
    return bool(bus.get(scope))


def assess_rule_coverage(rule, ctx) -> dict:
    """Return ``{state, required, present, missing, ratio}`` for one rule."""
    profile = RULE_EVIDENCE.get(rule.rule_id)
    if profile is None:
        profile = EvidenceProfile(facts=tuple(rule.required_inputs))
    required: list[str] = []
    present: list[str] = []
    missing: list[str] = []
    checks = (
        [("fact", n) for n in profile.facts]
        + [("prior", n) for n in profile.prior_facts]
        + [("metric", n) for n in profile.metrics]
        + [("series", n) for n in profile.series]
        + [("scope", n) for n in profile.scopes]
    )
    for kind, name in checks:
        label = f"{kind}:{name}"
        required.append(label)
        ok = {
            "fact": _present_fact,
            "prior": _present_prior,
            "metric": _present_metric,
            "series": _present_series,
            "scope": _present_scope,
        }[kind](ctx, name)
        (present if ok else missing).append(label)
    total = len(required)
    ratio = len(present) / total if total else 1.0
    if total == 0 or ratio >= FULL_THRESHOLD:
        state = FULLY_ASSESSED
    elif ratio > UNASSESSED_THRESHOLD:
        state = PARTIALLY_ASSESSED
    else:
        state = UNASSESSED
    return {"state": state, "required": required, "present": present, "missing": missing, "ratio": round(ratio, 4)}


def _finding_status(f) -> Status:
    return f.status if isinstance(f, Status) else Status(f.status)


def rule_coverage_from_findings(rule, ctx, findings: list) -> dict:
    """Combine the declared evidence profile with what the rule evaluator actually observed.

    The evaluator can only return a definitive status (clear/warning/...) when it had enough
    input; if it returned ``unknown`` the evidence is by definition insufficient even if the
    declared profile looks complete (e.g. a ratio that is undefined for these numbers).
    """
    coverage = assess_rule_coverage(rule, ctx)
    rule_findings = [f for f in findings if f.rule_id == rule.rule_id]
    if not rule.applies_to(ctx.industry):
        coverage["state"] = NOT_APPLICABLE
        coverage["reason"] = f"rule not applicable to industry {ctx.industry!r}"
        return coverage
    statuses = {_finding_status(f) for f in rule_findings}
    if Status.UNKNOWN in statuses and coverage["state"] in (FULLY_ASSESSED, PARTIALLY_ASSESSED):
        # The evaluator could not compute from the numbers it was given (e.g. a ratio is
        # undefined for this period), even if the declared profile looked complete. That is a
        # genuine evidence gap, not a partial assessment.
        coverage["state"] = INSUFFICIENT_EVIDENCE
        coverage["reason"] = "evaluator returned unknown (inputs present but evaluation inconclusive)"
    elif not rule_findings:
        coverage["state"] = UNASSESSED
        coverage["reason"] = "no finding produced for applicable rule"
    return coverage


def _dominate(states: list[str]) -> str:
    """Reduce per-rule states to a category state.

    A category is *partially assessed* when at least one of its rules is fully/partially
    assessed, *fully assessed* when every applicable rule is fully assessed, and otherwise
    carries the best residual state (insufficient evidence, then unassessed).
    """
    if not states:
        return UNASSESSED
    if all(s == NOT_APPLICABLE for s in states):
        return NOT_APPLICABLE
    states = [s for s in states if s != NOT_APPLICABLE]
    if not states:
        return NOT_APPLICABLE
    if all(s == FULLY_ASSESSED for s in states):
        return FULLY_ASSESSED
    if any(s in (FULLY_ASSESSED, PARTIALLY_ASSESSED) for s in states):
        return PARTIALLY_ASSESSED
    if any(s == INSUFFICIENT_EVIDENCE for s in states):
        return INSUFFICIENT_EVIDENCE
    return UNASSESSED


def assess_coverage(findings: list, ctx, registry) -> dict:
    """Assess coverage per applicable rule and per diagnostic category.

    ``findings`` may be a filtered subset (category filter); coverage is always computed over
    the full registry so a filtered view cannot inflate coverage.
    """
    per_rule: dict[str, dict] = {}
    per_category: dict[str, dict] = {}
    for rule in registry.all():
        cov = rule_coverage_from_findings(rule, ctx, findings)
        cov["category"] = rule.category
        cov["rule_id"] = rule.rule_id
        cov["label"] = rule.description
        per_rule[rule.rule_id] = cov
        cat = per_category.setdefault(rule.category, {"rules": [], "states": [], "concerns": 0})
        cat["rules"].append(rule.rule_id)
        cat["states"].append(cov["state"])

    category_summary = {}
    for category, data in sorted(per_category.items()):
        states = data["states"]
        applicable = [s for s in states if s != NOT_APPLICABLE]
        counts = {state: states.count(state) for state in COVERAGE_STATES}
        actionable = [f for f in findings if f.category == category and _finding_status(f) in ACTIONABLE_STATUSES]
        assessed_frac = (sum(1 for s in applicable if s in (FULLY_ASSESSED, PARTIALLY_ASSESSED)) / len(applicable)) if applicable else 0.0
        category_summary[category] = {
            "label": CATEGORY_LABELS.get(category, category),
            "state": _dominate(states),
            "applicable_rules": len(applicable),
            "counts": counts,
            "assessed_fraction": round(assessed_frac, 4),
            "actionable_findings": len(actionable),
            "unassessed_rules": sorted([rid for rid in data["rules"] if per_rule[rid]["state"] in (UNASSESSED, INSUFFICIENT_EVIDENCE)]),
            "missing_evidence": sorted({m for rid in data["rules"] for m in per_rule[rid]["missing"]}),
        }

    applicable_rules = [r for r in per_rule.values() if r["state"] != NOT_APPLICABLE]
    assessed = [r for r in applicable_rules if r["state"] in (FULLY_ASSESSED, PARTIALLY_ASSESSED)]
    fraction_assessed = (len(assessed) / len(applicable_rules)) if applicable_rules else 0.0
    # Fraction of *diagnostic categories* that have usable evidence. A category with zero
    # coverage is a real gap that restricts eligibility; an unsupported diagnostic inside an
    # otherwise-covered category is recorded as a limitation instead.
    cats = [row for row in category_summary.values() if row["applicable_rules"] > 0]
    category_fraction = (sum(1 for row in cats if row["assessed_fraction"] > 0) / len(cats)) if cats else 0.0
    if not applicable_rules:
        overall = UNASSESSED
    elif category_fraction >= 0.999 and fraction_assessed >= 0.5:
        # Every diagnostic category that applies has usable evidence, and at least half of the
        # applicable rules are assessed.
        overall = FULLY_ASSESSED
    elif assessed:
        overall = PARTIALLY_ASSESSED
    elif any(r["state"] == INSUFFICIENT_EVIDENCE for r in per_rule.values()):
        overall = INSUFFICIENT_EVIDENCE
    else:
        overall = UNASSESSED
    coverage = {
        "overall": overall,
        "assessed_fraction": round(fraction_assessed, 4),
        "category_assessed_fraction": round(category_fraction, 4),
        "applicable_rules": len(applicable_rules),
        "counts": {state: sum(1 for r in per_rule.values() if r["state"] == state) for state in COVERAGE_STATES},
        "categories": category_summary,
        "per_rule": per_rule,
        "evidence_sources": _evidence_sources(ctx),
    }
    coverage["eligibility"] = coverage_eligibility(coverage, findings)
    return coverage


def _evidence_sources(ctx) -> dict:
    fil = (ctx.extra or {}).get("governance_filings") or {}
    return {
        "annual_reports_retrieved": bool(fil.get("annual_reports_retrieved")),
        "proxy_retrieved": bool(fil.get("proxy_retrieved")),
        "insider_forms_retrieved": bool(fil.get("insider_forms_retrieved")),
        "internal_control_retrieved": bool(fil.get("internal_control_retrieved")),
        "enforcement_retrieved": bool(fil.get("enforcement_retrieved")),
        "annual_periods": fil.get("annual_periods"),
        "quarterly_periods": fil.get("quarterly_periods"),
        "governance_source": fil.get("source"),
        "industry_data": bool((ctx.business or {}).get("industry_template_result")),
        "peer_data": bool(ctx.peers),
    }


def coverage_eligibility(coverage: dict, findings: list) -> dict:
    """Derive the coverage component of purchase eligibility (independent of findings)."""
    overall = coverage["overall"]
    actionable = [f for f in findings if _finding_status(f) in ACTIONABLE_STATUSES]
    base = {"overall_assessment": overall, "assessed_fraction": coverage["assessed_fraction"]}
    if overall in (UNASSESSED, NOT_APPLICABLE) and not actionable:
        return {**base, "purchase_eligibility": "unassessed", "reason": "no usable evidence retrieved for any applicable diagnostic; the issuer is unassessed, NOT healthy"}
    if overall == INSUFFICIENT_EVIDENCE and not actionable:
        return {**base, "purchase_eligibility": "insufficient_evidence", "reason": "evidence retrieved is too thin to support a conclusion"}
    if overall == PARTIALLY_ASSESSED and not actionable:
        # Some evidence is present but a diagnostic category has no usable evidence at all.
        missing_cats = sorted(cat for cat, row in coverage["categories"].items() if row["state"] == UNASSESSED and row["applicable_rules"])
        if missing_cats:
            return {**base, "purchase_eligibility": "partial_coverage", "reason": f"no usable evidence for categories: {', '.join(missing_cats)}"}
        return {**base, "purchase_eligibility": "assessed", "reason": "most evidence assessed; remaining gaps are unsupported diagnostics recorded as limitations"}
    if overall in (PARTIALLY_ASSESSED, UNASSESSED, INSUFFICIENT_EVIDENCE) and actionable:
        # A concern was found with incomplete coverage: still flagged, but coverage is partial.
        return {**base, "purchase_eligibility": "manual_review", "reason": "actionable findings with incomplete research coverage"}
    return {**base, "purchase_eligibility": "assessed", "reason": "coverage sufficient for the consequences to drive eligibility"}


def coverage_gaps(coverage: dict, *, limit: int = 10) -> list[dict]:
    """Rank the rules with the largest missing-evidence gap, for investigation prioritisation."""
    rows = []
    for rid, cov in coverage["per_rule"].items():
        if cov["state"] in (NOT_APPLICABLE, FULLY_ASSESSED):
            continue
        rows.append({"rule_id": rid, "category": cov["category"], "state": cov["state"], "missing": cov["missing"], "ratio": cov["ratio"]})
    rows.sort(key=lambda r: (r["ratio"], -len(r["missing"])))
    return rows[:limit]


__all__ = [
    "CATEGORY_LABELS",
    "COVERAGE_STATES",
    "FULLY_ASSESSED",
    "INSUFFICIENT_EVIDENCE",
    "NOT_APPLICABLE",
    "PARTIALLY_ASSESSED",
    "RULE_EVIDENCE",
    "UNASSESSED",
    "EvidenceProfile",
    "assess_coverage",
    "assess_rule_coverage",
    "coverage_eligibility",
    "coverage_gaps",
    "rule_coverage_from_findings",
]
