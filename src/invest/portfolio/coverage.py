# pylint: disable=line-too-long,too-many-locals,too-many-branches,too-many-statements,too-many-return-statements,too-many-arguments
"""Milestone 7.3.1 / 7.4 WP6 — research coverage reconciliation and coverage funnel.

Produces three complementary views over the *same* assessment set:

* :func:`coverage_report` (legacy 7.3.1 keys unchanged) — per-capability coverage counted by
  issuer count and by NAV, separating *company-specific* evidence from generic
  market-baseline substitution.
* The WP6 **coverage funnel** added by 7.4 — a full per-issuer/per-instrument funnel
  (accounting identification through publishable valuation, expected-return availability,
  allocation/purchase eligibility and remaining limitations), NAV-weighted coverage against
  several explicit denominators, missing-coverage root-cause grouping with quantified NAV
  impact (one primary root cause per unresolved holding, so the primary table never
  double-counts), and separate capability readiness.  Financial-statement coverage is never
  conflated with valuation coverage, valuation coverage is never conflated with allocation
  eligibility, and a generic baseline return never counts as company-specific research.
  Stages genuinely not surfaced in the assessment/base/red-flag structures are reported as
  explicit ``unknown`` (evidence ``not_surfaced``), never as covered.
* :func:`expected_return_distribution` — unchanged from 7.3.1.
"""

from __future__ import annotations

from ..coercion import as_text, to_float
from .research_outcomes import OUTCOMES, assessment_outcome, depth_rank, identity_quarantine

CAPABILITIES = (
    "identified",
    "financial_statements",
    "financial_diagnostics",
    "management_assessed",
    "guidance_assessed",
    "dependencies_assessed",
    "independent_valuation",
    "expected_shareholder_return",
    "purchase_permission",
    "implementable_security_decision",
)

_COMPONENT_TO_CAPABILITY = {
    "financial_statements": ("financial_performance",),
    "financial_diagnostics": ("financial_performance", "valuation_uncertainty"),
    "management_assessed": ("management_integrity",),
    "guidance_assessed": ("guidance_credibility",),
    "dependencies_assessed": ("economic_exposure",),
    "independent_valuation": ("intrinsic_valuation",),
}

#: WP6 funnel stages, in funnel order.
FUNNEL_STAGES = (
    "accounting_identification",
    "economic_classification",
    "issuer_identity_resolution",
    "market_price_availability",
    "historical_market_data_coverage",
    "financial_statement_availability",
    "research_availability",
    "guidance_availability",
    "management_evidence",
    "red_flag_evidence_coverage",
    "peer_availability",
    "dependency_coverage",
    "quantified_dependencies",
    "publishable_valuation",
    "expected_return_availability",
    "allocation_eligibility",
    "purchase_eligibility",
    "remaining_limitations",
)

#: Stages that only apply to company-researchable operating companies (WP2 7.5).
_RESEARCH_DEPENDENT_STAGES = (
    "financial_statement_availability",
    "research_availability",
    "guidance_availability",
    "management_evidence",
    "red_flag_evidence_coverage",
    "peer_availability",
    "dependency_coverage",
    "quantified_dependencies",
    "publishable_valuation",
    "expected_return_availability",
    "allocation_eligibility",
    "purchase_eligibility",
    "remaining_limitations",
)

#: WP6 root-cause categories (task list, order preserved) plus the honest fallback.
ROOT_CAUSE_CATEGORIES = (
    "identity_conflict",
    "missing_instrument_identity",
    "missing_issuer_mapping",
    "missing_filing",
    "missing_financial_observation",
    "statement_acquisition_only",
    "valuation_inputs_missing",
    "publication_evidence_required",
    "insufficient_management_evidence",
    "unsupported_specialized_methodology",
    "unavailable_external_provider",
    "research_budget",
    "stale_data",
    "ambiguous_economic_classification",
    "economic_validation_failure",
    "material_red_flags",
    "unresolved_claims",
    "allocation_eligibility_blocked",
    "missing_company_research",
)
UNSPECIFIED_ROOT_CAUSE = "unspecified_missing_coverage"
ALL_ROOT_CAUSES = (*ROOT_CAUSE_CATEGORIES, UNSPECIFIED_ROOT_CAUSE)

#: Explicit NAV denominators used for NAV-weighted funnel coverage.
DENOMINATOR_KEYS = (
    "total_accounting_nav",
    "accessible_nav",
    "investable_nav",
    "deployable_cash",
    "research_eligible_nav",
    "operating_company_equity_nav",
    "asset_class_analysis_eligible_nav",
    "security_optimization_universe",
    "valuation_driven_allocation_universe",
    "restricted_and_unresolved_capital",
    "relevant_asset_class_nav",
)

#: WP3/WP6 separate portfolio capabilities (never collapsed into one readiness flag).
CAPABILITY_READINESS_KEYS = (
    "accounting",
    "historical_performance",
    "market_risk",
    "covariance_based_analysis",
    "strategic_asset_allocation",
    "fundamental_scenario_analysis",
    "security_level_optimization",
    "valuation_driven_optimization",
    "transaction_implementation_simulation",
    "manual_review_only_analysis",
)

_STATUS_WORDS = {
    "available": "available",
    "fully": "available",
    "fully_assessed": "available",
    "eligible": "available",
    "permitted": "available",
    "yes": "available",
    "true": "available",
    "covered": "available",
    "partial": "partial",
    "partially": "partial",
    "partially_assessed": "partial",
    "partial_coverage": "partial",
    "permitted_with_conditions": "partial",
    "eligible_with_conditions": "partial",
    "conditional": "partial",
    "unavailable": "unavailable",
    "not_available": "unavailable",
    "missing": "unavailable",
    "refused": "unavailable",
    "blocked": "unavailable",
    "ineligible": "unavailable",
    "requires_manual_review": "unavailable",
    "manual_review": "unavailable",
    "unknown": "unknown",
    "not_surfaced": "unknown",
    "not_applicable": "not_applicable",
    "n/a": "not_applicable",
    "na": "not_applicable",
    "baseline_only": "baseline_only",
    "generic_baseline": "baseline_only",
    "market_baseline": "baseline_only",
    "baseline": "baseline_only",
    "diagnostic_only": "unavailable",
    "withheld": "unavailable",
}


# Shared scalar/text coercion helpers.
_num = to_float
_text = as_text


def _frac(numerator, denominator):
    if numerator is None or denominator is None:
        return None
    try:
        numerator = float(numerator)
        denominator = float(denominator)
    except (TypeError, ValueError):
        return None
    if denominator <= 0:
        return None
    return round(numerator / denominator, 4)


def _norm_status(value):
    """Normalise an explicit stage/status value to a funnel status word, or None."""
    if value is None:
        return None
    if isinstance(value, bool):
        return "available" if value else "unavailable"
    if isinstance(value, (list, tuple, set)):
        return "available" if len(value) > 0 else "unavailable"
    if isinstance(value, dict):
        for key in ("status", "state", "availability", "coverage", "result"):
            if value.get(key) is not None:
                return _norm_status(value.get(key))
        if value.get("available") is not None:
            return _norm_status(value.get("available"))
        fraction = _num(value.get("coverage_fraction"))
        if fraction is not None:
            return "available" if fraction >= 0.8 else ("partial" if fraction > 0 else "unavailable")
        count = _num(value.get("count"))
        if count is not None:
            return "available" if count > 0 else "unavailable"
        return None
    text = _text(value).lower().replace(" ", "_").replace("-", "_")
    return _STATUS_WORDS.get(text, text or None) if text else None


def _stage(status: str, evidence: str, detail: str = "", **extra) -> dict:
    entry = {"status": status, "evidence": evidence}
    if detail:
        entry["detail"] = detail
    entry.update(extra)
    return entry


def _comp(assessment: dict, name: str):
    components = assessment.get("components") or {}
    comp = components.get(name)
    return comp if isinstance(comp, dict) else None


def _explicit_stage(assessment: dict, stage: str, *extra_names):
    """Explicitly-surfaced stage value from assessment top level / funnel dicts, else None."""
    names = (stage, *extra_names)
    for container_name in (None, "funnel", "stages", "coverage_funnel"):
        container = assessment if container_name is None else assessment.get(container_name)
        if not isinstance(container, dict):
            continue
        for name in names:
            if name in container and container.get(name) is not None:
                status = _norm_status(container.get(name))
                if status:
                    return _stage(status, "explicit_field", f"explicit {name}={container.get(name)!r} surfaced on assessment")
            status_key = f"{name}_status"
            if container.get(status_key) is not None:
                status = _norm_status(container.get(status_key))
                if status:
                    return _stage(status, "explicit_field", f"explicit {status_key}={container.get(status_key)!r} surfaced on assessment")
    return None


def _holding_value(assessments: list[dict], base: dict | None, nav: float) -> dict[str, float]:
    """Map issuer_id -> NAV value (fraction) from listings or the investable base holdings. (legacy, unchanged)"""
    values: dict[str, float] = {}
    for assessment in assessments:
        issuer_id = str(assessment.get("issuer_id"))
        total = sum(float(row.get("market_value_base") or 0.0) for row in assessment.get("listings") or [])
        values[issuer_id] = values.get(issuer_id, 0.0) + total
    if base:
        for _asset_id, holding in (base.get("holdings") or {}).items():
            issuer_id = str(holding.get("issuer_id") or "")
            if issuer_id:
                values[issuer_id] = values.get(issuer_id, 0.0) + float(holding.get("value_base") or 0.0)
    if nav > 0:
        return {issuer_id: value / nav for issuer_id, value in values.items()}
    return {issuer_id: 0.0 for issuer_id in values}


def _capability_available(assessment: dict, capability: str) -> bool:
    if capability == "identified":
        return bool(assessment.get("issuer_id"))
    components = assessment.get("components") or {}
    if capability in _COMPONENT_TO_CAPABILITY:
        return all((components.get(name) or {}).get("state") in {"available", "partial"} for name in _COMPONENT_TO_CAPABILITY[capability])
    if capability == "expected_shareholder_return":
        return bool((assessment.get("expected_return_bounded") or {}).get("company_specific"))
    return False


def _base_by_issuer(base: dict | None) -> dict[str, dict]:
    """issuer_id -> merged base holding (value_base summed, listings concatenated)."""
    result: dict[str, dict] = {}
    if not isinstance(base, dict):
        return result
    for asset_id, holding in (base.get("holdings") or {}).items():
        if not isinstance(holding, dict):
            continue
        issuer_id = holding.get("issuer_id")
        if not issuer_id and _text(asset_id).startswith("issuer:"):
            issuer_id = _text(asset_id).split(":", 1)[1] or None
        if not issuer_id:
            continue
        key = _text(issuer_id)
        merged = result.setdefault(
            key,
            {
                "issuer_id": issuer_id,
                "value_base": 0.0,
                "listings": [],
                "has_value": False,
            },
        )
        value = _num(holding.get("value_base"))
        if value is not None:
            merged["value_base"] += value
            merged["has_value"] = True
        for field in ("asset_class", "sector", "region", "country", "currency", "symbol", "name", "investable", "restricted", "reasons", "research_eligible"):
            if merged.get(field) is None and holding.get(field) is not None:
                merged[field] = holding.get(field)
        merged["listings"].extend([row for row in (holding.get("listings") or []) if isinstance(row, dict)])
        # Keep flags from any constituent holding.
        if holding.get("investable") is False:
            merged["investable"] = False
    return result


def _positions_by_issuer(positions) -> dict[str, list[dict]]:
    rows: list[dict] = []
    if isinstance(positions, dict):
        for key in ("positions", "lots", "holdings"):
            if isinstance(positions.get(key), list):
                rows = positions[key]
                break
    elif isinstance(positions, (list, tuple)):
        rows = list(positions)
    grouped: dict[str, list[dict]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        for candidate in (row.get("issuer_id"), row.get("symbol"), row.get("ticker")):
            if candidate:
                grouped.setdefault(_text(candidate), []).append(row)
                break
    return grouped


def _redflag_map(redflags):
    """Normalise red-flag inputs to (issuer_id -> item, meta). Accepts per-issuer dicts,
    lists of items, or a full red-flag portfolio report with ``per_issuer``."""
    meta: dict = {}
    if redflags is None:
        return {}, meta
    if isinstance(redflags, dict) and isinstance(redflags.get("per_issuer"), dict):
        meta = {k: redflags.get(k) for k in ("total_nav", "research_eligible_nav", "non_research_eligible_nav") if redflags.get(k) is not None}
        return {_text(k): v for k, v in redflags["per_issuer"].items() if isinstance(v, dict)}, meta
    if isinstance(redflags, dict):
        # Could be a holdings/summary wrapper.
        for key in ("items", "holdings", "issuers", "assessments"):
            rows = redflags.get(key)
            if isinstance(rows, list):
                return _redflag_map(rows)[0], meta
        return {_text(k): v for k, v in redflags.items() if isinstance(v, dict)}, meta
    if isinstance(redflags, (list, tuple)):
        mapping = {}
        for item in redflags:
            if isinstance(item, dict) and item.get("issuer_id"):
                mapping[_text(item["issuer_id"])] = item
        return mapping, meta
    return {}, meta


def _walk_strings(value, out: list[str], depth: int = 0):
    if depth > 8:
        return
    if isinstance(value, str):
        if value.strip():
            out.append(value)
    elif isinstance(value, dict):
        for item in value.values():
            _walk_strings(item, out, depth + 1)
    elif isinstance(value, (list, tuple, set)):
        for item in value:
            _walk_strings(item, out, depth + 1)


def _signals(*sources) -> str:
    texts: list[str] = []
    for source in sources:
        _walk_strings(source, texts)
    return " | ".join(texts).lower()


def _has(signal_text: str, *phrases: str) -> bool:
    return any(phrase in signal_text for phrase in phrases)


_DENOM_ALIASES = {
    "total_accounting_nav": ("total_accounting_nav", "accounting_nav", "total_nav", "nav", "total_net_assets"),
    "accessible_nav": ("accessible_nav",),
    "investable_nav": ("investable_nav", "investable_securities_nav", "investable_value", "investable"),
    "deployable_cash": ("deployable_cash", "available_cash", "investable_cash"),
    "research_eligible_nav": ("research_eligible_nav", "eligible_nav", "research_nav"),
    "operating_company_equity_nav": ("operating_company_equity_nav", "operating_equity_nav", "operating_company_nav"),
    "asset_class_analysis_eligible_nav": ("asset_class_analysis_eligible_nav", "asset_class_eligible_nav", "asset_class_analysis_nav"),
    "security_optimization_universe": ("security_optimization_universe", "security_optimization_nav", "optimisation_universe", "optimization_universe"),
    "valuation_driven_allocation_universe": ("valuation_driven_allocation_universe", "valuation_driven_universe", "valuation_driven_nav"),
    "restricted_and_unresolved_capital": ("restricted_and_unresolved_capital", "restricted_capital", "restricted_or_locked_value"),
    "relevant_asset_class_nav": ("relevant_asset_class_nav", "relevant_nav", "asset_class_nav"),
    # Internal supporting denominator (folded into restricted_and_unresolved_capital).
    "non_deployable_cash": ("non_deployable_cash",),
}

DENOMINATOR_DEFINITIONS = {
    "total_accounting_nav": (
        "Total accounting NAV: all non-cash holdings (operating companies, funds/ETFs, bonds, gold, "
        "crypto, restricted) plus total cash. Includes every position once; fund look-through rows "
        "are excluded to avoid double counting."
    ),
    "accessible_nav": (
        "Accessible NAV: total accounting NAV minus restricted, locked, nontradable and "
        "unresolved-identity capital. Capital the allocator can actually act on."
    ),
    "investable_nav": (
        "Investable securities NAV: market value of all non-cash securities that are accessible "
        "(operating-company equities plus asset-class instruments such as bond/gold/crypto funds). "
        "Excludes deployable cash and restricted/unresolved capital."
    ),
    "deployable_cash": (
        "Deployable cash: available (settled minus reserved minus locked) cash in base currency. "
        "Not double counted inside investable securities NAV."
    ),
    "research_eligible_nav": (
        "Company-research-eligible NAV: operating-company securities eligible for fundamental "
        "company research. Excludes funds, bond ETFs, gold ETCs, crypto and cash, which are covered "
        "by asset-class analysis."
    ),
    "operating_company_equity_nav": (
        "Operating-company equity NAV: market value of single operating-company equity/ADR/REIT "
        "holdings (including name-keyed broker real-asset entries once classified as operating "
        "companies). Excludes funds/ETFs/ETCs, cash, crypto and restricted assets."
    ),
    "asset_class_analysis_eligible_nav": (
        "Asset-class-analysis-eligible NAV: non-operating-company instruments analysed at the "
        "asset-class/fund level (equity/bond/money-market ETFs, gold ETCs, crypto). Not counted as "
        "missing company research."
    ),
    "security_optimization_universe": (
        "Security-optimization universe: operating-company securities admitted to the security-level "
        "optimizer (after authoritative classification and tradability gates). Asset-class "
        "instruments, cash and restricted holdings are held out by policy and reported in their own "
        "denominators."
    ),
    "valuation_driven_allocation_universe": (
        "Valuation-driven allocation universe: issuer NAV with affirmative publishable valuation "
        "evidence AND eligible_for_valuation_driven_allocation=True. Diagnostic/conditional "
        "valuations never enter this universe."
    ),
    "restricted_and_unresolved_capital": (
        "Restricted and unresolved capital: restricted/locked/nontradable positions, holdings with "
        "unresolved issuer identity, and non-deployable cash (reserved for pending orders, locked "
        "or unsettled). Excluded from accessible/investable NAV and deployable cash."
    ),
    "relevant_asset_class_nav": (
        "Relevant asset-class NAV (legacy aggregation): sum of broker/economic asset classes "
        "including cash; retained for backward compatibility with 7.4 consumers."
    ),
}


def _explicit_denominator(denominators, key):
    if not isinstance(denominators, dict):
        return None
    for alias in _DENOM_ALIASES[key]:
        if alias in denominators and denominators.get(alias) is not None:
            return denominators.get(alias)
    return None


def _publishable_and_allocation_eligible(assessment: dict) -> bool:
    eligibility = assessment.get("eligibility") or {}
    evidence = eligibility.get("publication_evidence") or assessment.get("publication_evidence") or {}
    publishable = (
        evidence.get("publishable") is True
        if isinstance(evidence, dict) and "publishable" in evidence
        else eligibility.get("point_estimate_publishable") is True
    )
    return bool(publishable and eligibility.get("eligible_for_valuation_driven_allocation") is True)


def _build_denominators(*, base, denominators, eligible_nav, redflags_meta, assessments, issuer_values, base_by_issuer, positions=None):
    """Resolve the explicit NAV denominators (Milestone 7.5 WP2) from authoritative evidence.

    Uns ufaced denominators stay None (never assumed). The decomposition is reconciled explicitly
    rather than reporting coincidentally equal values for economically different universes.
    """
    values: dict[str, float | None] = {}
    sources: dict[str, str] = {}
    relevant_by_class = None

    def take(key, raw, source):
        if isinstance(raw, dict):
            return
        number = _num(raw)
        if number is not None:
            values[key] = number
            sources[key] = source

    explicit_total = _explicit_denominator(denominators, "total_accounting_nav")
    take("total_accounting_nav", explicit_total, "explicit_denominators")
    if values.get("total_accounting_nav") is None and isinstance(base, dict):
        totals = base.get("totals") if isinstance(base.get("totals"), dict) else {}
        take("total_accounting_nav", _num(base.get("nav")) or _num(base.get("total_net_assets")) or _num(base.get("total_nav")) or _num(totals.get("total_net_assets")), "base")
    if values.get("total_accounting_nav") is None:
        take("total_accounting_nav", redflags_meta.get("total_nav"), "redflags_total_nav")
    if values.get("total_accounting_nav") is None:
        summed = sum(v for v in issuer_values.values() if v is not None)
        if summed > 0:
            values["total_accounting_nav"] = summed
            sources["total_accounting_nav"] = "sum_of_assessed_issuer_values_fallback (may understate total NAV if excluded holdings are not assessed)"

    total = values.get("total_accounting_nav")
    base_holdings = base.get("holdings") if isinstance(base, dict) and isinstance(base.get("holdings"), dict) else {}
    base_has_holdings = bool(base_holdings)
    positions_list = positions if isinstance(positions, list) else []

    # Deployable cash: explicit input, else base.cash_weight * base nav (computed available cash).
    take("deployable_cash", _explicit_denominator(denominators, "deployable_cash"), "explicit_denominators")
    if values.get("deployable_cash") is None and isinstance(base, dict) and "cash_weight" in base and total is not None:
        base_nav = _num(base.get("nav")) or total
        values["deployable_cash"] = float(base.get("cash_weight") or 0.0) * base_nav
        sources["deployable_cash"] = "base_cash_weight_times_nav (computed available cash)"

    # Restricted / locked / nontradable capital (and unresolved issuer identity when surfaced).
    take("restricted_and_unresolved_capital", _explicit_denominator(denominators, "restricted_and_unresolved_capital"), "explicit_denominators")
    if values.get("restricted_and_unresolved_capital") is None:
        restricted_positions = [
            p for p in positions_list
            if isinstance(p, dict) and (p.get("restricted") or p.get("locked") or p.get("nontradable"))
        ]
        if positions_list:
            restricted_positions_value = sum(_num(p.get("market_value_base")) or 0.0 for p in restricted_positions)
            non_deployable_cash = _num(_explicit_denominator(denominators, "non_deployable_cash")) or 0.0
            values["restricted_and_unresolved_capital"] = restricted_positions_value + non_deployable_cash
            sources["restricted_and_unresolved_capital"] = (
                "computed_positions_restricted_locked_nontradable + non_deployable_cash (reserved/locked/unsettled)"
                if non_deployable_cash
                else "computed_positions_restricted_locked_nontradable"
            )
        elif base_has_holdings:
            restricted_holdings = [h for h in base_holdings.values() if isinstance(h, dict) and (h.get("restricted") or h.get("locked"))]
            non_deployable_cash = _num(_explicit_denominator(denominators, "non_deployable_cash")) or 0.0
            values["restricted_and_unresolved_capital"] = sum(_num(h.get("value_base")) or 0.0 for h in restricted_holdings) + non_deployable_cash
            sources["restricted_and_unresolved_capital"] = "base_holdings_restricted_locked" + (" + non_deployable_cash" if non_deployable_cash else "")
    restricted = values.get("restricted_and_unresolved_capital")

    take("accessible_nav", _explicit_denominator(denominators, "accessible_nav"), "explicit_denominators")
    if values.get("accessible_nav") is None and total is not None and restricted is not None:
        values["accessible_nav"] = max(0.0, total - restricted)
        sources["accessible_nav"] = "total_accounting_nav_minus_restricted_and_unresolved_capital"

    # Operating-company equity NAV: authoritative research-eligible operating companies.
    take("operating_company_equity_nav", _explicit_denominator(denominators, "operating_company_equity_nav"), "explicit_denominators")
    if values.get("operating_company_equity_nav") is None and base_has_holdings:
        has_research_flags = any(isinstance(h.get("research_eligible"), bool) for h in base_holdings.values() if isinstance(h, dict))
        equity_value = 0.0
        seen_equity = False
        for holding in base_holdings.values():
            if not isinstance(holding, dict):
                continue
            research_flag = holding.get("research_eligible")
            restricted_holding = bool(holding.get("restricted") or holding.get("locked"))
            if has_research_flags:
                if research_flag is True and not restricted_holding:
                    seen_equity = True
                    equity_value += _num(holding.get("value_base")) or 0.0
            elif _text(holding.get("asset_class")).lower() in {"equity", "adr", "reit"} and not restricted_holding:
                seen_equity = True
                equity_value += _num(holding.get("value_base")) or 0.0
        if seen_equity:
            values["operating_company_equity_nav"] = equity_value
            sources["operating_company_equity_nav"] = (
                "base_holdings_research_eligible_operating_companies"
                if has_research_flags
                else "base_holdings_equity_adr_reit_asset_classes (asset_class only; research flags not surfaced)"
            )

    # Investable securities NAV: accessible non-cash securities, excluding deployable cash.
    take("investable_nav", _explicit_denominator(denominators, "investable_nav"), "explicit_denominators")
    if values.get("investable_nav") is None and base_has_holdings:
        restricted_holdings_value = sum(
            (_num(h.get("value_base")) or 0.0)
            for h in base_holdings.values()
            if isinstance(h, dict) and (h.get("restricted") or h.get("locked"))
        )
        holdings_value = sum((_num(h.get("value_base")) or 0.0) for h in base_holdings.values() if isinstance(h, dict))
        values["investable_nav"] = max(0.0, holdings_value - restricted_holdings_value)
        sources["investable_nav"] = "base_holdings_non_cash_securities_minus_restricted"
    if values.get("investable_nav") is None and isinstance(base, dict) and not base_has_holdings:
        legacy_investable = _num(base.get("investable_value"))
        if legacy_investable is not None and base.get("cash_weight") is None:
            values["investable_nav"] = legacy_investable
            sources["investable_nav"] = "base_investable_value_legacy_no_holdings"

    take("research_eligible_nav", eligible_nav, "eligible_nav_argument")
    if values.get("research_eligible_nav") is None:
        take("research_eligible_nav", _explicit_denominator(denominators, "research_eligible_nav"), "explicit_denominators")
    if values.get("research_eligible_nav") is None:
        take("research_eligible_nav", redflags_meta.get("research_eligible_nav"), "redflags_research_eligible_nav")
    if values.get("research_eligible_nav") is None:
        flagged = []
        for assessment in assessments:
            iid = _text(assessment.get("issuer_id"))
            flag = assessment.get("research_eligible")
            if flag is None and iid in base_by_issuer:
                flag = base_by_issuer[iid].get("research_eligible")
            if isinstance(flag, bool):
                flagged.append((iid, flag))
        if flagged:
            values["research_eligible_nav"] = sum(issuer_values.get(iid) or 0.0 for iid, flag in flagged if flag)
            sources["research_eligible_nav"] = "explicit_per_issuer_research_eligible_flags"
    if values.get("research_eligible_nav") is None and base_has_holdings and any(isinstance(h.get("research_eligible"), bool) for h in base_holdings.values() if isinstance(h, dict)):
        values["research_eligible_nav"] = sum(
            (_num(h.get("value_base")) or 0.0)
            for h in base_holdings.values()
            if isinstance(h, dict) and h.get("research_eligible") is True and not (h.get("restricted") or h.get("locked"))
        )
        sources["research_eligible_nav"] = "base_holdings_research_eligible_flags"

    # Asset-class-analysis-eligible NAV: non-operating-company instruments (funds/ETFs/bonds/gold/crypto).
    take("asset_class_analysis_eligible_nav", _explicit_denominator(denominators, "asset_class_analysis_eligible_nav"), "explicit_denominators")
    if values.get("asset_class_analysis_eligible_nav") is None and base_has_holdings:
        has_research_flags = any(isinstance(h.get("research_eligible"), bool) for h in base_holdings.values() if isinstance(h, dict))
        if has_research_flags:
            values["asset_class_analysis_eligible_nav"] = sum(
                (_num(h.get("value_base")) or 0.0)
                for h in base_holdings.values()
                if isinstance(h, dict) and h.get("research_eligible") is False and not (h.get("restricted") or h.get("locked"))
            )
            sources["asset_class_analysis_eligible_nav"] = "base_holdings_non_operating_company_instruments_excluding_restricted"
    if values.get("asset_class_analysis_eligible_nav") is None and values.get("investable_nav") is not None and values.get("operating_company_equity_nav") is not None:
        values["asset_class_analysis_eligible_nav"] = max(0.0, values["investable_nav"] - values["operating_company_equity_nav"])
        sources["asset_class_analysis_eligible_nav"] = "investable_nav_minus_operating_company_equity_nav"

    take("security_optimization_universe", _explicit_denominator(denominators, "security_optimization_universe"), "explicit_denominators")
    if values.get("security_optimization_universe") is None and isinstance(base, dict):
        ids = base.get("investable_asset_ids") or []
        holdings = base.get("holdings") or {}
        if ids and all(aid in holdings for aid in ids):
            values["security_optimization_universe"] = sum(_num((holdings[aid] or {}).get("value_base")) or 0.0 for aid in ids)
            sources["security_optimization_universe"] = "base_investable_asset_ids (operating-company securities only)"
    if values.get("security_optimization_universe") is None and values.get("investable_nav") is not None:
        values["security_optimization_universe"] = values["investable_nav"]
        sources["security_optimization_universe"] = "investable_nav_fallback"

    # Valuation-driven allocation universe: affirmative publishable valuation AND allocation eligibility.
    take("valuation_driven_allocation_universe", _explicit_denominator(denominators, "valuation_driven_allocation_universe"), "explicit_denominators")
    if values.get("valuation_driven_allocation_universe") is None and assessments:
        qualifying = [
            _text(a.get("issuer_id"))
            for a in assessments
            if _publishable_and_allocation_eligible(a)
        ]
        values["valuation_driven_allocation_universe"] = sum(issuer_values.get(iid) or 0.0 for iid in qualifying)
        sources["valuation_driven_allocation_universe"] = "assessments_publishable_and_allocation_eligible"

    raw_relevant = _explicit_denominator(denominators, "relevant_asset_class_nav")
    if isinstance(raw_relevant, dict):
        relevant_by_class = {_text(k): _num(v) for k, v in raw_relevant.items() if _num(v) is not None}
        if relevant_by_class:
            values["relevant_asset_class_nav"] = sum(relevant_by_class.values())
            sources["relevant_asset_class_nav"] = "explicit_denominators_by_asset_class"
    else:
        take("relevant_asset_class_nav", raw_relevant, "explicit_denominators")

    for key in DENOMINATOR_KEYS:
        values.setdefault(key, None)
        sources.setdefault(key, "not_surfaced_in_inputs")

    block = {}
    for key in DENOMINATOR_KEYS:
        entry = {"nav": values[key], "source": sources[key]}
        if key == "relevant_asset_class_nav":
            entry["by_asset_class"] = relevant_by_class
        block[key] = entry

    tolerance = max(0.05, abs(total) * 1e-6) if total is not None else 0.0
    checks: list[dict] = []

    def check(name, left, right):
        if left is None or right is None:
            checks.append({"check": name, "status": "not_surfaced", "difference": None})
            return
        difference = abs(left - right)
        checks.append({"check": name, "status": "pass" if difference <= tolerance else "fail", "difference": round(difference, 4)})

    if total is not None and values.get("investable_nav") is not None and values.get("deployable_cash") is not None and restricted is not None:
        check(
            "investable_nav + deployable_cash + restricted_and_unresolved_capital == total_accounting_nav",
            values["investable_nav"] + values["deployable_cash"] + restricted,
            total,
        )
    check(
        "operating_company_equity_nav + asset_class_analysis_eligible_nav == investable_nav",
        (values.get("operating_company_equity_nav") or 0.0) + (values.get("asset_class_analysis_eligible_nav") or 0.0)
        if values.get("operating_company_equity_nav") is not None and values.get("asset_class_analysis_eligible_nav") is not None
        else None,
        values.get("investable_nav"),
    )
    if values.get("security_optimization_universe") is not None and values.get("operating_company_equity_nav") is not None:
        difference = values["security_optimization_universe"] - values["operating_company_equity_nav"]
        checks.append(
            {
                "check": "security_optimization_universe <= operating_company_equity_nav",
                "status": "pass" if difference <= tolerance else "fail",
                "difference": round(difference, 4),
            }
        )
    if total is not None and values.get("accessible_nav") is not None:
        check("accessible_nav + restricted_and_unresolved_capital == total_accounting_nav", values["accessible_nav"] + (restricted or 0.0), total)
    block["definitions"] = DENOMINATOR_DEFINITIONS
    block["reconciliation"] = {
        "checks": checks,
        "reconciles": all(c["status"] in {"pass", "not_surfaced"} for c in checks),
        "decomposition": {
            "operating_company_equity_nav": values.get("operating_company_equity_nav"),
            "asset_class_analysis_eligible_nav": values.get("asset_class_analysis_eligible_nav"),
            "investable_nav": values.get("investable_nav"),
            "deployable_cash": values.get("deployable_cash"),
            "restricted_and_unresolved_capital": restricted,
            "total_accounting_nav": total,
        },
    }
    return block, dict(values)


def _issuer_values(assessments, base, base_by_issuer, positions_map):
    """De-duplicated issuer NAV amount: base holding value wins over assessment listings
    (they describe the same holdings; the legacy table's double-source sum is not reused here)."""
    values: dict[str, float] = {}
    sources: dict[str, str] = {}
    discrepancies: dict[str, str] = {}
    for assessment in assessments:
        iid = _text(assessment.get("issuer_id"))
        if not iid or iid == "None":
            continue
        listing_value = sum(_num(row.get("market_value_base")) or 0.0 for row in (assessment.get("listings") or []) if isinstance(row, dict))
        has_listings = bool(assessment.get("listings"))
        base_holding = base_by_issuer.get(iid)
        position_rows = positions_map.get(iid) or []
        position_value = sum((_num(r.get("market_value_base")) or _num(r.get("value_base")) or 0.0) for r in position_rows)
        if base_holding and base_holding.get("has_value"):
            values[iid] = float(base_holding["value_base"])
            sources[iid] = "base_holdings"
            if has_listings and listing_value > 0 and abs(listing_value - values[iid]) > 0.01 * max(listing_value, values[iid], 1.0):
                discrepancies[iid] = f"assessment listings sum {listing_value:.2f} differs from base holding value {values[iid]:.2f}; base value used once"
        elif has_listings:
            values[iid] = listing_value
            sources[iid] = "assessment_listings"
        elif position_rows:
            values[iid] = position_value
            sources[iid] = "positions_argument"
        else:
            values[iid] = 0.0
            sources[iid] = "no_value_surfaced"
    return values, sources, discrepancies


def _permission(perm: dict, *actions):
    actions_map = (perm or {}).get("actions") or {}
    for action in actions:
        row = actions_map.get(action) or {}
        if isinstance(row, dict) and row.get("permission"):
            return row.get("permission"), row.get("reason") or ""
    return None, ""


def _funnel_accounting_identification(stages, assessment, identity_rows, issuer_id):
    # 1 accounting identification
    stage = _explicit_stage(assessment, "accounting_identification")
    if stage is None:
        has_instrument = any(r.get("listing_id") or r.get("instrument_id") or r.get("symbol") or r.get("ticker") or r.get("isin") for r in identity_rows)
        if issuer_id and has_instrument:
            stage = _stage("available", "assessment_listings_or_base", "issuer_id and instrument/listing identity surfaced")
        elif issuer_id:
            stage = _stage("partial", "assessment", "issuer_id surfaced but no listing/instrument detail")
        elif has_instrument:
            stage = _stage("partial", "assessment_listings_or_base", "instrument identified but issuer mapping missing")
        else:
            stage = _stage("unavailable", "surfaced_missing", "no issuer_id and no instrument/listing identity surfaced")
    stages["accounting_identification"] = stage


def _funnel_economic_classification(stages, assessment, base_holding):
    # 2 economic classification
    stage = _explicit_stage(assessment, "economic_classification", "classification", "economic_class")
    if stage is None:
        classification = assessment.get("economic_classification") or assessment.get("classification")
        sector = None
        asset_class = None
        ambiguous = False
        if isinstance(classification, dict):
            sector = classification.get("sector")
            asset_class = classification.get("asset_class") or classification.get("classification_asset_class")
            ambiguous = bool(classification.get("ambiguous")) or _norm_status(classification.get("status")) == "unavailable"
        if sector is None:
            sector = assessment.get("sector") or (base_holding or {}).get("sector")
        if asset_class is None:
            asset_class = assessment.get("asset_class") or (base_holding or {}).get("asset_class")
        comp_classification = (_comp(assessment, "competitive_position") or {}).get("classification")
        if sector is None and comp_classification:
            sector = comp_classification
        if ambiguous or _text(sector).lower() == "ambiguous":
            stage = _stage("unavailable", "explicit_ambiguous_classification", "economic classification explicitly ambiguous")
        elif sector and _text(sector).lower() != "unknown" and asset_class:
            stage = _stage("available", "classification_or_base", f"sector={sector!r} asset_class={asset_class!r}")
        elif sector and _text(sector).lower() != "unknown":
            stage = _stage("partial", "classification_or_base", f"sector={sector!r} surfaced without asset_class")
        elif asset_class:
            stage = _stage("partial", "classification_or_base", f"asset_class={asset_class!r} surfaced without sector")
        elif _text(sector).lower() == "unknown":
            stage = _stage("unavailable", "explicit_unknown_classification", "economic classification explicitly Unknown")
        else:
            stage = _stage("unknown", "not_surfaced", "no economic classification (sector/asset_class) surfaced in assessment/base")
    stages["economic_classification"] = stage


def _funnel_issuer_identity(stages, assessment, identity_rows, issuer_id, ticker):
    # 3 issuer identity resolution
    quarantine = identity_quarantine(assessment)
    if quarantine.get("quarantined"):
        # WP0: structured conflicts quarantine position-level reuse; company
        # research may exist, but holding identity is unverified.
        stages["issuer_identity_resolution"] = _stage(
            "unavailable",
            "identity_quarantine",
            f"issuer identity quarantined ({quarantine.get('conflict_code') or 'identity_conflict'}); verify issuer, exchange, currency, class and ADR/ADS ratio against the held listing",
            identity_status="conflict",
            conflict_code=quarantine.get("conflict_code") or "identity_conflict",
        )
        return
    # Explicit unverified identity is surfaced on the row/WP0 summary but
    # does not by itself stage-block here: it is the upstream default for
    # records without validated resolved identities.  Ticker-only
    # cross-venue mappings must be marked upstream as conflicts (handled
    # above) or an explicit unavailable identity stage (honoured below).
    stage = _explicit_stage(assessment, "issuer_identity_resolution", "identity_resolution", "resolved_issuer")
    if stage is None:
        has_name_or_ticker = bool(ticker or assessment.get("issuer_name") or any(r.get("symbol") or r.get("isin") for r in identity_rows))
        if issuer_id and has_name_or_ticker:
            stage = _stage("available", "assessment", "issuer_id resolved with ticker/name/listing identity")
        elif issuer_id:
            stage = _stage("partial", "assessment", "issuer_id surfaced without ticker/name corroboration")
        else:
            stage = _stage("unavailable", "surfaced_missing", "no resolved issuer_id surfaced")
    stages["issuer_identity_resolution"] = stage


def _funnel_market_price(stages, assessment, comp_state, identity_rows):
    # 4 market price availability
    stage = _explicit_stage(assessment, "market_price_availability")
    if stage is None:
        status, comp = comp_state("listing_price")
        priced_rows = [r for r in identity_rows if _num(r.get("market_price")) is not None]
        if comp.get("stale"):
            stage = _stage("partial", "assessment_component", "listing price surfaced but flagged stale")
        elif status:
            if status == "available" and not priced_rows and identity_rows:
                stage = _stage("available", "assessment_component", "components.listing_price.state=available")
            else:
                stage = _stage(status, "assessment_component", f"components.listing_price.state={status}")
        elif priced_rows:
            stage = _stage("available", "listing_rows", "market_price surfaced on a listing/position row")
        elif identity_rows:
            stage = _stage("unavailable", "listing_rows", "listing rows surfaced but every market_price is missing (missing price is not zero)")
        else:
            stage = _stage("unknown", "not_surfaced", "no listing price surfaced in assessment/base/positions")
    stages["market_price_availability"] = stage


def _funnel_historical_market_data(stages, assessment, identity_rows):
    # 5 historical market data coverage (genuinely not in the standard assessment: honest unknown)
    stage = _explicit_stage(assessment, "historical_market_data_coverage", "historical_market_data", "market_history")
    if stage is None:
        history_rows = []
        for row in identity_rows:
            for key in ("price_history", "history", "observations", "price_observations"):
                if isinstance(row.get(key), list):
                    history_rows.append(len(row[key]))
        numeric_obs = _num(assessment.get("historical_observations")) or _num(assessment.get("market_data_observations"))
        if numeric_obs is not None:
            stage = _stage("available" if numeric_obs >= 20 else ("partial" if numeric_obs > 0 else "unavailable"), "explicit_field", f"historical observations={numeric_obs:g} surfaced")
        elif history_rows:
            best = max(history_rows)
            stage = _stage("available" if best >= 20 else "partial", "listing_rows", f"price history rows surfaced (max length {best})")
        else:
            stage = _stage("unknown", "not_surfaced", "historical market data coverage is not surfaced in assessment/base structures; coverage is not claimed")
    stages["historical_market_data_coverage"] = stage


def _funnel_financial_statements(stages, assessment, comp_state, no_company_analysis):
    # 6 financial statement availability (distinct from valuation)
    stage = _explicit_stage(assessment, "financial_statement_availability", "financial_statements_availability")
    if stage is None:
        status, _comp_row = comp_state("financial_performance")
        if status:
            stage = _stage(status, "assessment_component", f"components.financial_performance.state={status} (financial statements/metrics, not valuation)")
        elif assessment.get("financial_position"):
            stage = _stage("available", "explicit_field", "financial_position surfaced on assessment")
        elif no_company_analysis:
            stage = _stage("unavailable", "surfaced_missing", "assessment is insufficient_evidence/no_company_analysis")
        else:
            stage = _stage("unknown", "not_surfaced", "financial statement component not surfaced in assessment")
    stages["financial_statement_availability"] = stage


def _funnel_research_availability(stages, assessment, comp_state, components, no_company_analysis, redflag_item):
    # 7 research availability (a baseline return or a classification alone never counts)
    stage = _explicit_stage(assessment, "research_availability", "company_research_availability")
    if stage is None:
        if no_company_analysis:
            stage = _stage("unavailable", "surfaced_missing", "no company analysis (insufficient_evidence); generic baseline/classification is not company research")
        elif isinstance(redflag_item, dict) and redflag_item:
            assessed = not ((redflag_item.get("assessment") or {}).get("unassessed"))
            overall = (redflag_item.get("coverage") or {}).get("overall")
            if overall == "fully_assessed" or assessed:
                stage = _stage("partial" if overall == "partially_assessed" else "available", "redflag_item", f"red-flag assessment present (coverage overall={overall!r})")
            else:
                stage = _stage("unavailable", "redflag_item", "red-flag item present but issuer unassessed")
        else:
            research_names = ("financial_performance", "management_integrity", "guidance_credibility", "competitive_position", "economic_exposure", "capital_allocation")
            states = [comp_state(name)[0] for name in research_names]
            present = [s for s in states if s]
            available = sum(1 for s in present if s == "available")
            usable = sum(1 for s in present if s in {"available", "partial"})
            if available >= 2:
                stage = _stage("available", "assessment_components", f"{available} research components available")
            elif usable:
                stage = _stage("partial", "assessment_components", f"{usable} research component(s) available/partial")
            elif present:
                stage = _stage("unavailable", "assessment_components", "research components surfaced but all unavailable")
            elif assessment.get("research"):
                stage = _stage("available", "explicit_field", "research block surfaced on assessment")
            elif components:
                stage = _stage("partial", "assessment_components", "assessment components surfaced without usable research components")
            else:
                stage = _stage("unknown", "not_surfaced", "research availability not surfaced in assessment")
    stages["research_availability"] = stage


def _funnel_guidance_availability(stages, assessment, comp_stage, no_company_analysis):
    # 8 guidance availability
    stage = comp_stage("guidance_availability", "guidance_credibility") or _explicit_stage(assessment, "guidance_availability")
    if stage is None:
        management = _comp(assessment, "management_integrity") or {}
        if _num(management.get("guidance_evidence_count")):
            stage = _stage("available", "assessment_component", "guidance evidence count surfaced")
        elif no_company_analysis:
            stage = _stage("unavailable", "surfaced_missing", "no company analysis")
        else:
            stage = _stage("unknown", "not_surfaced", "guidance component not surfaced in assessment")
    stages["guidance_availability"] = stage


def _funnel_management_evidence(stages, assessment, comp_stage, no_company_analysis, redflag_item):
    # 9 management evidence
    stage = comp_stage("management_evidence", "management_integrity") or _explicit_stage(assessment, "management_evidence")
    if stage is None:
        ledger = (redflag_item or {}).get("ledger") if isinstance(redflag_item, dict) else None
        if ledger:
            stage = _stage("available", "redflag_item", "red-flag guidance/management ledger surfaced")
        elif no_company_analysis:
            stage = _stage("unavailable", "surfaced_missing", "no company analysis")
        else:
            stage = _stage("unknown", "not_surfaced", "management evidence component not surfaced in assessment")
    stages["management_evidence"] = stage


def _funnel_red_flag_evidence(stages, assessment, comp_stage, redflag_item):
    # 10 red-flag evidence coverage (missing coverage never implies health)
    stage = comp_stage("red_flag_evidence_coverage", "red_flags") or _explicit_stage(assessment, "red_flag_evidence_coverage")
    if stage is None and isinstance(redflag_item, dict) and redflag_item:
        overall = (redflag_item.get("coverage") or {}).get("overall")
        if (redflag_item.get("assessment") or {}).get("unassessed") or overall == "unassessed":
            stage = _stage("unavailable", "redflag_item", "red-flag issuer unassessed (not healthy)")
        elif overall == "fully_assessed":
            stage = _stage("available", "redflag_item", "red-flag coverage fully_assessed")
        elif overall:
            stage = _stage("partial", "redflag_item", f"red-flag coverage overall={overall!r}")
        else:
            stage = _stage("partial", "redflag_item", "red-flag item surfaced without overall coverage")
    if stage is None:
        stage = _stage("unknown", "not_surfaced", "red-flag evidence coverage not surfaced in assessment/redflags input; missing coverage does not imply health")
    stages["red_flag_evidence_coverage"] = stage


def _funnel_peer_availability(stages, assessment):
    # 11 peer availability (external analyst targets are not peers)
    stage = _explicit_stage(assessment, "peer_availability", "peers")
    if stage is None:
        peers = assessment.get("peers")
        peer_comp = _comp(assessment, "peer_availability") or _comp(assessment, "peers")
        if isinstance(peers, list):
            stage = _stage("available" if peers else "unavailable", "explicit_field", f"peers surfaced ({len(peers)} entries)")
        elif peer_comp:
            stage = _stage(_norm_status(peer_comp.get("state")) or "unknown", "assessment_component", "peer component surfaced")
        elif assessment.get("peer_metrics") or assessment.get("peer_metrics_for_engine"):
            stage = _stage("available", "explicit_field", "peer metrics surfaced")
        else:
            stage = _stage("unknown", "not_surfaced", "peer availability not surfaced (external analyst comparison is not peer evidence)")
    stages["peer_availability"] = stage


def _funnel_dependencies(stages, assessment, comp_stage, no_company_analysis):
    # 12/13 dependency coverage and quantified dependencies
    dep_stage = comp_stage("dependency_coverage", "economic_exposure") or _explicit_stage(assessment, "dependency_coverage")
    if dep_stage is None:
        if assessment.get("dependency_summary"):
            dep_stage = _stage("available", "explicit_field", "dependency_summary surfaced")
        elif no_company_analysis:
            dep_stage = _stage("unavailable", "surfaced_missing", "no company analysis")
        else:
            dep_stage = _stage("unknown", "not_surfaced", "dependency component not surfaced in assessment")
    stages["dependency_coverage"] = dep_stage

    quant_stage = _explicit_stage(assessment, "quantified_dependencies", "quantitative_dependencies")
    if quant_stage is None:
        dep_comp = _comp(assessment, "economic_exposure") or {}
        quantitative = _num(dep_comp.get("quantitative_edges"))
        if quantitative is None and isinstance(assessment.get("dependency_summary"), dict):
            quantitative = _num((assessment["dependency_summary"] or {}).get("compiled_active_quantitative_dependencies"))
        if quantitative is not None:
            quant_stage = _stage(
                "available" if quantitative > 0 else "unavailable",
                "assessment_component",
                f"quantitative dependency edges={quantitative:g} surfaced ({'quantified' if quantitative > 0 else 'assessed but none quantified'})",
            )
        elif dep_stage["evidence"] == "surfaced_missing":
            quant_stage = _stage("unavailable", "surfaced_missing", "no company analysis")
        elif _comp(assessment, "economic_exposure") is not None:
            quant_stage = _stage(dep_stage["status"], "assessment_component", "dependency component surfaced without quantitative edge count")
        else:
            quant_stage = _stage("unknown", "not_surfaced", "quantified dependencies not surfaced in assessment")
    stages["quantified_dependencies"] = quant_stage


def _funnel_publishable_valuation(stages, assessment, comp_state, eligibility, listings, no_company_analysis):
    # 14 publishable valuation (diagnostic != publishable; financials != valuation)
    intrinsic = _comp(assessment, "intrinsic_valuation") or {}
    publication_evidence = assessment.get("publication_evidence") or {}
    publication_publishable = publication_evidence.get("publishable") if isinstance(publication_evidence, dict) else None
    valuation_withheld = bool(
        intrinsic.get("publication_status") == "withheld_authoritative_point_estimate"
        or intrinsic.get("reason") == "diagnostic_valuation_only_not_publishable"
        or eligibility.get("point_estimate_publishable") is False
    )
    if isinstance(publication_publishable, bool):
        # Affirmative publication evidence (WP1/WP5) governs the authoritative point estimate.
        # A listing's price-vs-intrinsic comparison can be withheld separately for currency/ADR
        # reasons without withholding the authoritative valuation itself.
        withheld = bool(
            valuation_withheld
            or publication_evidence.get("withheld") is True
            or publication_publishable is False
        )
    else:
        withheld = bool(valuation_withheld or any(row.get("valuation_comparison_withheld") for row in listings))
    diagnostic_value = intrinsic.get("diagnostic_value_per_share")
    # Diagnostic-only requires an actual diagnostic artefact, not merely "not publishable".
    diagnostic_only = bool(
        diagnostic_value is not None or intrinsic.get("publication_status") == "withheld_authoritative_point_estimate" or intrinsic.get("reason") == "diagnostic_valuation_only_not_publishable"
    )
    explicit_publishable = _explicit_stage(assessment, "publishable_valuation", "point_estimate_publishable")
    intrinsic_status, _ = comp_state("intrinsic_valuation")
    has_base_value = intrinsic.get("base_value_per_share") is not None or assessment.get("base_value_per_share_published") is not None
    quarantine = identity_quarantine(assessment)
    if quarantine.get("quarantined"):
        # WP0: a company-level publishable valuation is not position-level
        # coverage until the held-listing identity is verified.
        stage = _stage(
            "unavailable",
            "identity_quarantine",
            f"issuer identity quarantined ({quarantine.get('conflict_code') or 'identity_conflict'}); publishable valuation not inferred for this position",
            diagnostic_only=bool(diagnostic_only),
            conditional=bool(intrinsic.get("conditional") or eligibility.get("conditional_valuation")),
        )
    elif withheld:
        stage = _stage(
            "unavailable",
            "publication_gate",
            "authoritative valuation withheld/diagnostic-only; not publishable",
            diagnostic_only=True,
            conditional=bool(intrinsic.get("conditional") or eligibility.get("conditional_valuation")),
        )
    elif explicit_publishable is not None and explicit_publishable["status"] in {"available", "unavailable"}:
        if explicit_publishable["status"] == "available" and not has_base_value and intrinsic_status != "available":
            stage = _stage("unavailable", "publication_gate", "explicit publishable flag surfaced but no base value/intrinsic component corroborates it")
        else:
            stage = explicit_publishable
    elif intrinsic_status == "available" and has_base_value:
        stage = _stage("available", "assessment_component", "intrinsic valuation available with a base value and not withheld")
    elif intrinsic_status:
        stage = _stage(intrinsic_status, "assessment_component", f"components.intrinsic_valuation.state={intrinsic_status}")
    elif no_company_analysis:
        stage = _stage("unavailable", "surfaced_missing", "no company analysis")
    else:
        stage = _stage("unknown", "not_surfaced", "publishable valuation not surfaced in assessment eligibility/components")
    stages["publishable_valuation"] = stage
    publishable = stage["status"] == "available"
    if diagnostic_value is not None and publishable:
        diagnostic_only = False
    return diagnostic_only, intrinsic, publishable


def _funnel_expected_return(stages, assessment, no_company_analysis):
    # 15 expected-return availability (company-specific only; baseline stays separate)
    bounded = assessment.get("expected_return_bounded") or {}
    company_specific_return = bool(bounded.get("company_specific") and bounded.get("available", True) and _num(bounded.get("expected_return")) is not None)
    baseline_only_return = False
    stage = _explicit_stage(assessment, "expected_return_availability")
    if bounded:
        if company_specific_return:
            stage = _stage(
                "available",
                "expected_return_bounded",
                f"company-specific bounded expected return={bounded.get('expected_return')!r} basis={bounded.get('basis')!r}",
                company_specific=True,
                basis=bounded.get("basis"),
            )
        elif (
            bounded.get("fallback_applied")
            or _text(bounded.get("basis")).lower() in {"market_baseline_fallback", "market_baseline", "generic_baseline"}
            or (bounded.get("available") and not bounded.get("company_specific"))
        ):
            baseline_only_return = bool(bounded.get("expected_return") is not None)
            stage = _stage(
                "baseline_only" if baseline_only_return else "unavailable",
                "expected_return_bounded",
                "generic market-baseline expected return only; NOT company-specific research",
                company_specific=False,
                basis=bounded.get("basis"),
            )
        elif not bounded.get("available"):
            stage = _stage("unavailable", "expected_return_bounded", f"expected return refused: {bounded.get('reason') or 'unavailable'}", company_specific=False)
        else:
            stage = _stage(
                "baseline_only", "expected_return_bounded", "expected return surfaced without company-specific evidence; treated as baseline-only", company_specific=False, basis=bounded.get("basis")
            )
    elif stage is None:
        scenarios = assessment.get("expected_returns") or {}
        if scenarios.get("status") == "available":
            company_specific_return = True
            stage = _stage("available", "expected_returns", "company expected-return scenarios available")
        elif no_company_analysis:
            stage = _stage("unavailable", "surfaced_missing", "no company analysis", company_specific=False)
        else:
            stage = _stage("unknown", "not_surfaced", "expected-return availability not surfaced in assessment", company_specific=False)
    else:
        company_specific_return = stage["status"] == "available"
        baseline_only_return = stage["status"] == "baseline_only"
    quarantine = identity_quarantine(assessment)
    if quarantine.get("quarantined") and company_specific_return:
        stage = _stage(
            "unavailable",
            "identity_quarantine",
            "issuer identity quarantined; company-specific expected return not inferred at position level",
            company_specific=False,
            basis=bounded.get("basis") if bounded else stage.get("basis"),
        )
        company_specific_return = False
    stages["expected_return_availability"] = stage
    return baseline_only_return, bounded, company_specific_return


def _funnel_allocation_eligibility(stages, assessment, eligibility, perm, publishable):
    # 16 allocation eligibility (valuation coverage != allocation eligibility)
    stage = _explicit_stage(assessment, "allocation_eligibility")
    alloc_permission, alloc_reason = _permission(perm or {}, "valuation_driven_optimization")
    if alloc_permission:
        status = _norm_status(alloc_permission) or "unknown"
        if status == "available" and not publishable:
            stage = _stage(
                "unavailable",
                "permission_gated_by_publication",
                f"valuation-driven permission={alloc_permission} but publishable valuation is not available (WP3 invariant); not counted as allocation-eligible",
                permission=alloc_permission,
            )
        else:
            stage = _stage(status, "permissions", alloc_reason or f"valuation_driven_optimization permission={alloc_permission}", permission=alloc_permission)
    elif stage is None:
        explicit_alloc = eligibility.get("eligible_for_valuation_driven_allocation")
        if explicit_alloc is True:
            if eligibility.get("manual_review_required"):
                stage = _stage("unavailable", "eligibility", "manual review required; automatic valuation-driven allocation eligibility is not granted")
            elif publishable:
                stage = _stage("available", "eligibility", "eligible_for_valuation_driven_allocation with publishable valuation")
            else:
                stage = _stage(
                    "unavailable", "eligibility_gated_by_publication", "eligible_for_valuation_driven_allocation=True but point estimate is not publishable (WP3 invariant violation); not counted"
                )
        elif explicit_alloc is False:
            stage = _stage("unavailable", "eligibility", "eligible_for_valuation_driven_allocation=False")
        elif stages["publishable_valuation"]["status"] == "unavailable":
            stage = _stage("unavailable", "gated_by_publication", "no publishable valuation, so valuation-driven allocation eligibility cannot be granted")
        elif eligibility.get("manual_review_required"):
            stage = _stage("unavailable", "eligibility", "manual review required; automatic allocation eligibility is not granted")
        else:
            stage = _stage("unknown", "not_surfaced", "allocation eligibility not surfaced in permissions/eligibility")
    if stage and stage["status"] in {"available", "partial"} and (not publishable or stages["issuer_identity_resolution"]["status"] == "unavailable"):
        stage = _stage(
            "unavailable",
            "gated_by_publication",
            "allocation eligibility surfaced as eligible/conditional but the valuation is not publishable or issuer identity is unresolved (WP3 invariant); not counted as allocation-eligible",
            permission=stage.get("permission"),
        )
    stages["allocation_eligibility"] = stage


def _funnel_purchase_eligibility(stages, assessment, eligibility, perm, publishable, redflag_item):
    # 17 purchase eligibility
    stage = _explicit_stage(assessment, "purchase_eligibility")
    purchase_permission, purchase_reason = _permission(perm or {}, "increase_existing_position", "open_new_position")
    redflag_purchase = (_comp(assessment, "red_flags") or {}).get("purchase_eligibility")
    if not redflag_purchase and isinstance(redflag_item, dict):
        redflag_purchase = (redflag_item.get("assessment") or {}).get("purchase_eligibility")
    if purchase_permission:
        stage = _stage(_norm_status(purchase_permission) or "unknown", "permissions", purchase_reason or f"increase/open permission={purchase_permission}", permission=purchase_permission)
    elif stage is None:
        if eligibility.get("manual_review_required") and redflag_purchase:
            stage = _stage("unavailable", "eligibility", "manual review required before adding capital (red-flag purchase eligibility alone does not override manual review)")
        elif redflag_purchase:
            stage = _stage(_norm_status(redflag_purchase) or "unknown", "redflag_purchase_eligibility", f"red-flag purchase_eligibility={redflag_purchase!r}")
        elif eligibility.get("manual_review_required"):
            stage = _stage("unavailable", "eligibility", "manual review required before adding capital")
        elif stages["publishable_valuation"]["status"] == "unavailable":
            stage = _stage("unavailable", "gated_by_publication", "no publishable valuation, so automatic purchase eligibility is not granted")
        else:
            stage = _stage("unknown", "not_surfaced", "purchase eligibility not surfaced in permissions/red-flag/eligibility")
    if stage and stage["status"] in {"available", "partial"} and (not publishable or stages["issuer_identity_resolution"]["status"] == "unavailable"):
        stage = _stage(
            "unavailable",
            "gated_by_publication",
            "purchase eligibility surfaced as eligible/conditional but no valuation is publishable or issuer identity is unresolved; automatic purchase eligibility is not granted",
            permission=stage.get("permission"),
        )
    stages["purchase_eligibility"] = stage
    return redflag_purchase


def _funnel_redflag_flags(stages, assessment, base_holding, eligibility, intrinsic, perm, redflag_item, redflag_purchase):
    # flags used by root causes / readiness
    redflag_comp = _comp(assessment, "red_flags") or {}
    findings = []
    if isinstance(redflag_item, dict):
        findings = redflag_item.get("findings") or []
    critical_red_flags = _text(redflag_comp.get("highest_severity")).lower() in {"critical", "high", "serious"}
    critical_red_flags = critical_red_flags or any(_text(f.get("status") or f.get("severity")).lower() in {"critical", "serious", "high"} for f in findings if isinstance(f, dict))
    critical_red_flags = critical_red_flags or bool(redflag_comp.get("serious_governance_findings"))
    unresolved_claims: list = []
    for source in (
        intrinsic.get("unresolved_claims"),
        assessment.get("unresolved_claims"),
        (assessment.get("valuation") or {}).get("unresolved_claims") if isinstance(assessment.get("valuation"), dict) else None,
    ):
        if isinstance(source, list):
            unresolved_claims.extend(source)
    research_eligible_explicit = assessment.get("research_eligible")
    if not isinstance(research_eligible_explicit, bool):
        candidate = (base_holding or {}).get("research_eligible")
        if isinstance(candidate, bool):
            research_eligible_explicit = candidate
        elif isinstance(redflag_item, dict) and isinstance(redflag_item.get("research_eligible"), bool):
            research_eligible_explicit = redflag_item["research_eligible"]
        else:
            research_eligible_explicit = None
    manual_review = bool(
        eligibility.get("manual_review_required")
        or _text(redflag_purchase).lower() == "manual_review"
        or (_permission(perm or {}, "mandatory_manual_review")[0] in {"requires_manual_review", "blocked"})
    )
    return critical_red_flags, manual_review, research_eligible_explicit, unresolved_claims


def _funnel_remaining_limitations(stages, assessment, base_holding, components, discrepancy, perm, redflag_item):
    # 18 remaining limitations (documented, never an invented "none")
    explicit_limitations = assessment.get("remaining_limitations") or assessment.get("limitations")
    limitations: list[str] = []
    if isinstance(explicit_limitations, list):
        limitations.extend(_text(item) for item in explicit_limitations if _text(item))
    signal_text = _signals(assessment, redflag_item, perm, base_holding)
    for stage_name, entry in stages.items():
        if entry["status"] in {"unavailable", "baseline_only"}:
            limitations.append(f"{stage_name}: {entry.get('detail', entry['status'])}")
        elif entry["status"] == "partial":
            limitations.append(f"{stage_name}: partial — {entry.get('detail', '')}".strip())
    for comp_name, comp in components.items():
        if isinstance(comp, dict) and comp.get("reason") and comp.get("state") in {"unavailable", "partial"}:
            limitations.append(f"components.{comp_name}: {comp.get('reason')}")
    if discrepancy:
        limitations.append(discrepancy)
    limitations = list(dict.fromkeys(limitations))
    if isinstance(explicit_limitations, list) and "remaining_limitations" in assessment:
        remaining_status = "available" if not limitations else "partial"
        remaining_evidence = "explicit_field"
    elif isinstance(explicit_limitations, list) and limitations:
        remaining_status = "partial"
        remaining_evidence = "explicit_field"
    elif limitations:
        remaining_status = "partial"
        remaining_evidence = "inferred_from_surfaced_components"
    else:
        remaining_status = "unknown"
        remaining_evidence = "not_surfaced"
    stages["remaining_limitations"] = _stage(
        remaining_status, remaining_evidence, "remaining limitations are listed in remaining_limitations; absence of a surfaced list is unknown, not a claim of none", limitations=limitations
    )
    return limitations, signal_text


def _funnel_root_cause_candidates(stages, assessment, critical_red_flags, flags, identity_rows, signal_text, unresolved_claims):
    # root-cause candidates from surfaced evidence only
    candidates: list[str] = []

    def add_candidate(category):
        if category not in candidates:
            candidates.append(category)

    econ_validation_failure = _has(
        signal_text, "economic_validation_failure", "economic validation failed", "material_validation_failure", "material validation failure", "economic validation failure"
    )
    if not econ_validation_failure:
        econ_blocks = []
        for container in (assessment.get("forecast"), assessment):
            if isinstance(container, dict) and isinstance(container.get("economic_validation"), dict):
                econ_blocks.append(container["economic_validation"])
        econ_validation_failure = any(block.get("material_validation_failures") for block in econ_blocks) or any(
            _text(flag).startswith("economic_validation:") for flag in (flags if isinstance(flags, list) else [])
        )
    outcome = _text(assessment.get("research_outcome")).casefold()
    for category, condition in (
        ("identity_conflict", bool(identity_quarantine(assessment).get("quarantined")) or outcome == "identity_conflict"),
        ("statement_acquisition_only", outcome == "statements_only"),
        ("valuation_inputs_missing", outcome == "refused"),
        ("publication_evidence_required", outcome == "diagnostic" or _text((assessment.get("publication_evidence") or {}).get("status")).casefold() == "withheld"),
        ("allocation_eligibility_blocked", outcome == "published"),
    ):
        if condition:
            add_candidate(category)
    # Ordered (category, condition) checks; candidate insertion order is observable downstream.
    # Financial/management causes require surfaced evidence (a phrase), never a bare absent analysis.
    checks = (
        (
            "missing_instrument_identity",
            lambda: stages["accounting_identification"]["status"] == "unavailable"
            or _has(signal_text, "missing_instrument_identity", "missing instrument identity", "no instrument identity", "unidentified instrument"),
        ),
        (
            "missing_issuer_mapping",
            lambda: stages["issuer_identity_resolution"]["status"] == "unavailable"
            or _has(signal_text, "missing_issuer_mapping", "missing issuer mapping", "unresolved issuer", "issuer mapping missing", "no issuer mapping"),
        ),
        (
            "ambiguous_economic_classification",
            lambda: (
                stages["economic_classification"]["status"] == "unavailable"
                and stages["economic_classification"]["evidence"] in {"explicit_ambiguous_classification", "explicit_unknown_classification", "explicit_field"}
            )
            or _has(signal_text, "ambiguous_economic_classification", "ambiguous classification", "classification ambiguous"),
        ),
        ("research_budget", lambda: _has(signal_text, "research_budget", "budget_exhausted", "budget exhausted", "research budget exhausted", "insufficient research budget", "budget cap exhausted")),
        (
            "unavailable_external_provider",
            lambda: _has(
                signal_text,
                "unavailable_external_provider",
                "external provider unavailable",
                "provider unavailable",
                "provider rate limit",
                "rate_limit",
                "rate limit",
                "quota exceeded",
                "429",
                "external_provider",
                "provider_error",
            ),
        ),
        (
            "stale_data",
            lambda: _has(signal_text, "stale_data", "stale price", "stale data", "price stale", "data stale")
            or assessment.get("stale") is True
            or any(r.get("stale") for r in identity_rows),
        ),
        ("material_red_flags", lambda: critical_red_flags or _has(signal_text, "material red flag", "critical red flag", "material_red_flags")),
        ("unresolved_claims", lambda: unresolved_claims or _has(signal_text, "unresolved_claim", "unresolved claim")),
        ("economic_validation_failure", lambda: econ_validation_failure),
        (
            "unsupported_specialized_methodology",
            lambda: _has(
                signal_text,
                "unsupported_specialized_methodology",
                "specialized methodology",
                "specialized_methodology",
                "unsupported methodology",
                "pending specialized",
                "specialized assumption acquisition",
            ),
        ),
        (
            "missing_company_research",
            lambda: _has(
                signal_text,
                "missing_company_research",
                "no current company analysis",
                "no company analysis",
                "no current company research",
                "missing company analysis",
                "research not available",
                "deferred_offline",
                "deferred_cached_only",
                "point_in_time_refused",
                "incompatible_schema",
                "legacy_schema",
            ),
        ),
        ("missing_filing", lambda: _has(signal_text, "missing_filing", "missing filing", "no filing", "filing unavailable", "filing missing", "unavailable filing")),
        (
            "missing_financial_observation",
            lambda: _has(
                signal_text,
                "missing_financial_observation",
                "missing financial observation",
                "no financial observation",
                "financial observation missing",
                "missing financial data",
                "no financial data",
                "no financial statements",
                "financial statements unavailable",
                "financial statements missing",
                "missing financial statements",
            ),
        ),
        (
            "insufficient_management_evidence",
            lambda: _has(
                signal_text,
                "insufficient_management_evidence",
                "no management evidence",
                "management evidence missing",
                "management evidence unavailable",
                "insufficient management evidence",
            ),
        ),
    )
    for category, check in checks:
        if check():
            add_candidate(category)
    return add_candidate, candidates


def _funnel_assemble_row(
    stages, add_candidate, assessment, base_listings, baseline_only_return, bounded, candidates, company_specific_return, critical_red_flags, diagnostic_only, issuer_id, limitations,
    listings, manual_review, no_company_analysis, publishable, research_eligible_explicit, signal_text, ticker, unresolved_claims, value, value_source,
):
    research_covered = stages["research_availability"]["status"] in {"available", "partial"}
    missing_core = (not research_covered) or (not publishable) or (not company_specific_return)
    blocked = stages["allocation_eligibility"]["status"] == "unavailable" or stages["purchase_eligibility"]["status"] == "unavailable"
    # Surfaced identity/classification failures are unresolved even if downstream flags claim
    # eligibility: an instrument without a resolved issuer cannot safely reuse issuer research.
    identity_blocked = (
        stages["accounting_identification"]["status"] == "unavailable"
        or stages["issuer_identity_resolution"]["status"] == "unavailable"
        or stages["economic_classification"]["status"] == "unavailable"
    )
    excluded_from_research = research_eligible_explicit is False
    unresolved = bool((missing_core or blocked or identity_blocked) and not excluded_from_research)

    material_primary_eligible = (
        "material_red_flags" in candidates and publishable and (stages["purchase_eligibility"]["status"] == "unavailable" or stages["allocation_eligibility"]["status"] == "unavailable")
    )
    priority = [
        "identity_conflict",
        "missing_instrument_identity",
        "missing_issuer_mapping",
        "ambiguous_economic_classification",
        "statement_acquisition_only",
        "research_budget",
        "unavailable_external_provider",
        "stale_data",
        "missing_company_research",
    ]
    if material_primary_eligible:
        priority.append("material_red_flags")
    priority.extend(
        [
            "unresolved_claims",
            "economic_validation_failure",
            "unsupported_specialized_methodology",
            "missing_filing",
            "missing_financial_observation",
            "valuation_inputs_missing",
            "insufficient_management_evidence",
            "publication_evidence_required",
            "allocation_eligibility_blocked",
            "material_red_flags",
        ]
    )
    primary_root_cause = None
    if unresolved:
        for category in priority:
            if category in candidates:
                # unresolved_claims only primary when it actually withholds publication
                if category == "unresolved_claims" and publishable:
                    continue
                primary_root_cause = category
                break
        if primary_root_cause is None:
            primary_root_cause = UNSPECIFIED_ROOT_CAUSE
            add_candidate(UNSPECIFIED_ROOT_CAUSE)

    # Milestone 7.5 WP2: securities that do not require company fundamental analysis are outside
    # the company-research funnel. Mark research-dependent stages explicitly not_applicable so
    # they are never reported as failed/missing company research.
    if research_eligible_explicit is False:
        for name in _RESEARCH_DEPENDENT_STAGES:
            stages[name] = _stage(
                "not_applicable",
                "research_inapplicable",
                "company research not applicable: non-operating-company asset (fund/ETF/ETC/cash/crypto/restricted) excluded from the company-research denominator",
            )

    stage_statuses = {name: stages[name]["status"] for name in FUNNEL_STAGES}
    covered_stages = [name for name in FUNNEL_STAGES if stage_statuses[name] in {"available", "partial"}]
    gap_stages = [name for name in FUNNEL_STAGES if stage_statuses[name] not in {"available", "partial", "not_applicable"}]

    # WP0 typed outcome fields propagated verbatim (no prose inference):
    # research outcome, achieved/target depth, publication calculation
    # status and identity quarantine drive the counts+NAV stage summary.
    _quarantine = identity_quarantine(assessment)
    _stored_outcome = _text(assessment.get("research_outcome")).casefold()
    _research_outcome = _stored_outcome if _stored_outcome in OUTCOMES else assessment_outcome(assessment).get("outcome")
    _publication = assessment.get("publication_evidence") if isinstance(assessment.get("publication_evidence"), dict) else {}
    _calculation_status = _publication.get("calculation_status") or (
        "published_point" if publishable else ("diagnostic_calculation" if diagnostic_only else "no_calculation")
    )
    if _quarantine.get("quarantined") and _calculation_status == "published_point":
        # Company-level point may exist, but position-level coverage is
        # quarantined: never counted as published at position level.
        _calculation_status = "diagnostic_calculation" if diagnostic_only else "no_calculation"
        _intrinsic_row = _comp(assessment, "intrinsic_valuation") or {}
        if _intrinsic_row.get("base_value_per_share") is not None or _intrinsic_row.get("diagnostic_value_per_share") is not None:
            _calculation_status = "diagnostic_calculation"

    row = {
        "issuer_id": issuer_id,
        "ticker": ticker,
        "issuer_name": assessment.get("issuer_name"),
        "analysis_ticker": assessment.get("analysis_ticker"),
        "value_base": round(float(value), 2) if value is not None else None,
        "market_value_base": round(float(value), 2) if value is not None else None,
        "value_source": value_source,
        "stages": stage_statuses,
        "stage_details": {name: stages[name] for name in FUNNEL_STAGES},
        "funnel": stage_statuses,
        "remaining_limitations": limitations,
        "limitations": limitations,
        "unresolved": unresolved,
        "is_unresolved": unresolved,
        "excluded_from_research_denominator": excluded_from_research,
        "research_eligible": research_eligible_explicit,
        "primary_root_cause": primary_root_cause,
        "root_cause": primary_root_cause,
        "root_cause_candidates": list(candidates),
        "capability_gaps": gap_stages,
        "covered_stages": covered_stages,
        "company_specific_research": bool(research_covered and not no_company_analysis),
        "company_specific_expected_return": bool(company_specific_return),
        "baseline_only_expected_return": bool(
            baseline_only_return or (bounded.get("expected_return") is not None and not company_specific_return and stages["expected_return_availability"]["status"] == "baseline_only")
        ),
        "expected_return_basis": bounded.get("basis") if bounded else stages["expected_return_availability"].get("basis"),
        "expected_return_company_specific": bool(company_specific_return),
        "publishable_valuation": bool(publishable),
        "diagnostic_only_valuation": bool(diagnostic_only and not publishable),
        "research_outcome": _research_outcome,
        "target_depth": assessment.get("target_depth"),
        "achieved_depth": assessment.get("achieved_depth"),
        "coverage_status": assessment.get("coverage_status"),
        "coverage_action": assessment.get("coverage_action"),
        "identity_status": _quarantine.get("identity_status") or assessment.get("identity_status"),
        "identity_quarantined": bool(_quarantine.get("quarantined") or assessment.get("identity_quarantined") is True),
        "identity_unverified": bool(_quarantine.get("unverified") or assessment.get("identity_unverified") is True),
        "identity_conflict_code": _quarantine.get("conflict_code"),
        "publication_status": _publication.get("status"),
        "publication_reason": _publication.get("reason"),
        "publication_typed_reasons": list(_publication.get("typed_reasons") or []),
        "calculation_status": _calculation_status,
        "bounded_range": _publication.get("bounded_range"),
        "bounded_range_supported": bool(_publication.get("bounded_range_supported")),
        "decision_ready": bool(publishable and stage_statuses.get("allocation_eligibility") == "available"),
        "manual_review_required": manual_review,
        "critical_red_flags": bool(critical_red_flags),
        "unresolved_claims": unresolved_claims,
        "no_company_analysis": bool(no_company_analysis),
        "listings": listings or base_listings,
        "signal_excerpt": signal_text[:400],
    }
    return row


def _funnel_row(assessment, *, value, value_source, base_holding, redflag_item, perm, position_rows, discrepancy):
    raw_issuer_id = assessment.get("issuer_id")
    issuer_id = _text(raw_issuer_id) if raw_issuer_id else None
    if issuer_id == "None":
        issuer_id = None
    ticker = assessment.get("ticker") or assessment.get("analysis_ticker")
    listings = [r for r in (assessment.get("listings") or []) if isinstance(r, dict)]
    base_listings = [r for r in ((base_holding or {}).get("listings") or []) if isinstance(r, dict)]
    identity_rows = listings or base_listings or list(position_rows or [])
    components = assessment.get("components") or {}
    eligibility = assessment.get("eligibility") or {}
    flags = eligibility.get("flags") or []
    no_company_analysis = bool(
        assessment.get("status") == "insufficient_evidence" or "no_company_analysis" in flags or (assessment.get("reason") and _text(assessment.get("status")).lower() == "insufficient_evidence")
    )
    stages: dict[str, dict] = {}

    def comp_state(name):
        comp = _comp(assessment, name)
        if comp is None:
            return None, {}
        return _norm_status(comp.get("state")), comp

    def comp_stage(stage_name, comp_name, *extra_names):
        explicit = _explicit_stage(assessment, stage_name, *extra_names)
        if explicit:
            return explicit
        status, _comp_row = comp_state(comp_name)
        if status:
            return _stage(status, "assessment_component", f"components.{comp_name}.state={status}")
        return None

    _funnel_accounting_identification(stages, assessment, identity_rows, issuer_id)
    _funnel_economic_classification(stages, assessment, base_holding)
    _funnel_issuer_identity(stages, assessment, identity_rows, issuer_id, ticker)
    _funnel_market_price(stages, assessment, comp_state, identity_rows)
    _funnel_historical_market_data(stages, assessment, identity_rows)
    _funnel_financial_statements(stages, assessment, comp_state, no_company_analysis)
    _funnel_research_availability(stages, assessment, comp_state, components, no_company_analysis, redflag_item)
    _funnel_guidance_availability(stages, assessment, comp_stage, no_company_analysis)
    _funnel_management_evidence(stages, assessment, comp_stage, no_company_analysis, redflag_item)
    _funnel_red_flag_evidence(stages, assessment, comp_stage, redflag_item)
    _funnel_peer_availability(stages, assessment)
    _funnel_dependencies(stages, assessment, comp_stage, no_company_analysis)
    diagnostic_only, intrinsic, publishable = _funnel_publishable_valuation(stages, assessment, comp_state, eligibility, listings, no_company_analysis)
    baseline_only_return, bounded, company_specific_return = _funnel_expected_return(stages, assessment, no_company_analysis)
    _funnel_allocation_eligibility(stages, assessment, eligibility, perm, publishable)
    redflag_purchase = _funnel_purchase_eligibility(stages, assessment, eligibility, perm, publishable, redflag_item)
    critical_red_flags, manual_review, research_eligible_explicit, unresolved_claims = _funnel_redflag_flags(
        stages, assessment, base_holding, eligibility, intrinsic, perm, redflag_item, redflag_purchase,
    )
    limitations, signal_text = _funnel_remaining_limitations(stages, assessment, base_holding, components, discrepancy, perm, redflag_item)
    add_candidate, candidates = _funnel_root_cause_candidates(stages, assessment, critical_red_flags, flags, identity_rows, signal_text, unresolved_claims)
    row = _funnel_assemble_row(
        stages, add_candidate, assessment, base_listings, baseline_only_return, bounded, candidates, company_specific_return, critical_red_flags, diagnostic_only, issuer_id,
        limitations, listings, manual_review, no_company_analysis, publishable, research_eligible_explicit, signal_text, ticker, unresolved_claims, value, value_source,
    )
    return row


def _impact(rows, denominators_flat):
    """NAV impact of a row subset on publishable / expected / allocation / purchase."""

    def subset(predicate):
        chosen = [r for r in rows if predicate(r)]
        nav_amount = sum(r.get("value_base") or 0.0 for r in chosen)
        by_denominator = {key: _frac(nav_amount, denominators_flat.get(key)) for key in DENOMINATOR_KEYS}
        return {
            "issuers": len(chosen),
            "issuer_ids": [r.get("issuer_id") for r in chosen],
            "nav": round(nav_amount, 2),
            "nav_fraction": _frac(nav_amount, denominators_flat.get("total_accounting_nav")),
            "by_denominator": by_denominator,
        }

    return {
        "publishable_valuation": subset(lambda r: r["stages"]["publishable_valuation"] != "available"),
        "expected_return": subset(lambda r: r["stages"]["expected_return_availability"] != "available"),
        "allocation_eligibility": subset(lambda r: r["stages"]["allocation_eligibility"] == "unavailable"),
        "purchase_eligibility": subset(lambda r: r["stages"]["purchase_eligibility"] == "unavailable"),
    }


def _root_cause_table(per_issuer_rows, denominators_flat, *, primary: bool):
    total_issuers = len(per_issuer_rows)
    unresolved_rows = [r for r in per_issuer_rows if r.get("unresolved")]
    table = []
    for category in ALL_ROOT_CAUSES:
        chosen = [r for r in unresolved_rows if r.get("primary_root_cause") == category] if primary else [r for r in unresolved_rows if category in (r.get("root_cause_candidates") or [])]
        nav_amount = sum(r.get("value_base") or 0.0 for r in chosen)
        table.append(
            {
                "category": category,
                "root_cause": category,
                "issuers": len(chosen),
                "issuer_ids": [r.get("issuer_id") for r in chosen],
                "issuers_fraction": round(len(chosen) / total_issuers, 4) if total_issuers else None,
                "unresolved_fraction": round(len(chosen) / len(unresolved_rows), 4) if unresolved_rows else None,
                "nav": round(nav_amount, 2),
                "nav_fraction": _frac(nav_amount, denominators_flat.get("total_accounting_nav")),
                "nav_fraction_of_total_accounting_nav": _frac(nav_amount, denominators_flat.get("total_accounting_nav")),
                "nav_fraction_of_research_eligible_nav": _frac(nav_amount, denominators_flat.get("research_eligible_nav")),
                "nav_fraction_of_operating_company_equity_nav": _frac(nav_amount, denominators_flat.get("operating_company_equity_nav")),
                "by_denominator": {key: _frac(nav_amount, denominators_flat.get(key)) for key in DENOMINATOR_KEYS},
                "impact": _impact(chosen, denominators_flat),
                "counting_basis": "primary_root_cause_one_per_unresolved_holding" if primary else "capability_gap_candidates_may_double_count",
            }
        )
    return table


def _readiness(per_issuer_rows, stage_summaries, supplied_readiness):
    def summary(stage):
        return stage_summaries.get(stage) or {}

    def status_from(stage, *, available_only=False):
        entry = summary(stage)
        counts = entry.get("counts_by_status") or {}
        total = entry.get("issuers_total") or 0
        not_applicable = counts.get("not_applicable", 0)
        applicable_total = max(0, total - not_applicable)
        if not applicable_total:
            return "unknown", "no applicable assessed issuers surfaced"
        total = applicable_total
        available = counts.get("available", 0)
        partial = counts.get("partial", 0)
        unavailable = counts.get("unavailable", 0) + counts.get("baseline_only", 0)
        if available_only:
            if available == total:
                return "eligible", f"all {total} issuers available for {stage}"
            if available:
                return "conditional", f"{available}/{total} issuers available for {stage}"
            if unavailable:
                return "ineligible", f"no issuer available for {stage}; {unavailable} surfaced unavailable/baseline-only"
            return "unknown", f"{stage} not surfaced"
        if available == total:
            return "eligible", f"all {total} issuers available for {stage}"
        if available + partial:
            return "conditional", f"{available + partial}/{total} issuers available/partial for {stage}"
        if unavailable:
            return "ineligible", f"no issuer available for {stage}; {unavailable} surfaced unavailable"
        return "unknown", f"{stage} not surfaced"

    def entry(status, reasons, evidence):
        if isinstance(reasons, str):
            reasons = [reasons]
        return {
            "status": status,
            "eligible": status == "eligible",
            "conditional": status == "conditional",
            "ineligible": status == "ineligible",
            "eligible_with_conditions": status == "conditional",
            "eligible_for_decision_use": status == "eligible",
            "blocking_reasons": list(reasons) if status in {"ineligible", "unknown"} else [],
            "conditions": list(reasons) if status == "conditional" else [],
            "reasons": list(reasons),
            "evidence": evidence,
        }

    results: dict[str, dict] = {}
    status, reason = status_from("accounting_identification")
    results["accounting"] = entry(status, reason, {"stage": "accounting_identification", "counts": summary("accounting_identification").get("counts_by_status")})

    status, reason = status_from("historical_market_data_coverage")
    results["historical_performance"] = entry(status, reason, {"stage": "historical_market_data_coverage", "counts": summary("historical_market_data_coverage").get("counts_by_status")})

    price_status, price_reason = status_from("market_price_availability")
    hist_status, _ = status_from("historical_market_data_coverage")
    if price_status == "eligible" and hist_status == "eligible":
        results["market_risk"] = entry("eligible", "market prices and historical market data available for all assessed issuers", {"market_price": price_reason})
    elif price_status in {"eligible", "conditional"}:
        results["market_risk"] = entry("conditional", f"price-based market risk available ({price_reason}); historical/covariance basis is {hist_status}", {"market_price": price_reason})
    else:
        results["market_risk"] = entry(price_status, price_reason, {"market_price": price_reason})

    covariance_status, covariance_reason = status_from("historical_market_data_coverage")
    if covariance_status == "eligible" and price_status != "eligible":
        covariance_status = "conditional"
        covariance_reason = "historical data available but market prices are not available for all issuers"
    results["covariance_based_analysis"] = entry(covariance_status, covariance_reason, {"stage": "historical_market_data_coverage"})

    accounting_status = results["accounting"]["status"]
    economic_status, economic_reason = status_from("economic_classification")
    if accounting_status == "eligible" and economic_status == "eligible" and price_status == "eligible":
        macro_status = "eligible" if covariance_status == "eligible" else "conditional"
        macro_reason = "accounting, classification and prices available for all issuers" + (
            "; covariance basis eligible" if macro_status == "eligible" else f"; covariance basis is {covariance_status}"
        )
    elif accounting_status in {"eligible", "conditional"} and price_status in {"eligible", "conditional"}:
        macro_status, macro_reason = "conditional", "strategic (asset-class) allocation weights can be derived from accounting/classification, but risk basis is not fully eligible"
    elif price_status == "ineligible" or accounting_status == "ineligible":
        macro_status, macro_reason = "ineligible", "accounting or market-price basis unavailable"
    else:
        macro_status, macro_reason = "unknown", "strategic allocation basis not surfaced"
    results["strategic_asset_allocation"] = entry(macro_status, macro_reason, {"accounting": accounting_status, "economic_classification": economic_reason, "market_price": price_reason})

    financial_status, financial_reason = status_from("financial_statement_availability")
    dependency_status, dependency_reason = status_from("dependency_coverage")
    quantified_status, quantified_reason = status_from("quantified_dependencies")
    publishable_status, publishable_reason = status_from("publishable_valuation", available_only=True)
    if financial_status == "eligible" and dependency_status in {"eligible", "conditional"} and quantified_status != "ineligible":
        fundamental_status = "eligible" if publishable_status == "eligible" else "conditional"
        fundamental_reason = "financial statements and dependencies available" + (
            "; publishable valuations available"
            if fundamental_status == "eligible"
            else f"; publishable valuation basis is {publishable_status} (scenario transmission without authoritative valuation)"
        )
    elif financial_status in {"eligible", "conditional"} and dependency_status in {"eligible", "conditional"}:
        fundamental_status, fundamental_reason = "conditional", f"partial fundamental basis: {financial_reason}; {dependency_reason}"
    elif financial_status == "ineligible":
        fundamental_status, fundamental_reason = "ineligible", financial_reason
    elif financial_status == "unknown" and dependency_status == "unknown":
        fundamental_status, fundamental_reason = "unknown", "fundamental scenario basis not surfaced"
    else:
        fundamental_status, fundamental_reason = "conditional", f"{financial_reason}; {dependency_reason}"
    results["fundamental_scenario_analysis"] = entry(
        fundamental_status, fundamental_reason, {"financial_statements": financial_reason, "dependencies": dependency_reason, "quantified": quantified_reason}
    )

    # Supervised security-level optimization may run (labelled) on baseline returns;
    # valuation-driven optimization may not.
    expected_status, expected_reason = status_from("expected_return_availability", available_only=True)
    if price_status == "eligible" and accounting_status == "eligible":
        security_status = "eligible" if expected_status == "eligible" else "conditional"
        security_reason = "supervised security-level optimization basis available" + (
            " with company-specific returns" if security_status == "eligible" else f"; expected-return basis is {expected_status} (generic baseline remains labelled, not company research)"
        )
    elif price_status in {"conditional", "eligible"} and accounting_status in {"conditional", "eligible"}:
        security_status, security_reason = "conditional", "partial price/accounting basis for supervised security-level optimization"
    elif price_status == "ineligible":
        security_status, security_reason = "ineligible", price_reason
    else:
        security_status, security_reason = price_status, price_reason
    results["security_level_optimization"] = entry(security_status, security_reason, {"market_price": price_reason, "expected_return": expected_reason})

    qualifying = [
        r
        for r in per_issuer_rows
        if r["stages"]["publishable_valuation"] == "available"
        and r["stages"]["expected_return_availability"] == "available"
        and r["stages"]["allocation_eligibility"] in {"available", "partial"}
        and not r.get("excluded_from_research_denominator")
    ]
    if per_issuer_rows and len(qualifying) == len([r for r in per_issuer_rows if not r.get("excluded_from_research_denominator")]) and qualifying:
        valuation_status, valuation_reason = "eligible", "all research-denominator issuers have publishable valuation, company-specific return and allocation eligibility"
    elif qualifying:
        valuation_status, valuation_reason = "conditional", f"{len(qualifying)}/{len(per_issuer_rows)} issuers qualify for valuation-driven optimization; the remainder do not"
    elif publishable_status == "unknown" and expected_status == "unknown":
        valuation_status, valuation_reason = "unknown", "valuation-driven basis not surfaced"
    else:
        valuation_status, valuation_reason = "ineligible", "no issuer has publishable valuation + company-specific expected return + allocation eligibility together"
    results["valuation_driven_optimization"] = entry(valuation_status, valuation_reason, {"qualifying_issuers": len(qualifying), "publishable": publishable_reason, "expected_return": expected_reason})

    if price_status == "eligible" and accounting_status == "eligible":
        transaction_status, transaction_reason = (
            "eligible",
            "transaction implementation can be simulated from accounting holdings and listing prices (simulation only; purchase restrictions still apply per issuer)",
        )
    elif price_status in {"eligible", "conditional"} and accounting_status in {"eligible", "conditional"}:
        transaction_status, transaction_reason = "conditional", "partial price/accounting basis for transaction simulation"
    elif price_status == "ineligible":
        transaction_status, transaction_reason = "ineligible", price_reason
    else:
        transaction_status, transaction_reason = price_status, price_reason
    results["transaction_implementation_simulation"] = entry(transaction_status, transaction_reason, {"market_price": price_reason, "accounting": results["accounting"]["reasons"]})

    manual_rows = [r for r in per_issuer_rows if r.get("manual_review_required") or r.get("unresolved")]
    if manual_rows:
        manual_status, manual_reason = "eligible", f"manual-review-only analysis is available for {len(manual_rows)} holding(s) requiring manual review / unresolved"
    elif per_issuer_rows:
        manual_status, manual_reason = "conditional", "no holding currently requires manual-review-only analysis; the manual-review path remains available"
    else:
        manual_status, manual_reason = "unknown", "no assessed holdings surfaced"
    results["manual_review_only_analysis"] = entry(manual_status, manual_reason, {"manual_review_or_unresolved_issuers": len(manual_rows)})

    # Supplied readiness (e.g. readiness.assess_allocation_readiness) overrides mapped keys,
    # with its provenance recorded rather than silently blended.
    if isinstance(supplied_readiness, dict):
        statuses = supplied_readiness.get("statuses") or supplied_readiness.get("summary") or {}
        mapping = {
            "historical_performance_analysis": "historical_performance",
            "historical_performance": "historical_performance",
            "portfolio_risk_analysis": "market_risk",
            "market_risk": "market_risk",
            "covariance_based_allocation": "covariance_based_analysis",
            "covariance_based_analysis": "covariance_based_analysis",
            "fundamental_scenario_analysis": "fundamental_scenario_analysis",
            "strategic_asset_allocation": "strategic_asset_allocation",
            "valuation_driven_optimization": "valuation_driven_optimization",
        }
        for source_key, target_key in mapping.items():
            row = statuses.get(source_key) if isinstance(statuses, dict) else None
            if isinstance(row, dict):
                raw_status = row.get("status")
                reasons = row.get("blocking_reasons") or row.get("conditions") or row.get("reasons") or []
            elif isinstance(row, str):
                raw_status, reasons = row, []
            else:
                continue
            mapped = {"eligible": "eligible", "eligible_with_conditions": "conditional", "conditional": "conditional", "ineligible": "ineligible"}.get(_text(raw_status).lower())
            if mapped and target_key in results:
                merged = entry(mapped, [*list(reasons), "status supplied by external allocation-readiness assessment"], row if isinstance(row, dict) else {})
                merged["source"] = "supplied_readiness"
                results[target_key] = merged

    ordered = {key: results[key] for key in CAPABILITY_READINESS_KEYS if key in results}
    return ordered


#: WP0 outcome-stage order (counts + NAV at every stage).
OUTCOME_STAGE_KEYS = (
    "assessed",
    "research_eligible",
    "statements_or_better",
    "achieved_any_depth",
    "achieved_target_depth",
    "published_valuation",
    "diagnostic_valuation",
    "refused_valuation",
    "decision_ready",
    "manual_review_required",
)
_CALCULATION_STATUSES = ("published_point", "defensible_range", "diagnostic_calculation", "no_calculation")


def _outcome_stage_summary(per_issuer_rows, denominators_flat):
    """WP0 counts + NAV by outcome stage (61 -> 47 -> 37 -> 35 -> 11 semantics).

    Every predicate reads only typed per-issuer fields produced upstream
    (research_eligible, funnel stage statuses, research_outcome,
    achieved/target depth, publication calculation status).  Diagnostic
    valuations are never counted as published, statements-only results are
    never counted as achieved depth, and manual review / allocation
    readiness are reported separately from publication.
    """

    def eligible(row):
        return row.get("research_eligible") is True

    def stage_entry(key, predicate):
        chosen = [row for row in per_issuer_rows if predicate(row)]
        nav_amount = round(sum(row.get("value_base") or 0.0 for row in chosen), 2)
        return {
            "stage": key,
            "issuers": len(chosen),
            "issuer_ids": [row.get("issuer_id") for row in chosen],
            "nav": nav_amount,
            "nav_fraction_of_total_accounting_nav": _frac(nav_amount, denominators_flat.get("total_accounting_nav")),
            "nav_fraction_of_research_eligible_nav": _frac(nav_amount, denominators_flat.get("research_eligible_nav")),
        }

    def achieved_any(row):
        return _text(row.get("achieved_depth")).casefold() in {"quick", "standard", "deep"}

    def achieved_target(row):
        if not achieved_any(row):
            return False
        target = _text(row.get("target_depth")).casefold()
        if not target:
            return True
        return depth_rank(row.get("achieved_depth")) >= depth_rank(target)

    predicates = {
        "assessed": lambda row: True,
        "research_eligible": eligible,
        "statements_or_better": lambda row: eligible(row) and row.get("stages", {}).get("financial_statement_availability") in {"available", "partial"},
        "achieved_any_depth": lambda row: eligible(row) and achieved_any(row),
        "achieved_target_depth": lambda row: eligible(row) and achieved_target(row),
        "published_valuation": lambda row: eligible(row) and row.get("publishable_valuation") is True,
        "diagnostic_valuation": lambda row: eligible(row) and row.get("diagnostic_only_valuation") is True and row.get("publishable_valuation") is not True,
        "refused_valuation": lambda row: eligible(row) and row.get("research_outcome") == "refused",
        "decision_ready": lambda row: eligible(row) and row.get("decision_ready") is True,
        "manual_review_required": lambda row: eligible(row) and row.get("manual_review_required") is True,
    }
    stages = {key: stage_entry(key, predicates[key]) for key in OUTCOME_STAGE_KEYS}

    def breakdown(key_fn, keys):
        return {
            key: stage_entry(key, lambda row, _key=key: eligible(row) and key_fn(row) == _key)
            for key in keys
        }

    by_outcome = breakdown(lambda row: row.get("research_outcome") or "missing", OUTCOMES)
    by_depth = {
        **breakdown(lambda row: (_text(row.get("achieved_depth")).casefold() or "none"), ("quick", "standard", "deep")),
        "none": stage_entry("none", lambda row: eligible(row) and not achieved_any(row)),
    }
    by_calculation = breakdown(lambda row: row.get("calculation_status") or "no_calculation", _CALCULATION_STATUSES)
    return {
        "stages": stages,
        "order": list(OUTCOME_STAGE_KEYS),
        "by_research_outcome": by_outcome,
        "by_achieved_depth": by_depth,
        "by_calculation_status": by_calculation,
        "denominators": {
            "total_accounting_nav": denominators_flat.get("total_accounting_nav"),
            "research_eligible_nav": denominators_flat.get("research_eligible_nav"),
        },
        "identity_quarantined": stage_entry(
            "identity_quarantined", lambda row: eligible(row) and row.get("identity_quarantined") is True
        ),
        "identity_unverified": stage_entry(
            "identity_unverified", lambda row: eligible(row) and row.get("identity_unverified") is True
        ),
        "note": (
            "Counts and NAV are shown at every stage: assessed -> research-eligible -> statements-or-better -> "
            "achieved depth -> published valuation -> decision-ready. Diagnostic valuations are not published values, "
            "statements-only results are not complete research, and manual review / allocation readiness are separate "
            "from publication. Identity-quarantined positions are excluded from published/decision-ready counts."
        ),
    }


def coverage_report(
    assessments: list[dict],
    *,
    base: dict | None = None,
    permissions_by_issuer: dict[str, dict] | None = None,
    permissions: dict[str, dict] | None = None,
    decisions: dict | None = None,
    eligible_nav: float | None = None,
    redflags=None,
    red_flags=None,
    denominators: dict | None = None,
    positions=None,
    readiness=None,
    allocation_readiness=None,
    as_of=None,
    **extra,
) -> dict:
    """Per-capability coverage (legacy keys) plus the WP6 coverage funnel.

    Legacy behaviour/keys are unchanged: ``issuers_assessed``, ``total_nav``,
    ``eligible_nav``, ``capabilities``, ``company_specific_expected_return``,
    ``baseline_or_missing_expected_return`` and ``note`` keep their 7.3.1 semantics.
    New optional inputs (``redflags``/``red_flags``, ``denominators``, ``positions``,
    ``readiness``/``allocation_readiness`` and the ``permissions`` alias) enrich the funnel
    without changing the legacy table.  Added keys: ``denominators``,
    ``denominator_navs``, ``coverage_funnel``/``funnel``, ``per_issuer_funnel``,
    ``per_instrument_funnel``, ``root_causes``/``missing_coverage_root_causes``,
    ``capability_readiness`` and ``unresolved_holdings``.
    """
    if permissions_by_issuer is None and permissions is not None:
        permissions_by_issuer = permissions
    if permissions_by_issuer is None and isinstance(extra.get("permissions_by_issuer"), dict):
        permissions_by_issuer = extra["permissions_by_issuer"]
    if redflags is None:
        redflags = red_flags or extra.get("red_flag_report") or extra.get("redflags_report") or extra.get("per_issuer")
    if denominators is None:
        denominators = extra.get("denominator_navs") or extra.get("nav_denominators")
    if positions is None:
        positions = extra.get("positions_by_issuer") or (base.get("positions") if isinstance(base, dict) else None)
    supplied_readiness = readiness or allocation_readiness or extra.get("allocation_readiness_report")
    acquisition_diagnostics = extra.get("acquisition_diagnostics") or extra.get("diagnostics") or {}

    permissions_by_issuer = permissions_by_issuer or {}
    base = base if isinstance(base, dict) else None
    nav = _num((base or {}).get("nav")) or _num((base or {}).get("total_net_assets")) or _num(((base or {}).get("totals") or {}).get("total_net_assets")) or 0.0
    # NOTE: legacy nav above is extended only for computed-portfolio bases that carry no
    # investable ``nav``; for investable bases (existing callers) it is identical to 7.3.1.
    values = _holding_value(assessments, base, nav)
    total_value = sum(values.values()) or 1.0
    decision_rows = (decisions or {}).get("decisions") or []
    issuers_with_decision = {str(d.get("issuer_id")) for d in decision_rows if d.get("classification") not in {None, "insufficient evidence"}}

    rows = []
    for assessment in assessments:
        issuer_id = str(assessment.get("issuer_id"))
        perm = permissions_by_issuer.get(issuer_id) or {}
        inc = ((perm.get("actions") or {}).get("increase_existing_position") or {}).get("permission")
        purchase_ok = inc in {"permitted", "permitted_with_conditions"}
        flags = {
            "identified": bool(issuer_id),
            "financial_statements": _capability_available(assessment, "financial_statements"),
            "financial_diagnostics": _capability_available(assessment, "financial_diagnostics"),
            "management_assessed": _capability_available(assessment, "management_assessed"),
            "guidance_assessed": _capability_available(assessment, "guidance_assessed"),
            "dependencies_assessed": _capability_available(assessment, "dependencies_assessed"),
            "independent_valuation": _capability_available(assessment, "independent_valuation"),
            "expected_shareholder_return": bool((assessment.get("expected_return_bounded") or {}).get("company_specific")),
            "purchase_permission": purchase_ok,
            "implementable_security_decision": issuer_id in issuers_with_decision,
        }
        rows.append((issuer_id, assessment.get("ticker"), values.get(issuer_id, 0.0), flags))

    table = {}
    total_count = len(rows)
    for capability in CAPABILITIES:
        count = sum(1 for _iid, _t, _v, flags in rows if flags[capability])
        value = sum(v for _iid, _t, v, flags in rows if flags[capability])
        table[capability] = {
            "issuers": count,
            "issuers_fraction": round(count / total_count, 4) if total_count else None,
            "nav_fraction": round(value / total_value, 4) if total_value else None,
        }
    company_specific = [r for r in rows if r[3]["expected_shareholder_return"]]
    baseline_only = [r for r in rows if not r[3]["expected_shareholder_return"]]

    # ---- WP6 funnel ---------------------------------------------------------
    base_by_issuer = _base_by_issuer(base)
    positions_map = _positions_by_issuer(positions)
    issuer_values, value_sources, discrepancies = _issuer_values(assessments, base, base_by_issuer, positions_map)
    redflag_by_issuer, redflags_meta = _redflag_map(redflags)
    diagnostics_by_issuer: dict[str, list] = {}
    if isinstance(acquisition_diagnostics, dict):
        for failure in acquisition_diagnostics.get("failures") or []:
            if isinstance(failure, dict) and failure.get("issuer_id"):
                diagnostics_by_issuer.setdefault(_text(failure["issuer_id"]), []).append(failure)

    denominators_block, denominators_flat = _build_denominators(
        base=base,
        denominators=denominators,
        eligible_nav=eligible_nav,
        redflags_meta=redflags_meta,
        assessments=assessments,
        issuer_values=issuer_values,
        base_by_issuer=base_by_issuer,
        positions=positions,
    )

    per_issuer_rows: list[dict] = []
    for assessment in assessments:
        raw_iid = assessment.get("issuer_id")
        iid_key = _text(raw_iid) if raw_iid else ""
        perm = permissions_by_issuer.get(iid_key) or permissions_by_issuer.get(_text(raw_iid)) or {}
        redflag_item = redflag_by_issuer.get(iid_key)
        if redflag_item is None and iid_key in diagnostics_by_issuer:
            redflag_item = {"diagnostics": diagnostics_by_issuer[iid_key]}
        elif iid_key in diagnostics_by_issuer and isinstance(redflag_item, dict):
            redflag_item = {**redflag_item, "acquisition_diagnostics": diagnostics_by_issuer[iid_key]}
        position_rows = positions_map.get(iid_key) or []
        if not position_rows and assessment.get("ticker"):
            position_rows = positions_map.get(_text(assessment.get("ticker"))) or []
        row = _funnel_row(
            assessment,
            value=issuer_values.get(iid_key, 0.0),
            value_source=value_sources.get(iid_key, "no_value_surfaced"),
            base_holding=base_by_issuer.get(iid_key),
            redflag_item=redflag_item,
            perm=perm,
            position_rows=position_rows,
            discrepancy=discrepancies.get(iid_key),
        )
        # NAV fractions against every explicit denominator (None when denominator unsurfaced).
        row["nav_fraction_of_total_accounting_nav"] = _frac(row.get("value_base"), denominators_flat.get("total_accounting_nav"))
        row["by_denominator"] = {key: _frac(row.get("value_base"), denominators_flat.get(key)) for key in DENOMINATOR_KEYS}
        per_issuer_rows.append(row)

    # Per-stage summary: counts and NAV by status, covered = available (+partial where noted).
    stage_summaries: dict[str, dict] = {}
    available_only_stages = {"publishable_valuation", "expected_return_availability"}
    for stage in FUNNEL_STAGES:
        counts = {status: 0 for status in ("available", "partial", "unavailable", "unknown", "not_applicable", "baseline_only")}
        navs = {status: 0.0 for status in counts}
        for row in per_issuer_rows:
            status = row["stages"].get(stage, "unknown")
            counts[status] = counts.get(status, 0) + 1
            navs[status] = navs.get(status, 0.0) + (row.get("value_base") or 0.0)
        if stage in available_only_stages:
            covered_issuers = counts.get("available", 0)
            covered_nav = navs.get("available", 0.0)
        elif stage == "remaining_limitations":
            # Documented limitations are a disclosure state, not coverage of a capability.
            covered_issuers = counts.get("available", 0)
            covered_nav = navs.get("available", 0.0)
        else:
            covered_issuers = counts.get("available", 0) + counts.get("partial", 0)
            covered_nav = navs.get("available", 0.0) + navs.get("partial", 0.0)
        stage_summaries[stage] = {
            "issuers_total": len(per_issuer_rows),
            "issuers": covered_issuers,
            "issuers_fraction": round(covered_issuers / len(per_issuer_rows), 4) if per_issuer_rows else None,
            "available_issuers": counts.get("available", 0),
            "partial_issuers": counts.get("partial", 0),
            "nav": round(covered_nav, 2),
            "available_nav": round(navs.get("available", 0.0), 2),
            "nav_fraction": _frac(covered_nav, denominators_flat.get("total_accounting_nav")),
            "available_nav_fraction": _frac(navs.get("available", 0.0), denominators_flat.get("total_accounting_nav")),
            "by_denominator": {
                key: {
                    "nav_fraction": _frac(covered_nav, denominators_flat.get(key)),
                    "available_nav_fraction": _frac(navs.get("available", 0.0), denominators_flat.get(key)),
                    "covered_nav": round(covered_nav, 2),
                    "denominator_nav": denominators_flat.get(key),
                }
                for key in DENOMINATOR_KEYS
            },
            "counts_by_status": counts,
            "nav_by_status": {status: round(amount, 2) for status, amount in navs.items()},
            "covered_definition": "available_only" if stage in available_only_stages else ("explicit_no_limitations_only" if stage == "remaining_limitations" else "available_or_partial"),
        }

    # Per-instrument rows (listings preserved; issuer research inherited, listing facts local).
    per_instrument_rows: list[dict] = []
    represented_keys: set[tuple[str, str]] = set()
    for row in per_issuer_rows:
        listing_sources = row.get("listings") or []
        if not listing_sources:
            listing_sources = [{"symbol": row.get("ticker"), "listing_id": None, "market_value_base": row.get("value_base")}]
        for listing in listing_sources:
            if not isinstance(listing, dict):
                continue
            stage_statuses = dict(row["stages"])
            stage_details = dict(row["stage_details"])
            listing_id = listing.get("listing_id")
            symbol = listing.get("symbol") or listing.get("ticker")
            has_listing_identity = bool(listing_id or listing.get("instrument_id") or symbol)
            if has_listing_identity:
                stage_statuses["accounting_identification"] = "available" if row.get("issuer_id") else "partial"
            listing_price = _num(listing.get("market_price"))
            if listing_price is not None:
                stage_statuses["market_price_availability"] = "available"
            elif (
                listing_sources
                and (listing.get("listing_id") or listing.get("symbol") or listing.get("market_price") is None)
                and row["stages"].get("market_price_availability") != "unknown"
                and any(_num(r.get("market_price")) is not None for r in listing_sources if isinstance(r, dict))
            ):
                stage_statuses["market_price_availability"] = "unavailable"
            if listing.get("nontradable") is True:
                stage_statuses["purchase_eligibility"] = "unavailable"
                stage_statuses["allocation_eligibility"] = "unavailable"
            listing_value = _num(listing.get("market_value_base")) or _num(listing.get("value_base"))
            if listing_value is None and len(listing_sources) == 1:
                listing_value = row.get("value_base")
            instrument_row = {
                "issuer_id": row.get("issuer_id"),
                "ticker": row.get("ticker"),
                "symbol": symbol,
                "listing_id": listing_id,
                "instrument_id": listing.get("instrument_id"),
                "exchange": listing.get("exchange"),
                "listing_venue": listing.get("exchange"),
                "trading_currency": listing.get("currency") or listing.get("trading_currency"),
                "currency": listing.get("currency") or listing.get("trading_currency"),
                "market_price": listing_price,
                "quantity": _num(listing.get("quantity")),
                "nontradable": listing.get("nontradable"),
                "adr_ratio": listing.get("adr_ratio"),
                "valuation_comparison_withheld": bool(listing.get("valuation_comparison_withheld")),
                "valuation_comparison_reason": listing.get("valuation_comparison_reason"),
                "identity_quarantined": bool(row.get("identity_quarantined")),
                "identity_status": row.get("identity_status"),
                "research_outcome": row.get("research_outcome"),
                "calculation_status": row.get("calculation_status"),
                "value_base": round(float(listing_value), 2) if listing_value is not None else None,
                "market_value_base": round(float(listing_value), 2) if listing_value is not None else None,
                "nav_fraction_of_total_accounting_nav": _frac(listing_value, denominators_flat.get("total_accounting_nav")),
                "stages": stage_statuses,
                "stage_details": stage_details,
                "remaining_limitations": list(row.get("remaining_limitations") or []),
                "primary_root_cause": row.get("primary_root_cause"),
                "unresolved": row.get("unresolved"),
                "research_scope": "issuer_level_reusable_across_listings",
                "price_scope": "listing_specific_never_transferred_between_listings",
                "note": "Issuer research stages are inherited from the issuer assessment; price/tradability stages are listing-specific and a price is never transferred between listings.",
            }
            per_instrument_rows.append(instrument_row)
            represented_keys.add((_text(row.get("issuer_id")), _text(listing_id or symbol)))

    # Instruments supplied via positions that have no assessment at all.
    if positions is not None:
        assessed_symbols = {_text(r.get("ticker")) for r in per_issuer_rows if r.get("ticker")}
        assessed_listing_ids = {_text(r.get("listing_id")) for r in per_instrument_rows if r.get("listing_id")}
        for key, rows_for_key in positions_map.items():
            for position_row in rows_for_key:
                listing_id = position_row.get("listing_id")
                symbol = position_row.get("symbol") or position_row.get("ticker")
                if (listing_id and _text(listing_id) in assessed_listing_ids) or (_text(key) in assessed_symbols and _text(symbol) in assessed_symbols):
                    continue
                value_amount = _num(position_row.get("market_value_base")) or _num(position_row.get("value_base"))
                per_instrument_rows.append(
                    {
                        "issuer_id": position_row.get("issuer_id"),
                        "ticker": symbol,
                        "symbol": symbol,
                        "listing_id": listing_id,
                        "instrument_id": position_row.get("instrument_id"),
                        "exchange": position_row.get("exchange"),
                        "listing_venue": position_row.get("exchange"),
                        "trading_currency": position_row.get("currency") or position_row.get("trading_currency"),
                        "currency": position_row.get("currency") or position_row.get("trading_currency"),
                        "market_price": _num(position_row.get("market_price")),
                        "quantity": _num(position_row.get("quantity")),
                        "nontradable": position_row.get("nontradable"),
                        "adr_ratio": position_row.get("adr_ratio"),
                        "value_base": round(float(value_amount), 2) if value_amount is not None else None,
                        "market_value_base": round(float(value_amount), 2) if value_amount is not None else None,
                        "nav_fraction_of_total_accounting_nav": _frac(value_amount, denominators_flat.get("total_accounting_nav")),
                        "stages": {stage: "unknown" for stage in FUNNEL_STAGES},
                        "remaining_limitations": ["no security assessment surfaced for this instrument (unknown, not covered)"],
                        "primary_root_cause": None,
                        "unresolved": None,
                        "research_scope": "issuer_level_reusable_across_listings",
                        "price_scope": "listing_specific_never_transferred_between_listings",
                        "note": "Instrument supplied via positions without a security assessment; every stage is unknown rather than claimed covered.",
                    }
                )

    primary_root_causes = _root_cause_table(per_issuer_rows, denominators_flat, primary=True)
    secondary_root_causes = _root_cause_table(per_issuer_rows, denominators_flat, primary=False)
    unresolved_holdings = [r for r in per_issuer_rows if r.get("unresolved")]
    capability_readiness = _readiness(per_issuer_rows, stage_summaries, supplied_readiness)
    outcome_stage_summary = _outcome_stage_summary(per_issuer_rows, denominators_flat)

    funnel = {
        "stages": stage_summaries,
        "order": list(FUNNEL_STAGES),
        "denominators": denominators_block,
        "denominator_navs": denominators_flat,
        "per_issuer": per_issuer_rows,
        "per_instrument": per_instrument_rows,
        "instruments": per_instrument_rows,
        "issuers_assessed": len(per_issuer_rows),
        "unresolved_issuers": len(unresolved_holdings),
        "outcome_stage_summary": outcome_stage_summary,
        "note": (
            "Financial-statement coverage is not valuation coverage; valuation coverage is not allocation eligibility; "
            "a generic baseline return is not company-specific research and never counts toward research/expected-return "
            "coverage. Stages not surfaced in assessment/base/red-flag inputs are explicit unknown (not_available), never "
            "claimed covered. Missing red-flag coverage never implies health."
        ),
    }

    return {
        # ---- legacy 7.3.1 keys (unchanged semantics) ----
        "issuers_assessed": total_count,
        "total_nav": nav,
        "eligible_nav": eligible_nav,
        "capabilities": table,
        "company_specific_expected_return": {
            "issuers": len(company_specific),
            "issuers_fraction": round(len(company_specific) / total_count, 4) if total_count else None,
            "nav_fraction": round(sum(r[2] for r in company_specific) / total_value, 4) if total_value else None,
        },
        "baseline_or_missing_expected_return": {
            "issuers": len(baseline_only),
            "issuers_fraction": round(len(baseline_only) / total_count, 4) if total_count else None,
            "nav_fraction": round(sum(r[2] for r in baseline_only) / total_value, 4) if total_value else None,
        },
        "note": (
            "Each capability is acknowledged independently (a company with statements/red-flag diagnostics but no "
            "valuation keeps its diagnostics). NAV fractions use holding value over accounting NAV. A generic "
            "market-baseline expected return is NOT counted as company-specific research."
        ),
        # ---- WP6 additions ----
        "denominators": denominators_block,
        "denominator_navs": denominators_flat,
        "coverage_funnel": funnel,
        "funnel": funnel,
        "per_issuer_funnel": per_issuer_rows,
        "per_instrument_funnel": per_instrument_rows,
        "instruments": per_instrument_rows,
        "root_causes": primary_root_causes,
        "root_cause_table": primary_root_causes,
        "missing_coverage_root_causes": {
            "primary": primary_root_causes,
            "capability_gaps": secondary_root_causes,
            "unresolved_holdings": unresolved_holdings,
            "unresolved_issuers": len(unresolved_holdings),
            "unresolved_issuer_ids": [r.get("issuer_id") for r in unresolved_holdings],
            "note": (
                "The primary table assigns exactly one root cause per unresolved holding (no double counting). "
                "The capability-gaps table counts every evidenced candidate category and may therefore double-count; "
                "it is diagnostic only. Holdings with no evidenced cause are unspecified_missing_coverage; "
                "unavailable_external_provider is assigned only when provider evidence is surfaced."
            ),
        },
        "unresolved_holdings": unresolved_holdings,
        "outcome_stage_summary": outcome_stage_summary,
        "capability_readiness": capability_readiness,
        "readiness_statuses": {key: row["status"] for key, row in capability_readiness.items()},
        "as_of": _text(as_of) or None,
        "funnel_note": funnel["note"],
    }


def _percentiles(values: list[float]) -> dict:
    if not values:
        return {"count": 0}
    ordered = sorted(values)
    n = len(ordered)

    def pct(p):
        idx = min(n - 1, max(0, round(p * (n - 1))))
        return ordered[idx]

    return {
        "count": n,
        "min": ordered[0],
        "p10": pct(0.10),
        "p25": pct(0.25),
        "median": pct(0.50),
        "p75": pct(0.75),
        "p90": pct(0.90),
        "max": ordered[-1],
        "mean": sum(ordered) / n,
        "stdev": (sum((x - sum(ordered) / n) ** 2 for x in ordered) / n) ** 0.5,
    }


def expected_return_distribution(assessments: list[dict], optimizer_result: dict | None = None) -> dict:
    """Cross-sectional distribution of expected returns by provenance (finding B validation)."""
    company_fundamental = []
    convergence = []
    company_total = []
    baseline = []
    refused = 0
    by_basis = {}
    for assessment in assessments:
        bounded = assessment.get("expected_return_bounded") or {}
        rate = _num(bounded.get("expected_return"))
        basis = bounded.get("basis") or ("company_valuation" if bounded.get("available") and not bounded.get("fallback_applied") else "market_baseline_fallback")
        by_basis[basis] = by_basis.get(basis, 0) + 1
        if not bounded.get("available") or rate is None:
            refused += 1
            continue
        if bounded.get("company_specific"):
            company_total.append(rate)
            fc = _num(bounded.get("fundamental_component"))
            cc = _num(bounded.get("convergence_component"))
            if fc is not None:
                company_fundamental.append(fc)
            if cc is not None:
                convergence.append(cc)
        else:
            baseline.append(rate)
    optimiser_inputs = []
    if optimizer_result:
        optimiser_inputs = [v for _a, v in (optimizer_result.get("expected_returns_used") or {}).items() if v is not None]
    return {
        "company_specific_fundamental": _percentiles(company_fundamental),
        "valuation_convergence_contribution": _percentiles(convergence),
        "company_specific_total": _percentiles(company_total),
        "market_baseline_assumption": _percentiles(baseline),
        "refused_or_missing": refused,
        "by_basis_count": by_basis,
        "optimiser_inputs_confidence_adjusted": _percentiles(optimiser_inputs),
        "note": (
            "company_specific_fundamental is the DCF roll-forward business return (before convergence); "
            "valuation_convergence_contribution is the convergence part; market_baseline_assumption are generic "
            "assumptions for unassessed names (never counted as company research); optimiser_inputs are the "
            "post-shrinkage values actually fed to the solver."
        ),
    }


__all__ = [
    "ALL_ROOT_CAUSES",
    "CAPABILITIES",
    "CAPABILITY_READINESS_KEYS",
    "DENOMINATOR_KEYS",
    "FUNNEL_STAGES",
    "OUTCOME_STAGE_KEYS",
    "ROOT_CAUSE_CATEGORIES",
    "UNSPECIFIED_ROOT_CAUSE",
    "coverage_report",
    "expected_return_distribution",
]
