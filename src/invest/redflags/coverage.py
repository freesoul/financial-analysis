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

from contextlib import suppress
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

# --- WP9: critical-rule configuration ---------------------------------------------------
# Generic, industry-independent critical set. ``assess_coverage`` accepts a
# ``critical_rules`` override; the module-level names below are the default configuration.
# Software NRR/RPO are in the set but only counted when applicable to the issuer's industry
# (they are ``not_applicable`` elsewhere and therefore excluded from the applicable total).
CRITICAL_RULES = frozenset(
    {
        # Accounting controls / revenue quality / restatements / material weakness.
        "ACC_RESTATEMENT",
        "ACC_MATERIAL_WEAKNESS",
        "ACC_AUDITOR_CHANGE",
        "ACC_CASH_CONVERSION",
        "ACC_ACCRUALS",
        "ACC_RECEIVABLES",
        # Governance: board independence / insider / related-party / litigation / voting / pay.
        "GOV_BOARD_INDEPENDENCE",
        "GOV_VOTING_STRUCTURE",
        "GOV_COMPENSATION",
        "GOV_INSIDER_TXN",
        "GOV_PLEDGING",
        "GOV_RELATED_PARTY",
        "GOV_LITIGATION",
        # Capital acquisition discipline.
        "CAP_ACQUISITIONS",
        # Industry software operating metrics (only where applicable).
        "IND_SOFTWARE_NRR",
        "IND_SOFTWARE_RPO",
    }
)
# Lower-case alias matching the configuration name used by callers.
critical_rules = CRITICAL_RULES
DEFAULT_CRITICAL_RULES = CRITICAL_RULES
CRITICAL_RULE_IDS = CRITICAL_RULES

# Next tier down: material enough to label ``high`` (but not ``critical``) in research
# requests and to order them ahead of purely ``medium`` gaps.
HIGH_MATERIALITY_RULES = frozenset(
    {
        "ACC_FCF_CONVERSION",
        "ACC_LEVERAGE",
        "ACC_INTEREST_COVERAGE",
        "ACC_GOODWILL",
        "ACC_ROIC_WACC",
        "MODEL_BENEISH_M",
        "MODEL_ALTMAN_Z",
        "GOV_EXEC_TURNOVER",
        "CAP_BUYBACK_DILUTION",
        "CAP_DEBT_BUYBACK",
        "CAP_DILUTION",
        "CAP_DIVIDEND",
        "CAP_INCREMENTAL_ROIC",
        "BUS_CUSTOMER_CONCENTRATION",
        "BUS_STRUCTURAL_DECLINE",
    }
)
HIGH_RULES = HIGH_MATERIALITY_RULES

MATERIALITY_CRITICAL = "critical"
MATERIALITY_HIGH = "high"
MATERIALITY_MEDIUM = "medium"
_MATERIALITY_RANK = {MATERIALITY_MEDIUM: 1, MATERIALITY_HIGH: 2, MATERIALITY_CRITICAL: 3}

# Diagnostic reasons for a coverage gap (WP9). Kept as constants so consumers can branch
# on them without string matching.
DIAGNOSTIC_MISSING_SOURCE = "missing_source"
DIAGNOSTIC_EXTRACTION_FAILED = "extraction_failed"
DIAGNOSTIC_STALE_OR_INSUFFICIENT = "stale_or_insufficient"
DIAGNOSTIC_LIKELY_UNDISCLOSED = "likely_undisclosed"
COVERAGE_DIAGNOSTICS = (
    DIAGNOSTIC_MISSING_SOURCE,
    DIAGNOSTIC_EXTRACTION_FAILED,
    DIAGNOSTIC_STALE_OR_INSUFFICIENT,
    DIAGNOSTIC_LIKELY_UNDISCLOSED,
)


def _resolve_critical_rules(critical_rules) -> frozenset:
    return CRITICAL_RULES if critical_rules is None else frozenset(critical_rules)


def rule_materiality(rule_id: str, critical: frozenset | None = None, high: frozenset | None = None) -> str:
    """Map a rule to WP9 research-request materiality: ``critical`` / ``high`` / ``medium``."""
    crit = CRITICAL_RULES if critical is None else critical
    hi = HIGH_MATERIALITY_RULES if high is None else high
    if rule_id in crit:
        return MATERIALITY_CRITICAL
    if rule_id in hi:
        return MATERIALITY_HIGH
    return MATERIALITY_MEDIUM


def is_critical_rule(rule_id: str, critical: frozenset | None = None) -> bool:
    crit = CRITICAL_RULES if critical is None else critical
    return rule_id in crit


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

# --- WP9: per-rule authoritative-source mapping -----------------------------------------
# The likely authoritative source family a researcher should consult for a rule. Used only
# to *direct* follow-up research (and to report whether that family was acquired); it never
# asserts that a particular document contains a particular fact.
RULE_AUTHORITATIVE_SOURCES: dict[str, tuple[str, ...]] = {
    "ACC_CASH_CONVERSION": ("10-K/10-Q financial statements (statement of cash flows and income statement)",),
    "ACC_FCF_CONVERSION": ("10-K/10-Q financial statements (cash-flow statement capex and income statement)",),
    "ACC_ACCRUALS": ("10-K/10-Q financial statements (income statement, cash-flow statement and balance sheet)",),
    "ACC_RECEIVABLES": ("10-K/10-Q revenue and receivables notes", "prior-period comparatives in the same filings"),
    "ACC_CASH_CYCLE": ("10-K/10-Q working-capital disclosures (receivables, inventory and payables notes)",),
    "ACC_LEVERAGE": ("10-K/10-Q debt and liquidity disclosures",),
    "ACC_INTEREST_COVERAGE": ("10-K/10-Q interest expense and EBIT disclosures in the financial statements",),
    "ACC_GOODWILL": ("10-K/10-Q goodwill and intangible-assets notes",),
    "ACC_ROIC_WACC": ("10-K/10-Q financial statements for invested-capital inputs", "company disclosures supporting cost-of-capital inputs"),
    "ACC_MARGINS": ("10-K/10-Q segment and margin disclosures",),
    "ACC_RESTATEMENT": ("10-K/10-Q restatement notes and Item 4.02 8-K disclosures", "auditor opinion in the relevant 10-K"),
    "ACC_AUDITOR_CHANGE": ("8-K Item 4.01 auditor-change disclosure", "auditor opinion and auditor identification in the 10-K"),
    "ACC_MATERIAL_WEAKNESS": ("10-K/10-Q internal-control disclosures (Item 9A) and auditor attestation",),
    "MODEL_BENEISH_M": ("10-K/10-Q financial statements and prior-period comparatives",),
    "MODEL_ALTMAN_Z": ("10-K/10-Q balance-sheet and income-statement disclosures",),
    "MODEL_PIOTROSKI_F": ("10-K/10-Q financial statements and prior-period comparatives",),
    "GOV_EXEC_TURNOVER": ("8-K executive departure/appointment filings", "DEF 14A proxy statement"),
    "GOV_BOARD_INDEPENDENCE": ("DEF 14A proxy statement (board composition and independence disclosure)",),
    "GOV_VOTING_STRUCTURE": ("DEF 14A proxy statement", "10-K charter and voting-rights disclosures"),
    "GOV_COMPENSATION": ("DEF 14A proxy statement (executive compensation disclosure)",),
    "GOV_INSIDER_TXN": ("Form 3/4/5 insider ownership filings",),
    "GOV_PLEDGING": ("DEF 14A proxy statement (insider pledging disclosure)",),
    "GOV_RELATED_PARTY": ("DEF 14A proxy statement related-party disclosure", "10-K related-party notes"),
    "GOV_LITIGATION": ("10-K/10-Q legal-proceedings disclosures", "8-K material legal or regulatory filings"),
    "CAP_BUYBACK_DILUTION": ("10-K/10-Q share-count and buyback disclosures", "10-K stock-compensation note"),
    "CAP_DEBT_BUYBACK": ("10-K/10-Q debt and buyback disclosures",),
    "CAP_ACQUISITIONS": ("10-K/10-Q acquisition notes", "8-K acquisition filings and announcements"),
    "CAP_DILUTION": ("10-K/10-Q share-count disclosures",),
    "CAP_DIVIDEND": ("10-K/10-Q dividend and cash-flow disclosures",),
    "CAP_INCREMENTAL_ROIC": ("10-K/10-Q financial statements and prior-period comparatives",),
    "BUS_MARKET_SHARE": ("industry data", "company operating disclosures and 10-K MD&A"),
    "BUS_PRICING_POWER": ("company operating disclosures and 10-K MD&A pricing/volume commentary", "industry data"),
    "BUS_CUSTOMER_CONCENTRATION": ("10-K major-customer disclosures", "company operating disclosures"),
    "BUS_STRUCTURAL_DECLINE": ("industry data", "company operating disclosures and 10-K MD&A"),
    "BUS_INDUSTRY_TEMPLATE": ("industry data", "10-K/10-Q industry and segment disclosures"),
    "IND_SOFTWARE_NRR": ("company operating disclosures reporting net revenue retention (earnings releases, decks or investor materials)",),
    "IND_SOFTWARE_RPO": ("company operating disclosures reporting remaining performance obligations / RPO (earnings releases, decks or investor materials)",),
    "IND_SOFTWARE_SBC": ("10-K/10-Q stock-based-compensation notes",),
    "IND_SOFTWARE_CAPDEV": ("10-K/10-Q capitalised-software and intangible-assets notes",),
}

# Rules whose metric is a voluntary operating/business disclosure rather than a mandated
# filing line item. Absence after filings were retrieved/searched is therefore reported as
# ``likely_undisclosed`` (hedged) instead of ``extraction_failed``/``missing_source``.
VOLUNTARY_DISCLOSURE_RULES = frozenset({"IND_SOFTWARE_NRR", "IND_SOFTWARE_RPO", "BUS_MARKET_SHARE", "BUS_PRICING_POWER"})


def _ctx_value(ctx, name, default=None):
    if ctx is None:
        return default
    if isinstance(ctx, dict):
        return ctx.get(name, default)
    return getattr(ctx, name, default)


def _ctx_section(ctx, name) -> dict:
    value = _ctx_value(ctx, name, {}) or {}
    return value if isinstance(value, dict) else {}


def _filings_flags(ctx) -> dict:
    fil = (_ctx_section(ctx, "extra").get("governance_filings") or {})
    return fil if isinstance(fil, dict) else {}


def _authoritative_sources(rule_id: str, category: str | None, profile: EvidenceProfile | None) -> tuple[str, ...]:
    mapped = RULE_AUTHORITATIVE_SOURCES.get(rule_id)
    if mapped:
        return mapped
    scopes = set(profile.scopes) if profile else set()
    cat = category or ""
    if scopes & {"accounting_integrity", "internal_control", "auditor"}:
        return ("10-K/10-Q notes and auditor/internal-control disclosures", "8-K filings where applicable")
    if cat == "management_and_governance" or scopes & {"independent_director_pct", "voting_structure", "compensation", "insider_pledged_pct"}:
        return ("DEF 14A proxy statement",)
    if scopes & {"insider_transactions"}:
        return ("Form 3/4/5 insider ownership filings",)
    if scopes & {"software"}:
        return ("company operating disclosures", "10-K/10-Q MD&A operating-metric disclosures")
    if cat == "capital_allocation":
        return ("10-K/10-Q capital-allocation disclosures and financial-statement notes",)
    if cat == "accounting_and_financial_quality":
        return ("10-K/10-Q financial statements and notes",)
    if cat == "business_and_competitive" or rule_id.startswith("IND_"):
        return ("industry data", "company operating disclosures and 10-K/10-Q MD&A")
    return ("10-K/10-Q filings and notes",)


def _source_family_acquired(source: str, ctx) -> bool:
    low = source.lower()
    fil = _filings_flags(ctx)
    gov = _ctx_section(ctx, "governance")
    bus = _ctx_section(ctx, "business")
    extra = _ctx_section(ctx, "extra")
    facts = _ctx_section(ctx, "facts")
    checks: list[bool] = []
    if "proxy" in low or "def 14a" in low:
        checks.append(bool(fil.get("proxy_retrieved")))
        checks.append(bool(gov.get("independent_director_pct") is not None or gov.get("board") or gov.get("voting_structure") or gov.get("compensation")))
    if "form 3/4" in low or "insider ownership" in low:
        checks.append(bool(fil.get("insider_forms_retrieved")))
        checks.append(gov.get("insider_transactions") is not None)
    if "internal-control" in low or "internal control" in low:
        checks.append(bool(fil.get("internal_control_retrieved")))
        checks.append(gov.get("internal_control_weaknesses") is not None)
    if "enforcement" in low:
        checks.append(bool(fil.get("enforcement_retrieved")))
    if "industry data" in low:
        checks.append(bool(bus.get("industry_template_result") is not None))
        checks.append(bool(bus.get("market_share") is not None or bus.get("industry_data")))
    if "company operating disclosure" in low:
        checks.append(bool(bus.get("software")))
        checks.append(bus.get("operating_metrics") is not None or bus.get("nrr") is not None or bus.get("rpo") is not None)
    if "10-k" in low or "10-q" in low or "8-k" in low or "financial statement" in low:
        checks.append(bool(fil.get("annual_reports_retrieved")))
        checks.append(bool(extra.get("filings_complete")))
        checks.append(any(v is not None for k, v in facts.items() if k != "_evidence_ids"))
        checks.append(bool(_ctx_section(ctx, "evidence")))
    return any(checks)


def _source_acquired(rule_id: str, cov: dict, ctx, sources: tuple[str, ...]) -> bool:
    """Whether the likely authoritative source family was acquired for this rule.

    True when some required component is present, or when the filing/evidence flags in
    ``ctx`` show the source family was retrieved (even if the specific component is still
    missing). Voluntary operating metrics are only counted as acquired when an operating
    disclosure is actually present, not merely because a 10-K was retrieved.
    """
    if cov.get("present"):
        return True
    if rule_id in VOLUNTARY_DISCLOSURE_RULES:
        bus = _ctx_section(ctx, "business")
        return bool(bus.get("software") or bus.get("operating_metrics") is not None or bus.get("nrr") is not None or bus.get("rpo") is not None)
    return any(_source_family_acquired(source, ctx) for source in sources)


def _filings_searched(ctx) -> bool:
    fil = _filings_flags(ctx)
    extra = _ctx_section(ctx, "extra")
    return bool(extra.get("filings_complete") or extra.get("source_search_complete") or fil.get("annual_reports_retrieved") or fil.get("proxy_retrieved"))


def _evidence_phrase(component: str) -> str:
    kind, _, name = component.partition(":")
    human = name.replace("_", " ") if name else component
    return f"{component} ({kind} {human})" if name else component


def _required_evidence(cov: dict, label: str) -> list[str]:
    components = list(cov.get("missing") or cov.get("required") or [])
    phrases = [_evidence_phrase(c) for c in components]
    if not phrases:
        phrases = [f"evidence required to assess '{label}' (no specific component is recorded as missing)"]
    return phrases


def _evidence_ids_for(rule_id: str, cov: dict, ctx) -> list[str]:
    ids: set[str] = set()
    names: list[str] = []
    for component in cov.get("present") or []:
        _, _, name = str(component).partition(":")
        if name:
            names.append(name)
    method = getattr(ctx, "evidence_ids", None) if not isinstance(ctx, dict) else None
    if callable(method):
        # Defensive: evidence lookup must never break coverage reporting.
        with suppress(Exception):
            ids.update(str(e) for e in method(*names) if e)
    mapping = (_ctx_section(ctx, "facts").get("_evidence_ids") or {})
    if isinstance(mapping, dict):
        for name in names:
            if mapping.get(name):
                ids.add(str(mapping[name]))
    evidence = _ctx_section(ctx, "evidence")
    for eid in sorted(evidence):
        if rule_id in str(eid) or any(name and name in str(eid) for name in names):
            ids.add(str(eid))
    return sorted(ids)


def _diagnose_gap(rule_id: str, label: str, cov: dict, ctx, sources: tuple[str, ...], source_acquired: bool) -> tuple[str, str]:
    """Derive (diagnostic, reason) from retrieved-source flags only — never from assumed facts."""
    state = cov.get("state")
    missing = list(cov.get("missing") or [])
    present = list(cov.get("present") or [])
    missing_text = ", ".join(missing) if missing else "no single recorded missing component"
    present_text = ", ".join(present) if present else "none recorded"
    source_text = "; ".join(sources)
    if state == INSUFFICIENT_EVIDENCE:
        detail = cov.get("reason") or "evidence retrieved but insufficient/inconclusive to conclude"
        return (
            DIAGNOSTIC_STALE_OR_INSUFFICIENT,
            f"Evidence base is insufficient to conclude on '{label}': {detail}; present: {present_text}; missing: {missing_text}.",
        )
    if state == PARTIALLY_ASSESSED:
        return (
            DIAGNOSTIC_STALE_OR_INSUFFICIENT,
            f"Partial evidence only for '{label}': present: {present_text}; missing: {missing_text}. The missing components are still needed for a conclusion.",
        )
    if rule_id in VOLUNTARY_DISCLOSURE_RULES and _filings_searched(ctx):
        return (
            DIAGNOSTIC_LIKELY_UNDISCLOSED,
            (
                f"No required component for '{label}' is present although filings were retrieved/searched; "
                f"this voluntary operating/business disclosure may be undisclosed in filings rather than merely unretrieved. Missing: {missing_text}."
            ),
        )
    if source_acquired:
        return (
            DIAGNOSTIC_EXTRACTION_FAILED,
            (
                f"Authoritative source appears acquired ({source_text}) but required component(s) are absent from context "
                f"for '{label}': {missing_text}; extraction/normalisation may have failed rather than the source being missing."
            ),
        )
    return (
        DIAGNOSTIC_MISSING_SOURCE,
        f"Authoritative source not acquired in context for '{label}' (likely source: {source_text}); no required component is present. Missing: {missing_text}.",
    )


def _research_question(label: str, category: str, cov: dict, required_evidence: list[str], sources: tuple[str, ...]) -> str:
    missing = list(cov.get("missing") or [])
    missing_text = ", ".join(missing) if missing else "no single recorded missing component (evidence is insufficient/inconclusive or no finding was produced)"
    return (
        f"What evidence is available to assess '{label}' ({category})? "
        f"Obtain and assess: {'; '.join(required_evidence)}. "
        f"Likely authoritative source(s): {'; '.join(sources)}. "
        f"Missing/insufficient evidence at present: {missing_text}. "
        "Absence of evidence must not be treated as a clear result for this rule."
    )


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


def assess_coverage(findings: list, ctx, registry, *, critical_rules=None) -> dict:
    """Assess coverage per applicable rule and per diagnostic category.

    ``findings`` may be a filtered subset (category filter); coverage is always computed over
    the full registry so a filtered view cannot inflate coverage.

    ``critical_rules`` optionally overrides the default :data:`CRITICAL_RULES` configuration
    used for the ``critical_coverage`` block. The aggregate ``assessed_fraction`` and all other
    pre-existing keys are unchanged: critical coverage is reported separately, never folded
    into (or substituted for) the aggregate.
    """
    critical_set = _resolve_critical_rules(critical_rules)
    per_rule: dict[str, dict] = {}
    per_category: dict[str, dict] = {}
    for rule in registry.all():
        cov = rule_coverage_from_findings(rule, ctx, findings)
        cov["category"] = rule.category
        cov["rule_id"] = rule.rule_id
        cov["label"] = rule.description
        cov["critical"] = rule.rule_id in critical_set
        cov["materiality"] = rule_materiality(rule.rule_id, critical=critical_set)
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
    # WP9 critical coverage: the same aggregate computation restricted to the configured
    # critical set. ``counts`` covers applicable critical rules only (its values sum to
    # ``applicable_rules``); not-applicable critical rules are listed separately and never
    # counted as assessed or as gaps. ``unassessed_rules`` here means *not fully assessed*
    # (unassessed, insufficient-evidence or partially assessed); the stricter subsets are
    # also exposed for callers that need them.
    crit_applicable = sorted(rid for rid in critical_set if rid in per_rule and per_rule[rid]["state"] != NOT_APPLICABLE)
    crit_not_applicable = sorted(rid for rid in critical_set if rid in per_rule and per_rule[rid]["state"] == NOT_APPLICABLE)
    crit_counts = {state: sum(1 for rid in crit_applicable if per_rule[rid]["state"] == state) for state in COVERAGE_STATES}
    crit_assessed = sum(1 for rid in crit_applicable if per_rule[rid]["state"] in (FULLY_ASSESSED, PARTIALLY_ASSESSED))
    crit_fraction = (crit_assessed / len(crit_applicable)) if crit_applicable else 0.0
    crit_fully = sum(1 for rid in crit_applicable if per_rule[rid]["state"] == FULLY_ASSESSED)
    not_fully_assessed = sorted(rid for rid in crit_applicable if per_rule[rid]["state"] != FULLY_ASSESSED)
    critical_coverage = {
        "applicable_rules": len(crit_applicable),
        "total_applicable": len(crit_applicable),
        "counts": crit_counts,
        "assessed_fraction": round(crit_fraction, 4),
        "fully_assessed_fraction": round((crit_fully / len(crit_applicable)) if crit_applicable else 0.0, 4),
        "critical_rules": sorted(critical_set),
        "configured_critical_rules": sorted(critical_set),
        "applicable_critical_rules": crit_applicable,
        "rule_ids": list(crit_applicable),
        "not_applicable_rules": crit_not_applicable,
        "unassessed_rules": list(not_fully_assessed),
        "not_fully_assessed_rules": list(not_fully_assessed),
        "unassessed_or_insufficient_rules": sorted(rid for rid in crit_applicable if per_rule[rid]["state"] in (UNASSESSED, INSUFFICIENT_EVIDENCE)),
        "partially_assessed_rules": sorted(rid for rid in crit_applicable if per_rule[rid]["state"] == PARTIALLY_ASSESSED),
    }
    coverage = {
        "overall": overall,
        "assessed_fraction": round(fraction_assessed, 4),
        "category_assessed_fraction": round(category_fraction, 4),
        "applicable_rules": len(applicable_rules),
        "counts": {state: sum(1 for r in per_rule.values() if r["state"] == state) for state in COVERAGE_STATES},
        "categories": category_summary,
        "per_rule": per_rule,
        "evidence_sources": _evidence_sources(ctx),
        "critical_coverage": critical_coverage,
        "critical_rules": sorted(critical_set),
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


def _fallback_category(rule_id: str) -> str:
    prefix = rule_id.split("_", 1)[0]
    return {
        "ACC": "accounting_and_financial_quality",
        "MODEL": "accounting_and_financial_quality",
        "GOV": "management_and_governance",
        "CAP": "capital_allocation",
        "BUS": "business_and_competitive",
        "IND": "business_and_competitive",
    }.get(prefix, "unknown")


def _effective_ctx(coverage: dict, ctx):
    """Use ``ctx`` when supplied; otherwise synthesise a minimal context from the coverage
    block's recorded evidence-source flags so source/diagnostic derivation still works."""
    if ctx is not None:
        return ctx
    sources = coverage.get("evidence_sources") or {}
    business = {"industry_template_result": {}} if sources.get("industry_data") else {}
    return {
        "extra": {"governance_filings": dict(sources)},
        "facts": {},
        "governance": {},
        "business": business,
        "evidence": {},
    }


def _resolve_request_critical(coverage: dict, critical_rules) -> frozenset:
    if critical_rules is not None:
        return frozenset(critical_rules)
    block = coverage.get("critical_coverage") or {}
    configured = block.get("configured_critical_rules") or block.get("critical_rules") or coverage.get("critical_rules")
    return frozenset(configured) if configured else CRITICAL_RULES


def build_research_requests(coverage: dict, ctx=None, *, critical_rules=None, high_rules=None, limit: int | None = None) -> list[dict]:
    """Build deterministic research requests for every rule that is not fully assessed.

    Covers ``unassessed``, ``insufficient_evidence`` and ``partially_assessed`` rules only;
    ``fully_assessed`` and ``not_applicable`` rules produce no request. Each row is templated
    from the rule's label, declared evidence profile and missing components — no facts about
    the issuer are invented. Ordering is deterministic: critical materiality first, then
    high, then medium; within a materiality tier, lowest assessed ratio and largest missing
    set first, ties broken by rule id.
    """
    critical_set = _resolve_request_critical(coverage, critical_rules)
    high_set = HIGH_MATERIALITY_RULES if high_rules is None else frozenset(high_rules)
    eff_ctx = _effective_ctx(coverage, ctx)
    requests: list[dict] = []
    for rid, cov in (coverage.get("per_rule") or {}).items():
        state = cov.get("state")
        if state in (NOT_APPLICABLE, FULLY_ASSESSED):
            continue
        label = cov.get("label") or rid
        category = cov.get("category") or _fallback_category(rid)
        materiality = cov.get("materiality") if (critical_rules is None and rid in critical_set) else rule_materiality(rid, critical=critical_set, high=high_set)
        # Normalise materiality values recorded by assess_coverage to the WP9 three-tier scale.
        if materiality not in (MATERIALITY_CRITICAL, MATERIALITY_HIGH, MATERIALITY_MEDIUM):
            materiality = rule_materiality(rid, critical=critical_set, high=high_set)
        profile = RULE_EVIDENCE.get(rid)
        sources = _authoritative_sources(rid, cov.get("category"), profile)
        required_evidence = _required_evidence(cov, label)
        source_acquired = _source_acquired(rid, cov, eff_ctx, sources)
        diagnostic, reason = _diagnose_gap(rid, label, cov, eff_ctx, sources, source_acquired)
        missing = list(cov.get("missing") or [])
        requests.append(
            {
                "rule_id": rid,
                "label": label,
                "category": category,
                "state": state,
                "materiality": materiality,
                "critical": rid in critical_set,
                "is_critical": rid in critical_set,
                "research_question": _research_question(label, category, cov, required_evidence, sources),
                "required_evidence": required_evidence,
                "missing_evidence": list(missing),
                "missing": list(missing),
                "likely_authoritative_source": "; ".join(sources),
                "likely_authoritative_sources": list(sources),
                "source_acquired": bool(source_acquired),
                "diagnostic": diagnostic,
                "reason": reason,
                "evidence_ids": _evidence_ids_for(rid, cov, eff_ctx),
                "ratio": cov.get("ratio", 0.0),
                "present": list(cov.get("present") or []),
            }
        )
    requests.sort(key=lambda r: (-_MATERIALITY_RANK.get(r["materiality"], 1), r["ratio"], -len(r["missing"]), r["rule_id"]))
    return requests if limit is None else requests[:limit]


def coverage_gaps(coverage: dict, *, limit: int = 10, ctx=None) -> list[dict]:
    """Rank the rules with the largest missing-evidence gap, for investigation prioritisation.

    Backwards compatible: every row still carries ``rule_id``, ``category``, ``state``,
    ``missing`` and ``ratio`` with the historical ordering (lowest ratio, then largest
    missing set). WP9 extends each row with the full research-request fields (materiality,
    research question, required evidence, likely authoritative source, source-acquired flag,
    diagnostic and reason). Pass ``ctx`` for source/diagnostic derivation from the live
    context; without it, derivation falls back to the coverage block's evidence-source flags.
    """
    rows = build_research_requests(coverage, ctx)
    rows.sort(key=lambda r: (r["ratio"], -len(r["missing"]), r["rule_id"]))
    return rows[:limit]


__all__ = [
    "CATEGORY_LABELS",
    "COVERAGE_DIAGNOSTICS",
    "COVERAGE_STATES",
    "CRITICAL_RULES",
    "CRITICAL_RULE_IDS",
    "DEFAULT_CRITICAL_RULES",
    "DIAGNOSTIC_EXTRACTION_FAILED",
    "DIAGNOSTIC_LIKELY_UNDISCLOSED",
    "DIAGNOSTIC_MISSING_SOURCE",
    "DIAGNOSTIC_STALE_OR_INSUFFICIENT",
    "FULLY_ASSESSED",
    "HIGH_MATERIALITY_RULES",
    "HIGH_RULES",
    "INSUFFICIENT_EVIDENCE",
    "MATERIALITY_CRITICAL",
    "MATERIALITY_HIGH",
    "MATERIALITY_MEDIUM",
    "NOT_APPLICABLE",
    "PARTIALLY_ASSESSED",
    "RULE_AUTHORITATIVE_SOURCES",
    "RULE_EVIDENCE",
    "UNASSESSED",
    "VOLUNTARY_DISCLOSURE_RULES",
    "EvidenceProfile",
    "assess_coverage",
    "assess_rule_coverage",
    "build_research_requests",
    "coverage_eligibility",
    "coverage_gaps",
    "critical_rules",
    "is_critical_rule",
    "rule_coverage_from_findings",
    "rule_materiality",
]
