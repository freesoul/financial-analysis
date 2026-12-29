# pylint: disable=cell-var-from-loop,consider-using-enumerate,expression-not-assigned,import-outside-toplevel,line-too-long,missing-function-docstring,redefined-outer-name,too-many-arguments,too-many-branches,too-many-locals,too-many-return-statements,too-many-statements,unused-argument,use-maxsplit-arg
"""Milestone 7.3A-1 — unified security assessment model.

Combines the existing M3-M7 services into one reusable, coverage-honest assessment per issuer and
listing.  It reuses the company analysis (M4 research + M6 valuation + M5 dependencies) and the
red-flag assessment; it never re-runs valuation or research.  Each component carries an availability
state so a missing input is visible rather than being interpreted as a clean, healthy or zero-cash
result.

The output is designed to be reused by expected returns (7.3A-2), eligibility (7.3A-3), hidden
concentration (7.3B-7) and the decision engine (7.3D-12).
"""

from __future__ import annotations

from ..coercion import to_float as _num
from .expected_returns import (
    bounded_expected_return,
    cost_of_capital_gap,
    investment_return_scenarios,
    market_baseline_fallback,
    valuation_publication,
)
from .research_outcomes import derive_outcome, identity_quarantine

AVAILABLE = "available"
PARTIAL = "partial"
UNAVAILABLE = "unavailable"
NOT_APPLICABLE = "not_applicable"


def _component(state: str, **payload) -> dict:
    return {"state": state, **payload}


def _method_dispersion(valuation: dict) -> dict:
    methods = valuation.get("methods") or []
    values = []
    for method in methods:
        if not method.get("applicable", True):
            continue
        value = _num((method.get("outputs") or {}).get("value_per_share"))
        if value is not None and value > 0:
            values.append({"template": method.get("template_id"), "value": value})
    if len(values) < 2:
        return _component(
            UNAVAILABLE,
            reason="fewer than two applicable methods",
            methods=values,
            dispersion_pct=None,
            cross_method_dispersion_pct=None,
            dcf_dispersion_pct=None,
            dispersion_basis="all_applicable_methods",
            dcf_dispersion_basis="dcf_family_only",
        )
    dcf_rows = [row for row in values if "dcf" in str(row.get("template"))]
    dcf_values = [row["value"] for row in dcf_rows]
    lo = min(values, key=lambda row: row["value"])
    hi = max(values, key=lambda row: row["value"])
    dispersion = (hi["value"] - lo["value"]) / lo["value"] if lo["value"] else None
    # WP4: DCF-family spread on the identical (high-low)/low basis, reported
    # separately from the retained all-method/cross-method spread.  Peer
    # disagreement remains the separate peer_availability component.
    dcf_dispersion = None
    dcf_low = dcf_high = None
    if len(dcf_values) >= 2:
        dcf_lo_value = min(dcf_values)
        dcf_hi_value = max(dcf_values)
        dcf_low = next(row for row in dcf_rows if row["value"] == dcf_lo_value)
        dcf_high = next(row for row in dcf_rows if row["value"] == dcf_hi_value)
        dcf_dispersion = (dcf_hi_value - dcf_lo_value) / dcf_lo_value if dcf_lo_value else None
    return _component(
        AVAILABLE,
        methods=values,
        dcf_methods=dcf_rows,
        relative_methods=[row for row in values if "dcf" not in str(row.get("template"))],
        low=lo,
        high=hi,
        dispersion_pct=dispersion,
        cross_method_dispersion_pct=dispersion,
        dispersion_basis="all_applicable_methods",
        dcf_low=dcf_low,
        dcf_high=dcf_high,
        dcf_dispersion_pct=dcf_dispersion,
        dcf_dispersion_basis="dcf_family_only",
        note=(None if dcf_values else "no DCF-based method; relative multiples alone are not an intrinsic value"),
    )


def _financial_performance_component(analysis: dict) -> dict:
    """Distinguish financial statements evidence from valuation/research (Milestone 7.5 WP7).

    Full research analyses carry ``research.financial_position.metrics``. Statements-only cached
    documents carry ``financial_package.company_inputs`` (history/actuals/facts) without a research
    block; those observations are surfaced as financial-statement evidence (not as valuation or
    usable research) instead of appearing unavailable.
    """
    research_metrics = ((analysis.get("research") or {}).get("financial_position") or {}).get("metrics")
    if research_metrics:
        return _component(AVAILABLE, metrics=research_metrics, source="research.financial_position.metrics")
    package = analysis.get("financial_package") or {}
    inputs = package.get("company_inputs") if isinstance(package.get("company_inputs"), dict) else {}
    history = inputs.get("history") if isinstance(inputs.get("history"), list) else []
    metrics: dict = {}
    latest_period = None
    period_count = 0
    for row in history:
        if not isinstance(row, dict):
            continue
        row_metrics = row.get("metrics") if isinstance(row.get("metrics"), dict) else {}
        numeric = {key: _num(value) for key, value in row_metrics.items() if _num(value) is not None}
        if numeric:
            period_count += 1
            period = str(row.get("period_end") or "")
            if latest_period is None or period >= latest_period:
                latest_period = period or latest_period
                metrics = numeric
    actuals = inputs.get("actuals") if isinstance(inputs.get("actuals"), dict) else {}
    facts = inputs.get("facts") if isinstance(inputs.get("facts"), dict) else {}
    if period_count == 0 and history:
        flat_periods = {str(row.get("period_end")) for row in history if isinstance(row, dict) and row.get("period_end") and (row.get("value_m") is not None or isinstance(row.get("metrics"), dict))}
        period_count = len(flat_periods)
    for source in (facts, actuals):
        for key, value in source.items():
            number = _num(value)
            if number is not None and key not in metrics:
                metrics[key] = number
    if not metrics:
        return _component(UNAVAILABLE, reason="no financial statement observations (research or financial_package)")
    core = (
        "revenue",
        "operating_income",
        "net_income",
        "operating_cash_flow",
        "capex",
        "depreciation_amortization",
        "cash_and_equivalents",
        "diluted_shares",
    )
    missing_core = [key for key in core if metrics.get(key) is None]
    completeness = package.get("completeness") if isinstance(package.get("completeness"), dict) else None
    if completeness and completeness.get("usable_for_fundamental_analysis"):
        state = AVAILABLE
    elif completeness and completeness.get("status") in {"partially_complete", "usable_not_fully_reconciled"}:
        state = PARTIAL
    else:
        state = AVAILABLE if period_count >= 2 and len(missing_core) <= 2 else PARTIAL
    claim_statuses = (
        (inputs.get("actuals") or {}).get("claim_statuses") or (inputs.get("actuals") or {}).get("claim_statuses") or (analysis.get("financial_data_quality") or {}).get("claim_statuses") or {}
    )
    claim_buckets: dict[str, int] = {}
    for status in (claim_statuses or {}).values():
        key = str(status)
        claim_buckets[key] = claim_buckets.get(key, 0) + 1
    return _component(
        state,
        metrics=metrics,
        source="financial_package.company_inputs.history",
        periods_count=period_count,
        latest_period_end=latest_period,
        missing_core_metrics=missing_core,
        claim_status_buckets=claim_buckets,
        analysis_mode=analysis.get("mode"),
        note="Financial statement observations recovered from cached financial_package; this is statement evidence only, not a completed forecast or valuation.",
    )


def _historical_market_data_component(market_history: dict | None) -> dict:
    """Propagate engine-level historical market data coverage into an issuer assessment.

    Distinguishes technical presence, currency/listing match, enough observations, enough
    duration, and separate eligibility for volatility, covariance and reconstructed
    current-holdings history. It never labels reconstructed history as actual investor
    performance.
    """
    history = market_history if isinstance(market_history, dict) else {}
    listings = [row for row in (history.get("listings") or []) if isinstance(row, dict)]
    if not history or not listings:
        return _component(
            UNAVAILABLE,
            reason="historical market data coverage not supplied for this issuer",
            price_data_present=False,
            listing_currency_matched=False,
            sufficient_observations=False,
            sufficient_duration=False,
            eligible_for_volatility=False,
            eligible_for_covariance=False,
            eligible_for_historical_performance_reconstruction=False,
            historical_performance_basis=None,
            actual_historical_investor_performance_available=False,
        )
    priceable = [row for row in listings if row.get("price_data_present")]
    matched = [row for row in listings if row.get("listing_currency_matched")]
    eligible_listings = [row for row in listings if row.get("eligible_for_covariance")]
    best_observations = max((int(row.get("observations") or 0) for row in listings), default=0)
    best_duration = max((int(row.get("duration_days") or 0) for row in listings), default=0)
    if history.get("not_applicable"):
        state = NOT_APPLICABLE
        reason = history.get("reason") or "historical price series not applicable to this holding (nominal cash)"
    elif eligible_listings or any(row.get("eligible_for_historical_performance_reconstruction") for row in listings):
        state = AVAILABLE
        reason = f"historical market data available: {best_observations} observations, {best_duration} days, listing/currency matched"
    elif priceable:
        state = PARTIAL
        reason = f"historical price data present ({best_observations} observations, {best_duration} days) but insufficient duration/observations or listing/currency match for covariance eligibility"
    else:
        state = UNAVAILABLE
        reason = "no matched historical price observations in the market-data panel"
    note = "Historical series describes the reconstructed current holdings and market prices; it is not actual historical investor performance (which requires transaction history)."
    return _component(
        state,
        reason=reason,
        note=note,
        listings=listings,
        price_data_present=bool(priceable),
        listing_currency_matched=bool(matched),
        sufficient_observations=any(bool(row.get("sufficient_observations")) for row in listings),
        sufficient_duration=any(bool(row.get("sufficient_duration")) for row in listings),
        eligible_for_volatility=any(bool(row.get("eligible_for_volatility")) for row in listings),
        eligible_for_covariance=bool(eligible_listings),
        eligible_for_historical_performance_reconstruction=any(bool(row.get("eligible_for_historical_performance_reconstruction")) for row in listings),
        observations=best_observations,
        duration_days=best_duration,
        reconstructed_current_holdings_history=bool(priceable),
        actual_historical_investor_performance_available=False,
        historical_performance_basis="reconstructed_current_holdings_history" if priceable else None,
        source=history.get("source") or "portfolio risk market-data return panel",
    )


def _peers_component(analysis: dict) -> dict:
    """Surface economic peer financial comparisons from existing research (Milestone 7.5 WP10).

    Distinguishes useful operating/financial peer comparison (at least two peers with financial
    observations) from relative-valuation adequacy (the existing basket minimum is preserved and
    never lowered here).
    """
    peers = analysis.get("peers") if isinstance(analysis.get("peers"), dict) else {}
    baskets = peers.get("baskets") if isinstance(peers.get("baskets"), dict) else {}
    peer_metrics = peers.get("peer_metrics") if isinstance(peers.get("peer_metrics"), dict) else {}
    if not baskets and not peer_metrics:
        return _component(UNAVAILABLE, reason="no peer research surfaced")
    basket_summary: dict[str, dict] = {}
    comparable: set[str] = set()
    for name, basket in baskets.items():
        if not isinstance(basket, dict):
            continue
        rows = basket.get("peers") if isinstance(basket.get("peers"), list) else []
        included = [row for row in rows if isinstance(row, dict) and row.get("included", True)]
        useful = [row for row in included if _num(row.get("revenue_m")) is not None and _num(row.get("operating_margin")) is not None]
        for row in useful:
            ticker = str(row.get("ticker") or "").strip().upper()
            if ticker:
                comparable.add(ticker)
        basket_summary[str(name)] = {
            "included_peers": len(included),
            "useful_financial_comparisons": len(useful),
            "adequate_relative_valuation": bool(basket.get("adequate")),
            "refusal_reason": basket.get("refusal_reason"),
        }
    adequate_baskets = [name for name, row in basket_summary.items() if row.get("adequate_relative_valuation")]
    state = AVAILABLE if len(comparable) >= 2 else (PARTIAL if comparable or peer_metrics or baskets else UNAVAILABLE)
    return _component(
        state,
        discovery_method=peers.get("discovery_method"),
        candidate_count=peers.get("candidate_count"),
        comparable_peers=len(comparable),
        comparable_peer_tickers=sorted(comparable),
        economic_financial_comparison_available=bool(len(comparable) >= 2),
        adequate_relative_valuation_baskets=adequate_baskets,
        relative_valuation_adequate=bool(adequate_baskets),
        baskets=basket_summary,
        note=(
            "Economic peer comparison may be useful with two credible peers carrying financial observations; "
            "relative-valuation adequacy retains its existing basket minimum and is reported separately."
        ),
    )


def _management_component(analysis: dict, redflag_item: dict | None) -> dict:
    research = analysis.get("research") or {}
    mgmt = research.get("management_and_governance") or {}
    guidance = research.get("management_guidance_and_accuracy") or {}
    ledger = (redflag_item or {}).get("ledger") or {}
    gov_findings = [row for row in ((redflag_item or {}).get("findings") or []) if str(row.get("rule_id") or "").startswith("GOV_")]
    serious = [row for row in gov_findings if str(row.get("status") or "") in {"serious", "critical"}]
    evidence = bool(mgmt.get("claims")) or bool(guidance.get("guidance_evidence_count"))
    if not evidence and not ledger:
        return _component(UNAVAILABLE, reason="no management evidence acquired", gov_findings=len(gov_findings))
    hit_rate = ledger.get("hit_rate")
    return _component(
        AVAILABLE if not serious else PARTIAL,
        competence_note="Measured from capital allocation, guidance accuracy and execution evidence in M4; integrity is assessed separately from performance.",
        guidance_commitments=int(ledger.get("counts", {}).get("total") or 0) if isinstance(ledger.get("counts"), dict) else 0,
        guidance_hit_rate=hit_rate,
        gov_findings=len(gov_findings),
        serious_governance_findings=len(serious),
        integrity_flags=[row.get("rule_id") for row in serious],
    )


def _capital_allocation_component(analysis: dict, redflag_item: dict | None) -> dict:
    research = analysis.get("research") or {}
    findings = [row for row in ((redflag_item or {}).get("findings") or []) if str(row.get("rule_id") or "").startswith("CAP_")]
    if not findings:
        return _component(UNAVAILABLE, reason="no capital-allocation diagnostics")
    actionable = [row for row in findings if str(row.get("status") or "") in {"warning", "serious", "critical"}]
    roic_findings = [row for row in findings if row.get("rule_id") in {"CAP_INCREMENTAL_ROIC", "CAP_ROIC_WACC"}]
    return _component(
        AVAILABLE,
        findings=len(findings),
        actionable_findings=len(actionable),
        roic_evidence=[row.get("statement") for row in roic_findings],
        distribution_evidence=research.get("financial_position") is not None,
        note="Dividends and net buybacks are assessed via capital-allocation diagnostics; per-share distribution cash flow is not separately available.",
    )


def _competitive_component(analysis: dict, redflag_item: dict | None) -> dict:
    research = analysis.get("research") or {}
    biz = research.get("business_model") or {}
    findings = [row for row in ((redflag_item or {}).get("findings") or []) if str(row.get("rule_id") or "").startswith("BUS_") or str(row.get("rule_id") or "").startswith("IND_")]
    if not biz.get("claims") and not findings:
        return _component(UNAVAILABLE, reason="no business/competitive evidence")
    deterioration = [
        row
        for row in findings
        if str(row.get("rule_id") or "") in {"BUS_STRUCTURAL_DECLINE", "BUS_MARKET_SHARE", "BUS_PRICING_POWER"} and str(row.get("status") or "") in {"warning", "serious", "critical"}
    ]
    return _component(
        AVAILABLE,
        classification=(biz.get("classification") if isinstance(biz, dict) else None),
        tags=(biz.get("tags") if isinstance(biz, dict) else None),
        findings=len(findings),
        deterioration_signals=[row.get("rule_id") for row in deterioration],
    )


def _conditions_component(analysis: dict) -> dict:
    conditions = analysis.get("conditions_report") or {}
    if not conditions:
        return _component(UNAVAILABLE, reason="no sector/cycle conditions")
    return _component(
        AVAILABLE,
        as_of=conditions.get("as_of"),
        sector=((analysis.get("market") or {}).get("industry")),
        note="Sector and cycle context is shared across companies and does not alter intrinsic value.",
    )


def _dependency_component(analysis: dict) -> dict:
    summary = analysis.get("dependency_summary") or {}
    if not summary:
        return _component(UNAVAILABLE, reason="no dependency summary")
    return _component(
        AVAILABLE,
        quantitative_edges=int(summary.get("compiled_active_quantitative_dependencies") or 0),
        qualitative_edges=int(summary.get("qualitative_edges") or 0),
        accepted_edges=int(summary.get("accepted_edges") or 0),
        note="Recursive economic dependencies: quantitative sensitivities are distinguished from qualitative dependencies.",
        qualitative_weight="qualitative" if int(summary.get("qualitative_edges") or 0) else "quantitative_only",
    )


def _analyst_component(analysis: dict) -> dict:
    external = analysis.get("external_analyst_comparison") or {}
    raw = external.get("raw") or {}
    targets = raw.get("analyst_targets") or {}
    if not targets.get("targetConsensus"):
        return _component(UNAVAILABLE, reason="no independent analyst consensus")
    price = _num((analysis.get("market") or {}).get("price"))
    consensus = _num(targets.get("targetConsensus"))
    return _component(
        AVAILABLE,
        consensus_target=consensus,
        target_low=_num(targets.get("targetLow")),
        target_high=_num(targets.get("targetHigh")),
        consensus_vs_price=((consensus / price - 1.0) if consensus and price else None),
        grades_consensus=((raw.get("grades_consensus") or {}).get("consensus")),
        note="External analyst views are an independent cross-check, never a valuation substitute.",
    )


def _liquidity_component(position: dict | None) -> dict:
    if not position:
        return _component(NOT_APPLICABLE, reason="no listing position")
    if position.get("nontradable"):
        return _component(UNAVAILABLE, reason="listing is restricted/non-tradable", tradable=False)
    # Transaction-cost estimates are provided by the rebalancing cost model (7.3C).
    return _component(PARTIAL, tradable=True, note="Liquidity/transaction-cost detail is completed by the cost model (7.3C-10).", bid_ask_bps=None)


def _redflag_component(redflag_item: dict | None) -> dict:
    if not redflag_item:
        return _component(UNAVAILABLE, reason="no red-flag assessment")
    assessment = redflag_item.get("assessment") or {}
    coverage = redflag_item.get("coverage") or {}
    if assessment.get("unassessed"):
        return _component(UNAVAILABLE, reason="issuer unassessed (not healthy)", purchase_eligibility=assessment.get("purchase_eligibility"))
    findings = redflag_item.get("findings") or []
    purchase_eligibility = assessment.get("purchase_eligibility")
    critical = [
        {
            "rule_id": finding.get("rule_id"),
            "severity": finding.get("severity"),
            "status": finding.get("status"),
            "statement": finding.get("statement"),
        }
        for finding in findings
        if isinstance(finding, dict) and (str(finding.get("severity") or "").lower() in {"critical", "serious"} or str(finding.get("status") or "").lower() in {"critical", "serious", "blocked"})
    ]
    # A blocked red-flag eligibility is itself a critical gate even when individual findings are
    # not surfaced in the compact list; never let a purchase slip through as "assessed".
    if str(purchase_eligibility or "").lower() == "blocked" and not critical:
        critical = [
            {
                "rule_id": "red_flag_purchase_eligibility_blocked",
                "severity": str(assessment.get("highest_severity") or "critical"),
                "status": "blocked",
                "statement": assessment.get("consequence") or assessment.get("note") or "red-flag assessment blocks automatic purchase",
            }
        ]
    governance_serious = sum(
        1
        for finding in findings
        if isinstance(finding, dict)
        and str(finding.get("severity") or "").lower() in {"critical", "high", "serious"}
        and ("govern" in str(finding.get("rule_id") or "").lower() or "govern" in str(finding.get("category") or "").lower())
    )
    return _component(
        AVAILABLE if coverage.get("overall") == "fully_assessed" else PARTIAL,
        highest_severity=assessment.get("highest_severity"),
        purchase_eligibility=purchase_eligibility,
        coverage_overall=coverage.get("overall"),
        actionable_count=assessment.get("actionable_count"),
        coverage_gaps=redflag_item.get("coverage_gaps"),
        critical=critical,
        serious_governance_findings=governance_serious,
    )


def _thesis_component(redflag_item: dict | None) -> dict:
    thesis = (redflag_item or {}).get("thesis") or {}
    if not thesis:
        return _component(UNAVAILABLE, reason="no thesis record")
    assessment = thesis.get("assessment") if isinstance(thesis.get("assessment"), dict) else {}
    return _component(
        AVAILABLE,
        thesis_status=assessment.get("status") or thesis.get("status"),
        thesis_state=thesis.get("state"),
    )


def build_security_assessment(
    issuer: dict,
    analysis: dict | None,
    redflag_item: dict | None = None,
    positions: list[dict] | None = None,
    *,
    portfolio_id: str | None = None,
    inflation: float | None = None,
    base_currency: str = "EUR",
    primary_case: str = "partial",
    market_history: dict | None = None,
) -> dict:
    """Assemble the unified security assessment for one issuer across its listings."""
    analysis = analysis or {}
    valuation = analysis.get("valuation") or {}
    market = analysis.get("market") or {}
    eligibility = analysis.get("eligibility") or {}
    _raw_confidence = analysis.get("confidence")
    confidence = _raw_confidence if isinstance(_raw_confidence, dict) else ({"confidence_label": _raw_confidence} if isinstance(_raw_confidence, str) and _raw_confidence.strip() else {})
    listing_positions = positions or []
    publication = valuation_publication(analysis)
    # WP0 position-level identity quarantine: structured conflict signals on
    # the held issuer (authoritative) or the analysis block reuse upstream
    # verification; no identity is re-derived or inferred from prose here.
    _quarantine_sources = [issuer if isinstance(issuer, dict) else {}, analysis]
    quarantine = {"quarantined": False, "identity_status": None, "conflict_code": None, "conflict": None}
    for _source in _quarantine_sources:
        _candidate = identity_quarantine(_source)
        if _candidate.get("quarantined"):
            quarantine = _candidate
            break
        if quarantine.get("identity_status") is None and _candidate.get("identity_status"):
            quarantine = _candidate
    identity_quarantined = bool(quarantine.get("quarantined"))
    # Explicitly unverified identity (ticker-only match without a validated
    # record) also blocks holding-level eligibility, while the company-level
    # research outcome/publication evidence is preserved unchanged.
    identity_unverified = bool(quarantine.get("unverified"))
    if analysis:
        scenarios = investment_return_scenarios(analysis, inflation=inflation, primary_case=primary_case)
    else:
        scenarios = {"status": "insufficient_evidence", "refusal_reason": "no_analysis", "confidence": "low"}
    expected = bounded_expected_return(scenarios)
    # Research diagnostics remain available for a non-publishable valuation, but under a
    # separate labelled block that cannot influence authoritative allocation (WP1 7.5).
    diagnostic_expected = None
    if analysis and publication["withheld"] and publication["has_valuation_calculation"]:
        diagnostic_scenarios = investment_return_scenarios(analysis, inflation=inflation, primary_case=primary_case, allow_diagnostic=True)
        diagnostic_expected = {
            "diagnostic_only": True,
            "available": diagnostic_scenarios.get("status") == "available",
            "status": diagnostic_scenarios.get("status"),
            "refusal_reason": diagnostic_scenarios.get("refusal_reason"),
            "expected_return_annual": diagnostic_scenarios.get("expected_return_annual"),
            "downside_return_annual": diagnostic_scenarios.get("downside_return_annual"),
            "upside_return_annual": diagnostic_scenarios.get("upside_return_annual"),
            "canonical_return_basis": diagnostic_scenarios.get("canonical_return_basis"),
            "valuation_status": diagnostic_scenarios.get("valuation_status"),
            "publication": publication,
            "note": (
                "Diagnostic research calculation only: the underlying point estimate is not publishable, "
                "so this return is excluded from authoritative coverage, expected-return provenance and allocation."
            ),
        }

    # ``eligibility`` is authoritative for the current analysis; fall back to the valuation block
    # itself for statements-only or conditional records that omit an eligibility section.
    valuation_available = bool(eligibility.get("valuation_available")) or valuation.get("base_value_per_share") is not None
    valuation_withheld = bool(publication["withheld"])
    diagnostic_base = (analysis.get("diagnostic_valuation") or {}).get("base_value_per_share")
    components = {
        "listing_price": _component(
            AVAILABLE if market.get("price") is not None else UNAVAILABLE,
            price=market.get("price"),
            currency=market.get("price_currency"),
            as_of=analysis.get("as_of"),
            source="company_research_market_price" if market.get("price") is not None else None,
        ),
        "historical_market_data": _historical_market_data_component(market_history),
        "intrinsic_valuation": (
            _component(
                UNAVAILABLE,
                reason="diagnostic_valuation_only_not_publishable",
                diagnostic_value_per_share=diagnostic_base,
                publication_status="withheld_authoritative_point_estimate",
                conditional=bool(eligibility.get("conditional_valuation")),
                unresolved_claims=valuation.get("unresolved_claims"),
                missing_information=(analysis.get("valuation", {}) or {}).get("missing_information"),
                publication_typed_reasons=publication.get("typed_reasons") or [],
                publication_blockers=publication.get("publication_blockers") or [],
                resolution_evidence=publication.get("resolution_evidence") or [],
                calculation_status=publication.get("calculation_status"),
                bounded_range=publication.get("bounded_range"),
                bounded_range_supported=bool(publication.get("bounded_range_supported")),
            )
            if valuation_withheld
            else _component(
                AVAILABLE if valuation_available and valuation.get("base_value_per_share") is not None else UNAVAILABLE,
                base_value_per_share=valuation.get("base_value_per_share"),
                conditional=bool(eligibility.get("conditional_valuation")),
                valuation_status=valuation.get("valuation_status"),
                unresolved_claims=valuation.get("unresolved_claims"),
                missing_information=(analysis.get("valuation", {}) or {}).get("missing_information"),
                publication_typed_reasons=publication.get("typed_reasons") or [],
                publication_blockers=publication.get("publication_blockers") or [],
                resolution_evidence=publication.get("resolution_evidence") or [],
                calculation_status=publication.get("calculation_status"),
                bounded_range=publication.get("bounded_range"),
                bounded_range_supported=bool(publication.get("bounded_range_supported")),
            )
        ),
        "valuation_uncertainty": _component(
            AVAILABLE if valuation else UNAVAILABLE,
            confidence_label=confidence.get("confidence_label"),
            confidence_score=confidence.get("overall_score_0_100"),
            method_dispersion=(valuation.get("confidence") if isinstance(valuation.get("confidence"), dict) else {}).get("method_dispersion_pct"),
            # Model confidence above is kept separate from expected-return
            # confidence (WP0); business risk stays in its own component.
            expected_return_confidence=scenarios.get("confidence") or expected.get("confidence"),
            uncertainty_band=scenarios.get("uncertainty_band"),
            cost_of_capital_gap=cost_of_capital_gap({"wacc": (valuation.get("cost_of_capital") or {}).get("wacc"), "terminal_growth": (valuation.get("cost_of_capital") or {}).get("terminal_growth")}),
        ),
        "reverse_dcf": _component(
            AVAILABLE if valuation.get("reverse_dcf") else UNAVAILABLE,
            market_implied=(valuation.get("market_implied_expectations") or {}),
            break_even=(valuation.get("break_even") or {}),
        ),
        "financial_performance": _financial_performance_component(analysis),
        "peer_availability": _peers_component(analysis),
        "forward_financials": _component(
            AVAILABLE if ((valuation.get("base_forecast") or {}).get("rows")) else UNAVAILABLE,
            revenue_growth_cagr=scenarios.get("revenue_growth_forecast_cagr"),
            shareholder_yield_proxy=scenarios.get("fundamental_fcf_yield"),
        ),
        "dividends_and_buybacks": _component(
            UNAVAILABLE if scenarios.get("distributions_available") is False else PARTIAL,
            reason=scenarios.get("distributions_gap_note"),
            distributions_available=scenarios.get("distributions_available"),
            buybacks_available=scenarios.get("buybacks_available"),
        ),
        "management_integrity": _management_component(analysis, redflag_item),
        "capital_allocation": _capital_allocation_component(analysis, redflag_item),
        "competitive_position": _competitive_component(analysis, redflag_item),
        "guidance_credibility": _component(
            AVAILABLE if (redflag_item or {}).get("ledger") else UNAVAILABLE,
            hit_rate=((redflag_item or {}).get("ledger") or {}).get("hit_rate"),
            directional_accuracy=((redflag_item or {}).get("ledger") or {}).get("directional_accuracy"),
        ),
        "industry_cycle": _conditions_component(analysis),
        "economic_exposure": _dependency_component(analysis),
        "red_flags": _redflag_component(redflag_item),
        "thesis": _thesis_component(redflag_item),
        "analyst_comparison": _analyst_component(analysis),
        "liquidity_costs": _liquidity_component(listing_positions[0] if listing_positions else None),
        "method_dispersion": _method_dispersion(valuation),
    }
    available = sum(1 for row in components.values() if row.get("state") == AVAILABLE)
    partial = sum(1 for row in components.values() if row.get("state") == PARTIAL)
    unavailable = sum(1 for row in components.values() if row.get("state") == UNAVAILABLE)
    applicable = available + partial + unavailable

    listings = []
    valuation_currency = valuation.get("valuation_currency")
    for position in listing_positions:
        price = _num(position.get("market_price"))
        listing_currency = position.get("currency")
        currency_mismatch = bool(valuation_currency and listing_currency and str(valuation_currency).upper() != str(listing_currency).upper())
        base_value = None if (valuation_withheld or currency_mismatch) else _num(valuation.get("base_value_per_share"))
        listings.append(
            {
                "lot_id": position.get("lot_id"),
                "listing_id": position.get("listing_id"),
                "symbol": position.get("symbol"),
                "exchange": position.get("exchange"),
                "currency": position.get("currency"),
                "market_price": price,
                "price_date": position.get("price_date"),
                "price_source": position.get("price_source"),
                "quantity": position.get("quantity"),
                "market_value_base": position.get("market_value_base"),
                "nontradable": position.get("nontradable"),
                "adr_ratio": position.get("adr_ratio"),
                "valuation_currency": valuation.get("valuation_currency"),
                "price_vs_intrinsic_pct": ((base_value / price - 1.0) if base_value and price else None),
                "valuation_comparison_withheld": bool(valuation_withheld or currency_mismatch),
                "valuation_comparison_reason": ("diagnostic_valuation_not_publishable" if valuation_withheld else ("listing_currency_differs_from_valuation_currency" if currency_mismatch else None)),
                "note": (
                    "Intrinsic valuation comparison withheld: diagnostic valuation is not publishable."
                    if valuation_withheld
                    else (
                        (
                            "Intrinsic valuation comparison withheld: listing currency differs from valuation "
                            "currency and no verified currency/ADR conversion is available; issuer research reused "
                            "without transferring price."
                        )
                        if currency_mismatch
                        else "Listing-specific price/currency/adr ratio preserved; issuer research reused."
                    )
                ),
            }
        )
    _blocker_explanations = list(eligibility.get("blocker_explanations") or [])
    # NOTE (WP0/main coordination): identity_status="unverified" is the
    # upstream default for every record without a validated resolved-identity
    # record (resolve_positions), so it is surfaced (identity_unverified)
    # but does not by itself block eligibility here.  Ticker-only
    # cross-venue mappings (e.g. unresolved NOV/MC) must be marked upstream
    # as conflicts (or an explicit unavailable identity stage) for the
    # quarantine above to engage; see identity_quarantine().unverified.
    if identity_quarantined and quarantine.get("conflict_code") not in {
        str(row.get("code")) for row in _blocker_explanations if isinstance(row, dict)
    }:
        _blocker_explanations = [
            {
                "code": quarantine.get("conflict_code") or "identity_conflict",
                "category": "identity",
                "summary": "Issuer identity is quarantined; position-level research reuse is blocked until verified.",
                "why_it_blocks": (
                    "Company research may be replayed on the company security, but position-level coverage and "
                    "valuation-driven allocation must not be inferred until issuer, exchange, currency, class and "
                    "ADR/ADS ratio are verified against the held listing."
                ),
                "minimum_additional_evidence": ["verify issuer, exchange, currency, class and ADR/ADS ratio against the held listing"],
                "affected_decisions": ["publication", "allocation", "manual_review"],
            },
            *_blocker_explanations,
        ]
    _derived_outcome = derive_outcome(
        analysis,
        publication=publication,
        identity_status="conflict" if identity_quarantined else (quarantine.get("identity_status") or None),
    )
    return {
        "portfolio_id": portfolio_id,
        "issuer_id": issuer.get("issuer_id") if issuer else issuer,
        "ticker": issuer.get("ticker") if issuer else None,
        "issuer_name": issuer.get("name") if issuer else None,
        "analysis_ticker": analysis.get("ticker"),
        "as_of": analysis.get("as_of"),
        "base_currency": base_currency,
        "valuation_currency": valuation.get("valuation_currency"),
        "price_currency": market.get("price_currency"),
        "components": components,
        "coverage": {
            "available": available,
            "partial": partial,
            "unavailable": unavailable,
            "applicable": applicable,
            "ratio": round((available + 0.5 * partial) / applicable, 4) if applicable else None,
        },
        "expected_returns": scenarios,
        "expected_return_bounded": expected,
        "diagnostic_expected_return": diagnostic_expected,
        "research_eligible": issuer.get("research_eligible") if isinstance(issuer, dict) else None,
        "identity_status": quarantine.get("identity_status"),
        "identity_quarantined": identity_quarantined,
        "identity_unverified": identity_unverified,
        "identity_conflict": quarantine.get("conflict"),
        "research_outcome": _derived_outcome["outcome"],
        "calculation_status": publication.get("calculation_status"),
        "publication_evidence": publication,
        "eligibility": {
            "valuation_available": valuation_available,
            # Affirmative evidence only: a missing legacy publication field is NOT publishable.
            "point_estimate_publishable": bool(publication["publishable"]),
            "conditional_valuation": bool(publication["conditional"] or eligibility.get("conditional_valuation", scenarios.get("conditional_valuation"))),
            "eligible_for_portfolio_risk_analysis": eligibility.get("eligible_for_portfolio_risk_analysis"),
            # WP0 quarantine: a conflicts-held position never gains allocation
            # eligibility from presentation-layer reuse of company research.
            "eligible_for_valuation_driven_allocation": False if identity_quarantined else eligibility.get("eligible_for_valuation_driven_allocation"),
            "manual_review_required": True if identity_quarantined else eligibility.get("manual_review_required"),
            "flags": eligibility.get("flags"),
            "blocker_explanations": _blocker_explanations,
            "decision_dimensions": eligibility.get("decision_dimensions") or {},
            "minimum_additional_evidence": eligibility.get("minimum_additional_evidence") or [],
            "adversarial_validation_summary": (eligibility.get("basis") or {}).get("adversarial_validation_summary") if isinstance(eligibility.get("basis"), dict) else None,
            "publication_evidence": publication,
        },
        "blocker_explanations": _blocker_explanations,
        "decision_dimensions": eligibility.get("decision_dimensions") or {},
        "minimum_additional_evidence": eligibility.get("minimum_additional_evidence") or [],
        "return_lifecycle": {
            "research_observations_available": bool(analysis),
            "diagnostic_valuation_available": bool(publication["has_valuation_calculation"]),
            "publishable_valuation_available": bool(publication["publishable"]),
            "company_specific_return_computable": bool((diagnostic_expected or {}).get("available") or expected.get("company_specific")),
            "company_specific_return_financially_supported": bool(publication["publishable"] and expected.get("company_specific") and expected.get("available")),
            "return_eligible_for_authoritative_optimization": bool(
                not identity_quarantined
                and publication["publishable"]
                and eligibility.get("eligible_for_valuation_driven_allocation") is True
                and expected.get("company_specific")
                and expected.get("available")
            ),
            "diagnostic_expected_return_present": diagnostic_expected is not None,
        },
        "listings": listings,
        "historical_market_data": components["historical_market_data"],
        "historical_observations": components["historical_market_data"].get("observations"),
        "note": "Reusable per-issuer assessment; a missing component is reported as unavailable, never as a healthy or neutral result.",
    }


def market_baseline_assessment(issuer: dict, positions: list[dict] | None, *, baseline_return: float, base_currency: str, reason: str, market_history: dict | None = None) -> dict:
    """Assessment for an issuer with no company analysis: explicit insufficiency, not fabrication."""
    fallback = market_baseline_fallback(baseline_return)
    history_component = _historical_market_data_component(market_history)
    quarantine = identity_quarantine(issuer if isinstance(issuer, dict) else {})
    return {
        "issuer_id": issuer.get("issuer_id") if issuer else issuer,
        "ticker": issuer.get("ticker") if issuer else None,
        "issuer_name": issuer.get("name") if issuer else None,
        "base_currency": base_currency,
        "status": "insufficient_evidence",
        "reason": reason,
        "components": {
            "intrinsic_valuation": _component(UNAVAILABLE, reason=reason),
            "listing_price": _component(AVAILABLE if positions else UNAVAILABLE, price=(positions[0].get("market_price") if positions else None)),
            "historical_market_data": history_component,
        },
        "expected_returns": {"status": "insufficient_evidence", "refusal_reason": reason, "confidence": "low", "fallback_basis": "market_baseline"},
        "expected_return_bounded": fallback,
        "diagnostic_expected_return": None,
        "research_eligible": issuer.get("research_eligible") if isinstance(issuer, dict) else None,
        "identity_status": quarantine.get("identity_status"),
        "identity_quarantined": bool(quarantine.get("quarantined")),
        "identity_unverified": bool(quarantine.get("unverified")),
        "identity_conflict": quarantine.get("conflict"),
        "research_outcome": "failed" if quarantine.get("quarantined") else ("excluded" if issuer and issuer.get("research_eligible") is False else ("failed" if issuer else "missing")),
        "calculation_status": "no_calculation",
        "publication_evidence": {"publishable": False, "withheld": False, "status": "no_valuation", "reason": reason, "calculation_status": "no_calculation", "typed_reasons": ["no_company_analysis"]},
        "eligibility": {
            "valuation_available": False,
            "point_estimate_publishable": False,
            "manual_review_required": True,
            "flags": ["no_company_analysis"],
            "blocker_explanations": [
                {
                    "code": "no_company_analysis",
                    "category": "evidence_gap",
                    "summary": "No company analysis is available for this issuer.",
                    "why_it_blocks": "Without a company analysis there is no publishable valuation, expected return or allocation basis; the holding keeps its current weight.",
                    "minimum_additional_evidence": [f"completed company analysis (research, reconciled financials and independent valuation); current reason: {reason}"],
                    "affected_decisions": ["publication", "expected_return", "allocation", "manual_review", "risk_analysis"],
                }
            ],
            "decision_dimensions": {
                "publication_decision": {"status": "withheld", "point_estimate_publishable": False, "reasons": ["no_company_analysis"]},
                "risk_and_manual_review": {"manual_review_required": True, "reasons": ["no_company_analysis"]},
                "expected_return_availability": {"status": "unavailable", "valuation_available": False, "point_estimate_publishable": False, "limits": ["no_company_analysis"]},
                "allocation_eligibility": {"eligible_for_valuation_driven_allocation": False, "blocking_codes": ["no_company_analysis"]},
            },
            "minimum_additional_evidence": [f"completed company analysis (research, reconciled financials and independent valuation); current reason: {reason}"],
        },
        "blocker_explanations": [
            {
                "code": "no_company_analysis",
                "category": "evidence_gap",
                "summary": "No company analysis is available for this issuer.",
                "why_it_blocks": "Without a company analysis there is no publishable valuation, expected return or allocation basis; the holding keeps its current weight.",
                "minimum_additional_evidence": [f"completed company analysis (research, reconciled financials and independent valuation); current reason: {reason}"],
                "affected_decisions": ["publication", "expected_return", "allocation", "manual_review", "risk_analysis"],
            }
        ],
        "decision_dimensions": {
            "publication_decision": {"status": "withheld", "point_estimate_publishable": False, "reasons": ["no_company_analysis"]},
            "risk_and_manual_review": {"manual_review_required": True, "reasons": ["no_company_analysis"]},
            "expected_return_availability": {"status": "unavailable", "valuation_available": False, "point_estimate_publishable": False, "limits": ["no_company_analysis"]},
            "allocation_eligibility": {"eligible_for_valuation_driven_allocation": False, "blocking_codes": ["no_company_analysis"]},
        },
        "minimum_additional_evidence": [f"completed company analysis (research, reconciled financials and independent valuation); current reason: {reason}"],
        "return_lifecycle": {
            "research_observations_available": False,
            "diagnostic_valuation_available": False,
            "publishable_valuation_available": False,
            "company_specific_return_computable": False,
            "company_specific_return_financially_supported": False,
            "return_eligible_for_authoritative_optimization": False,
            "diagnostic_expected_return_present": False,
        },
        "listings": [
            {
                "lot_id": p.get("lot_id"),
                "listing_id": p.get("listing_id"),
                "symbol": p.get("symbol"),
                "currency": p.get("currency"),
                "market_price": p.get("market_price"),
                "market_value_base": p.get("market_value_base"),
                "nontradable": p.get("nontradable"),
            }
            for p in positions or []
        ],
        "historical_market_data": history_component,
        "historical_observations": history_component.get("observations"),
        "note": "No company analysis is available; the holding is assessed as insufficient evidence and keeps its current weight. It is not a fabricated opportunity and is never auto-liquidated.",
    }


__all__ = [
    "AVAILABLE",
    "NOT_APPLICABLE",
    "PARTIAL",
    "UNAVAILABLE",
    "build_security_assessment",
    "market_baseline_assessment",
]
