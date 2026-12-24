"""Human-readable investment research report and consolidated comparison table."""

# ruff: noqa: E501
# pylint: disable=line-too-long

from __future__ import annotations


def _fmt(value, digits=2, suffix=""):
    if value is None:
        return "n/a"
    try:
        return f"{float(value):,.{digits}f}{suffix}"
    except (TypeError, ValueError):
        return str(value)


def _pct(value, digits=1):
    if value is None:
        return "n/a"
    try:
        return f"{float(value):.{digits}f}%"
    except (TypeError, ValueError):
        return str(value)


def _claim_lines(claims, limit=6):
    lines = []
    for claim in (claims or [])[:limit]:
        if isinstance(claim, dict):
            statement = claim.get("statement") or claim.get("claim") or ""
            ids = claim.get("evidence_ids") or []
            if statement:
                lines.append(f"- {statement}" + (f" _(evidence: {', '.join(str(i) for i in ids[:4])})_" if ids else ""))
    return lines


def _ai_claims(research: dict, role: str, limit=5):
    role_payload = ((research.get("ai_roles") or {}).get("outputs") or {}).get(role) or {}
    return _claim_lines(role_payload.get("claims"), limit=limit)


def _list_text(values, limit=4):
    """Render a list/str compactly without dumping a raw Python repr of nested structures."""
    if not values:
        return "none"
    if isinstance(values, str):
        return values
    items = list(values)
    rendered = [str(item) if not isinstance(item, (dict, list)) else str(item.get("name") or item.get("metric") or item.get("evidence_id") or item) for item in items[:limit]]
    suffix = f" (+{len(items) - limit} more)" if len(items) > limit else ""
    return "; ".join(rendered) + suffix


def _scenario_contributions_text(contributions) -> str:
    """Summarise per-scenario dependency contributions as readable 'scenario=x' pairs."""
    if not isinstance(contributions, dict) or not contributions:
        return "none"
    parts = []
    for scenario, row in contributions.items():
        value = row.get("sum_base", row.get("base")) if isinstance(row, dict) else row
        parts.append(f"{scenario}={_fmt(value, 2)}")
    return ", ".join(parts)


def _sector_cycle_summary(sec_cycle: dict) -> str:
    """Readable sector/cycle summary instead of a raw shared-conditions dict dump."""
    if not sec_cycle:
        return "sector/cycle context unavailable"
    parts = []
    for key in ("sector", "subsector", "cyclical_position", "cycle_position", "summary"):
        if sec_cycle.get(key):
            parts.append(f"{key.replace('_', ' ')}: {sec_cycle[key]}")
    macro = sec_cycle.get("macro_summary")
    if isinstance(macro, dict) and macro:
        bits = []
        for key, label in (
            ("headline_cpi_yoy", "CPI YoY"),
            ("core_cpi_yoy", "core CPI YoY"),
            ("unemployment_rate", "unemployment"),
            ("curve_10y_2y", "10y-2y"),
            ("hy_credit_spread", "HY spread"),
        ):
            item = macro.get(key)
            if isinstance(item, dict) and item.get("value") is not None:
                value = item.get("yoy") if key.endswith("_yoy") and item.get("yoy") is not None else item.get("value")
                unit = "%" if key.endswith("_yoy") or key == "unemployment_rate" else ""
                bits.append(f"{label} {value:.2f}{unit} ({str(item.get('date'))[:10]})" if isinstance(value, (int, float)) else f"{label} {value}")
        if bits:
            parts.append("macro: " + ", ".join(bits))
    source = sec_cycle.get("conditions_source")
    status = sec_cycle.get("conditions_status")
    if source:
        parts.append(f"conditions source: {source}" + (f" ({status})" if status else ""))
    shared = sec_cycle.get("shared_conditions")
    if isinstance(shared, dict) and shared:
        parts.append("shared conditions: " + _list_text([f"{k}={v}" for k, v in shared.items()]))
    elif shared:
        parts.append(str(shared)[:300])
    return "; ".join(parts) if parts else "sector/cycle context unavailable"


def render_company_report(result: dict) -> str:  # pylint: disable=too-many-locals,too-many-branches,too-many-statements
    """Render one company's complete investment research report as Markdown text."""
    ticker = result.get("ticker")
    identity = result.get("identity") or {}
    market = result.get("market") or {}
    valuation = result.get("valuation") or {}
    model = result.get("valuation_model") or {}
    research = result.get("research") or {}
    dependencies = result.get("dependencies") or {}
    peers = result.get("peers") or {}
    confidence = result.get("confidence") or result.get("valuation_model", {}).get("uncertainty_confidence") or {}
    claims_bounds = result.get("claim_bounds") or {}
    adversarial = (result.get("forecast") or {}).get("adversarial_review") or {}
    economic = (result.get("forecast") or {}).get("economic_validation") or {}
    fq = result.get("financial_data_quality") or {}
    external = result.get("external_analyst_comparison") or {}
    external_diff = (external.get("comparison") or {}).get("difference") or {}
    frozen = result.get("frozen_valuation") or {}
    horizon = int(result.get("horizon_years") or 5)
    lines = [f"# Investment Research Report — {identity.get('name') or ticker} ({ticker})", ""]
    lines.append(
        f"**As of:** {result.get('as_of')} | **Price:** {_fmt(market.get('price'), 2)} {market.get('price_currency')} | "
        f"**Valuation currency:** {result.get('profile', {}).get('valuation_currency')} | **Base intrinsic value:** "
        f"{_fmt(result.get('base_value_per_share_published'), 2)} | **Upside/(downside):** {_pct(valuation.get('base_upside_downside_pct'))} | "
        f"**Confidence:** {confidence.get('confidence_label')}"
    )
    lines.append(
        f"**Point-in-time observation:** market snapshot {result.get('point_in_time', {}).get('market_retrieved_at')} "
        f"({result.get('point_in_time', {}).get('status')}); requested cutoff {result.get('point_in_time', {}).get('requested_as_of')}"
    )
    lines.append(f"**Research depth:** {result.get('research_depth')} | **Horizon:** {result.get('horizon_years')} years | **Frozen fingerprint:** `{frozen.get('fingerprint')}`")
    status = result.get("analysis_status") or {}
    fresh = fq.get("financial_freshness") or {}
    coverage = (result.get("redflag_consequences") or {}).get("coverage") or {}
    lines.append(
        f"**Analysis status:** {status.get('label') or status.get('status') or 'unknown'} — {status.get('reason') or ''} | "
        f"**Financial freshness:** {fresh.get('status') or 'n/a'} (anchor {fresh.get('anchor_period_end') or 'n/a'}) | "
        f"**Red-flag coverage:** {_pct((coverage.get('assessed_fraction') or 0) * 100 if coverage.get('assessed_fraction') is not None else None)}"
    )
    lines.append("")

    # Executive thesis
    lines.append("## Executive investment thesis")
    synthesis = _ai_claims(research, "synthesis", 5) or _claim_lines(research.get("business_model", {}).get("claims"), 4)
    base = result.get("base_value_per_share_published")
    if base is not None:
        _vr = model.get("valuation_range") or {}
        _plaus = _vr.get("plausible_range") or {}
        _range_text = (
            f"{_fmt(_plaus.get('low'), 2)}-{_fmt(_plaus.get('high'), 2)} (combined plausible range incl. sensitivities and claim bounds)"
            if _plaus.get("low") is not None
            else f"{_fmt(_vr.get('low'), 2)}-{_fmt(_vr.get('high'), 2)} (scenarios/methods)"
        )
        lines.append(
            f"Internal independent base value is **{_fmt(base, 2)} {result.get('profile', {}).get('valuation_currency')} per share**, "
            f"versus reference price {_fmt(market.get('price'), 2)} ({_pct(valuation.get('base_upside_downside_pct'))} base case). "
            f"Plausible value range: {_range_text}."
        )
    else:
        lines.append(
            f"**Point estimate refused:** {', '.join(result.get('point_estimate_refusal_reasons') or [])}; conditional analytic value {_fmt(result.get('base_value_per_share_conditional'), 2)} is withheld from publication pending bounded data."
        )
    if synthesis:
        lines.extend(synthesis)
    else:
        lines.append(
            f"{identity.get('name')} is classified as {research.get('business_model', {}).get('classification')}; "
            f"latest revenue is {_fmt((research.get('financial_position', {}).get('facts') or {}).get('revenue'), 1)} "
            f"{result.get('financial_data_quality', {}).get('reporting_currency')}_m with operating margin "
            f"{_pct(((research.get('financial_position', {}).get('metrics') or {}).get('operating_margin') or 0) * 100 if (research.get('financial_position', {}).get('metrics') or {}).get('operating_margin') is not None else None)}."
        )
    lines.append("")
    lines.append("### Strongest counter-thesis")
    if adversarial.get("strongest_counter_thesis"):
        lines.append(adversarial["strongest_counter_thesis"])
    else:
        lines.append("No adversarial counter-thesis returned; review material challenges, red flags and scenario limitations below as the counter-case.")
    for challenge in adversarial.get("material_challenges", [])[:4]:
        lines.append(f"- **{challenge.get('severity', 'medium')} risk — {challenge.get('assumption_metric')}:** {challenge.get('challenge')}")
    lines.append("")

    # Financial position
    lines.append("## Current financial position")
    fp = research.get("financial_position") or {}
    facts = fp.get("facts") or {}
    metrics = fp.get("metrics") or {}
    lines.append(
        f"- SEC anchor period: {fq.get('annual_report_date')} (`{fq.get('anchor_basis')}`); reporting currency {fq.get('reporting_currency')}; valuation currency {result.get('profile', {}).get('valuation_currency')}."
    )
    lines.append(
        f"- Revenue {_fmt(facts.get('revenue'), 1)}; operating income {_fmt(facts.get('operating_income'), 1)}; net income {_fmt(facts.get('net_income'), 1)}; "
        f"operating cash flow {_fmt(facts.get('operating_cash_flow'), 1)}; capex {_fmt(facts.get('capex'), 1)}; total debt {_fmt(facts.get('total_debt'), 1)}; "
        f"cash & investments {_fmt(facts.get('cash_and_equivalents'), 1)}; equity {_fmt(facts.get('equity'), 1)}."
    )
    lines.append(
        f"- Margins/ratios: operating margin {_pct((metrics.get('operating_margin') or 0) * 100 if metrics.get('operating_margin') is not None else None)}; "
        f"net margin {_pct((metrics.get('net_margin') or 0) * 100 if metrics.get('net_margin') is not None else None)}; "
        f"FCF margin {_pct((metrics.get('fcf_margin') or 0) * 100 if metrics.get('fcf_margin') is not None else None)}; "
        f"capex/revenue {_pct((metrics.get('capex_intensity') or 0) * 100 if metrics.get('capex_intensity') is not None else None)}; debt/assets {_pct((metrics.get('debt_to_assets') or 0) * 100 if metrics.get('debt_to_assets') is not None else None)}."
    )
    interim = fq.get("interim_reconciliation") or {}
    lines.append(
        f"- Interim/TTM reconciliation: available={interim.get('available')}, latest quarter={((interim.get('latest_quarter') or {}).get('date'))}, "
        f"TTM revenue={_fmt(((interim.get('ttm') or {}).get('revenue_m')), 1)}, TTM operating income={_fmt(((interim.get('ttm') or {}).get('operating_income_m')), 1)}, "
        f"TTM supersedes annual={interim.get('ttm_supersedes_annual')}; subsequent filings captured={len(fq.get('subsequent_filings') or [])}."
    )
    annual_recon = fq.get("annual_reconciliation") or {}
    if annual_recon.get("rows"):
        lines.append(
            "- Annual SEC/FMP reconciliation: " + "; ".join(f"{r['metric']} SEC {_fmt(r.get('sec_m'), 1)} vs FMP {_fmt(r.get('fmp_m'), 1)} [{r.get('status')}]" for r in annual_recon["rows"][:6])
        )
    if fq.get("alternative_sources", {}).get("fallback_fields"):
        lines.append("- Alternative-source claim fills: " + "; ".join(f"{row['field']}={_fmt(row.get('value_m'), 1)} ({row['source']})" for row in fq["alternative_sources"]["fallback_fields"][:8]))
    lines.append(
        f"- FX translation: {result.get('fx_translation', {}).get('label')} {result.get('fx_translation', {}).get('rate')} "
        f"({result.get('fx_translation', {}).get('source')}, observation {result.get('fx_translation', {}).get('observation_date')}); "
        f"ADS/listing ratio estimate {result.get('ads_ratio_estimate', {}).get('ratio')} ({result.get('ads_ratio_estimate', {}).get('status')})."
    )
    lines.append(
        f"- Claim bridge: base assumes unresolved items zero, marked conditional; bounded equity range {_fmt(claims_bounds.get('low_value_per_share'), 2)}-{_fmt(claims_bounds.get('high_value_per_share'), 2)} per share "
        f"(claim upper bound {_fmt(claims_bounds.get('total_claim_bound'), 1)} {result.get('profile', {}).get('valuation_currency')}_m; omitted-asset bound {_fmt(claims_bounds.get('total_asset_bound'), 1)})."
    )
    if claims_bounds.get("unresolved_items"):
        lines.append(f"- Unresolved/bounded claim items: {', '.join(claims_bounds['unresolved_items'])}. Method: {claims_bounds.get('method')}")
        for row in (*claims_bounds.get("claim_bounds", []), *claims_bounds.get("asset_bounds", []), *claims_bounds.get("unbounded_items", [])):
            lines.append(f"  - {row.get('item')} ({row.get('role')}): bound {_fmt(row.get('bound'), 1)} — {row.get('basis')}")
    lines.append("")

    # Positioning and moat
    lines.append("## Economic and competitive positioning")
    bm = research.get("business_model") or {}
    lines.append(f"- Classification: **{bm.get('classification')}**; business tags: {', '.join(bm.get('tags') or []) or 'n/a'}.")
    lines.extend(_ai_claims(research, "business_model", 4))
    lines.extend(_ai_claims(research, "segments_and_moat", 4))
    geo = research.get("geopolitical_and_regulatory_exposure") or {}
    if geo.get("risk_evidence"):
        lines.append("- Geopolitical/regulatory evidence: " + "; ".join(f"{item['evidence_id']}: {item['text'][:160]}" for item in geo["risk_evidence"][:4]))
    sec_cycle = research.get("sector_and_cycle") or {}
    lines.append(f"- Macro/sector context: {_sector_cycle_summary(sec_cycle)}")
    lines.append("")

    # Management
    lines.append("## Management assessment")
    mgmt = research.get("management_and_governance") or {}
    lines.extend(_ai_claims(research, "financials_management_guidance", 5))
    if not _ai_claims(research, "financials_management_guidance", 1):
        lines.append(f"Management/governance evidence excerpts acquired: {mgmt.get('guidance_evidence_count', 0)}; AI management assessment unavailable or failed grounding validation.")
    lines.append(f"- Governance/guidance evidence IDs: {', '.join(mgmt.get('guidance_evidence_ids') or []) or 'none'}")
    lines.append("")

    # Guidance accuracy
    lines.append("## Management guidance and historical accuracy")
    guidance = research.get("management_guidance_and_accuracy") or {}
    lines.append(f"- Guidance/outlook evidence records: {guidance.get('guidance_evidence_count', 0)}; IDs: {', '.join(guidance.get('guidance_evidence_ids') or []) or 'none'}.")
    lines.append(
        f"- Historical revenue CAGR: {_pct((guidance.get('historical_indicators') or {}).get('revenue_cagr', 0) * 100 if (guidance.get('historical_indicators') or {}).get('revenue_cagr') is not None else None)}; "
        f"operating margin history average: {_pct((economic.get('history_anchors') or {}).get('operating_margin_avg', 0) * 100 if (economic.get('history_anchors') or {}).get('operating_margin_avg') is not None else None)}; "
        f"capex/revenue history median: {_pct((economic.get('history_anchors') or {}).get('capex_pct_revenue_median', 0) * 100 if (economic.get('history_anchors') or {}).get('capex_pct_revenue_median') is not None else None)}."
    )
    lines.append(f"- Limitation: {guidance.get('limitation')}")
    lines.append("")

    # Peers
    lines.append("## Peer comparisons")
    lines.append(f"- Discovery: {peers.get('discovery_method')}")
    for basket_name, basket in (peers.get("baskets") or {}).items():
        med = basket.get("median") or {}
        lines.append(
            f"- **{basket_name}:** included {basket.get('included')} (count {basket.get('count')}, adequate={basket.get('adequate')}); "
            f"median EV/EBITDA {_fmt(med.get('ev_ebitda'), 1)}x, EV/EBIT {_fmt(med.get('ev_ebit'), 1)}x, P/E {_fmt(med.get('pe'), 1)}x, "
            f"revenue CAGR {_pct((med.get('revenue_cagr') or 0) * 100 if med.get('revenue_cagr') is not None else None)}, operating margin {_pct((med.get('operating_margin') or 0) * 100 if med.get('operating_margin') is not None else None)}, capex/revenue {_pct((med.get('capex_pct_revenue') or 0) * 100 if med.get('capex_pct_revenue') is not None else None)}."
        )
    for ticker_peer, row in sorted((peers.get("peer_metrics") or {}).items()):
        lines.append(
            f"  - {ticker_peer} ({row.get('name')}): period {row.get('period_end')}, {row.get('accounting_standard')}, revenue {_fmt(row.get('revenue_m'), 1)} USD_m, "
            f"op margin {_pct((row.get('operating_margin') or 0) * 100 if row.get('operating_margin') is not None else None)}, EV/EBITDA {_fmt(row.get('ev_ebitda'), 1)}x, "
            f"period drift {row.get('period_compatibility_days')}d, warnings {row.get('comparability_warnings') or []}"
        )
    peer_methods = [m for m in valuation.get("methods", []) if m.get("template_id") == "peer_valuation"]
    for m in peer_methods:
        if m.get("applicable", True):
            lines.append(f"- Peer valuation method: {_fmt((m.get('outputs') or {}).get('value_per_share'), 2)} per share (range {m.get('outputs', {}).get('value_per_share_range')}).")
        else:
            lines.append(f"- Peer valuation refused: {m.get('refusal_reasons')}")
    lines.append("")

    # Dependencies
    lines.append("## Economic dependency analysis")
    summary = result.get("dependency_summary") or {}
    coverage = dependencies.get("coverage") or {}
    lines.append(
        f"- Lifecycle: discovered {summary.get('discovered_edges')}, validated/accepted {summary.get('validated_edges', summary.get('accepted_edges'))}, quantified {summary.get('quantitative_edges')}, qualitative/unquantified {summary.get('qualitative_edges')}; "
        f"compiled active {summary.get('compiled_active_dependencies')} (quantitative {summary.get('compiled_active_quantitative_dependencies')}); "
        f"affecting financial statements {summary.get('dependencies_affecting_financial_statements')}; actually affecting valuation {summary.get('dependencies_affecting_valuation')}; planner rounds {summary.get('research_rounds')}."
    )
    lines.append(f"- Stopping reasons: {summary.get('stopping_reasons')}")
    lines.append(
        f"- Shared-factor reuse: {coverage.get('factor_reuse_ids')} (shared registry factors: {dependencies.get('registry_factor_count')}; unique shared keys: {len(dependencies.get('shared_factor_keys') or [])}); "
        f"compiled active quantitative affecting valuation: {summary.get('compiled_active_quantitative_affecting_valuation')}."
    )
    for dep in (dependencies.get("dependencies") or [])[:12]:
        lifecycle = dep.get("lifecycle") or {}
        lines.append(
            f"- **{dep.get('financial_line')}** ← {dep.get('cause_id')} via {dep.get('estimation_method')} ({'quantified' if dep.get('quantified') else 'unquantified/refused'}; direction {dep.get('direction')}/{dep.get('direction_status')}): {dep.get('mechanism')} "
            f"[compiled active {lifecycle.get('compiled_active')}; statements {lifecycle.get('affects_financial_statements')}; valuation {lifecycle.get('affects_valuation')}; "
            f"superseded by {lifecycle.get('superseded_by_edge_id')}; scenario contributions {_scenario_contributions_text(dep.get('scenario_contributions'))}; missing {_list_text(dep.get('missing_information'))}]"
        )
    if dependencies.get("graph_reconciliation"):
        recon = dependencies["graph_reconciliation"]
        if recon.get("duplicates_removed"):
            lines.append(
                "- Dependency reconciliation: "
                + "; ".join(f"{item.get('classification')}: dropped {item.get('dropped_edge_id')} → kept {item.get('kept_edge_id')}" for item in recon["duplicates_removed"][:10])
            )
        if recon.get("overlap_resolutions"):
            lines.append(
                "- Overlapping economic effects: "
                + "; ".join(
                    f"{item.get('overlap_group')}: dropped {item.get('dropped_edge_ids')} → kept {item.get('kept_edge_ids')} ({item.get('reason')})" for item in recon["overlap_resolutions"][:10]
                )
            )
    if dependencies.get("qualitative_dependencies"):
        lines.append(f"- Unquantified/qualitative dependencies: {dependencies['qualitative_dependencies'][:5]}")
    if result.get("isolated_factor_valuations"):
        lines.append("- Isolated single-factor dependency path (generic overlays held at zero):")
        for factor_id, impact in result["isolated_factor_valuations"].items():
            iv = impact.get("intrinsic_value_per_share") or {}
            ff = impact.get("forecast_fcff") or {}
            lines.append(
                f"  - {factor_id}: {impact.get('status') or 'evaluated'}; edges {', '.join(str(c.get('edge_id')) for c in (impact.get('dependency_edges') or [])[:3]) or 'none'}; "
                f"year-1 FCFF {_fmt(ff.get('base_year1'), 2)} → {_fmt(ff.get('shocked_year1'), 2)} (Δ {_fmt(ff.get('delta_year1'), 2)}); "
                f"value/share {_fmt(iv.get('base'), 2)} → {_fmt(iv.get('shocked'), 2)} (Δ {_fmt(iv.get('value_change'), 2)}); dependency_only={impact.get('dependency_only')}."
            )
    if result.get("dependency_value_impacts"):
        lines.append("- Shared-scenario valuation changes (labeled by actual transmission source):")
        for sid, impact in result["dependency_value_impacts"].items():
            lines.append(
                f"  - {sid}: {_fmt(impact.get('value_delta_per_share'), 2)} per share ({_pct(impact.get('value_change_pct'))}), channels {impact.get('channels_modeled')}; "
                f"dependency_only={impact.get('dependency_only')}; generic_overlay_applied={impact.get('generic_overlay_applied')}; source {impact.get('dependency_schedule_source')}"
            )
    lines.append("")

    # Cost of capital reliability
    cc = model.get("cost_of_capital") or result.get("cost_of_capital") or {}
    vr = result.get("valuation_reliability") or model.get("valuation_reliability") or {}
    checks = vr.get("checks") or {}
    detail = cc.get("company_beta_detail") or {}
    lines.append("## Cost of capital and terminal reliability")
    lines.append(
        f"- Beta: selected {_fmt(cc.get('selected_beta'), 4)} (company input {_fmt(cc.get('company_beta'), 4)}; raw company beta {_fmt(detail.get('raw_beta'), 4)}; "
        f"source {detail.get('source')}; window {detail.get('window')}; observations {detail.get('observations')}; correlation {_fmt(detail.get('correlation'), 3)}; reliability {detail.get('reliability') or (cc.get('beta_reliability') or {}).get('status')})."
    )
    lines.append(f"- Beta selection: {detail.get('selection_basis') or cc.get('beta_selection_basis')}; uncertainty range {detail.get('uncertainty_range') or cc.get('beta_uncertainty_range')}.")
    lines.append(
        f"- WACC {_pct((cc.get('wacc') or 0) * 100 if cc.get('wacc') is not None else None)}; COE {_pct((cc.get('cost_of_equity') or 0) * 100 if cc.get('cost_of_equity') is not None else None)}; country CRP {_pct((cc.get('country_risk_premium_weighted') or 0) * 100 if cc.get('country_risk_premium_weighted') is not None else None)} ({cc.get('country_exposure_basis')})."
    )
    lines.append(
        f"- Reliability: {vr.get('status')}; WACC-terminal growth spread {_pct((checks.get('wacc_minus_terminal_growth') or 0) * 100 if checks.get('wacc_minus_terminal_growth') is not None else None)}; "
        f"terminal share {_pct((checks.get('terminal_value_share') or 0) * 100 if checks.get('terminal_value_share') is not None else None)}; "
        f"WACC +1pp value change {_pct((checks.get('wacc_plus_1pp_relative_change') or 0) * 100 if checks.get('wacc_plus_1pp_relative_change') is not None else None)}; "
        f"g +0.5pp value change {_pct((checks.get('terminal_growth_0_5pp_relative_change') or 0) * 100 if checks.get('terminal_growth_0_5pp_relative_change') is not None else None)}; refusal reasons {vr.get('refusal_reasons')}."
    )
    lines.append("")

    # Scenarios and forecast
    lines.append("## Scenario-specific forecasts and financial statements")
    for sid, row in (model.get("scenarios") or {}).items():
        fin = row.get("financial_estimates") or {}
        first = (fin.get("year_1") or {}) if isinstance(fin, dict) else {}
        last = (fin.get("year_5") or {}) if isinstance(fin, dict) else {}
        lines.append(
            f"- **{row.get('scenario_label') or sid}** [`{sid}`] — factor direction: {row.get('factor_direction') or 'generic/base'}; company outcome: **{row.get('company_outcome_class') or 'not_classified'}**; "
            f"value {_fmt(row.get('value_per_share'), 2)} ({_pct(row.get('upside_downside_pct'))} vs market; Δ {_fmt(row.get('value_change_vs_base_per_share'), 2)} vs base); type={row.get('scenario_type')}; "
            f"company-level bear/bull: {row.get('is_comprehensive_company_level_bear_bull')}; channels modeled {row.get('channels_modeled')}; omitted {row.get('channels_omitted')}; "
            f"year1 revenue/EBIT {_fmt(first.get('revenue'), 1)}/{_fmt(first.get('ebit'), 1)}; final revenue/EBIT {_fmt(last.get('revenue'), 1)}/{_fmt(last.get('ebit'), 1)}."
        )
    lines.append(
        "- Scenario interpretation: shared macro scenarios are factor-direction scenarios with consistent factor realizations across companies; their company-level economic outcome depends on company exposures and may invert relative to the macro label (for example, an airline can benefit from lower oil prices in a global contraction). "
        "They are not mechanically reordered and are distinct from isolated single-factor sensitivities in the dependency section."
    )
    base_assumption_rows = [
        row for row in (result.get("forecast") or {}).get("assumptions", []) if row.get("metric") in {"revenue_growth", "ebit_margin", "capex_pct_revenue", "nwc_pct_incremental_revenue"}
    ][:6]
    lines.append("- Base assumptions: " + "; ".join(f"{row['metric']}=" + ",".join(f"{v:.4f}" for v in row["values"][:horizon]) for row in base_assumption_rows))
    lines.append(
        f"- Terminal assumptions: terminal growth {_pct((result.get('forecast', {}).get('assumptions_fixture') or {}).get('terminal_growth', 0) * 100 if (result.get('forecast', {}).get('assumptions_fixture') or {}).get('terminal_growth') is not None else None)}, "
        f"terminal ROIC {_pct((result.get('forecast', {}).get('assumptions_fixture') or {}).get('terminal_roi', 0) * 100 if (result.get('forecast', {}).get('assumptions_fixture') or {}).get('terminal_roi') is not None else None)}, "
        f"terminal margin {_pct((result.get('forecast', {}).get('assumptions_fixture') or {}).get('terminal_margin', 0) * 100 if (result.get('forecast', {}).get('assumptions_fixture') or {}).get('terminal_margin') is not None else None)}; terminal value share {_pct((model.get('terminal_value_dependence') or {}).get('terminal_value_share', 0) * 100 if (model.get('terminal_value_dependence') or {}).get('terminal_value_share') is not None else None)}."
    )
    lines.append("")

    # Valuation ranges
    lines.append("## Independent valuation ranges and methods")
    vr = model.get("valuation_range") or {}
    lines.append(f"- Scenario/method range: low {_fmt(vr.get('low'), 2)}, base {_fmt(vr.get('base'), 2)}, high {_fmt(vr.get('high'), 2)}; basis: {vr.get('basis')}.")
    sens = vr.get("sensitivity_range") or {}
    if sens.get("low") is not None:
        lines.append(
            f"- Determination sensitivity range: {_fmt(sens.get('low'), 2)}-{_fmt(sens.get('high'), 2)} ({sens.get('count')} one-at-a-time perturbations; deterministic, not a statistical confidence interval)."
        )
    plaus = vr.get("plausible_range") or {}
    if plaus.get("low") is not None:
        lines.append(
            f"- Combined plausible range (scenarios + methods + claim bounds + sensitivities): {_fmt(plaus.get('low'), 2)}-{_fmt(plaus.get('high'), 2)}. Reconciliation: {plaus.get('reconciliation')}"
        )
    if vr.get("claim_bound_low") is not None or vr.get("claim_bound_high") is not None:
        lines.append(f"- Claim-bound endpoints (included in combined range): {_fmt(vr.get('claim_bound_low'), 2)} to {_fmt(vr.get('claim_bound_high'), 2)}.")
    for m in valuation.get("methods", []):
        lines.append(
            f"- {m.get('template_id')} (applicable={m.get('applicable', True)}): value {_fmt((m.get('outputs') or {}).get('value_per_share'), 2)}; warnings {m.get('warnings')}; refusal {m.get('refusal_reasons')}"
        )
    lines.append("")

    # Market implied and reverse
    lines.append("## Market-implied expectations and reverse valuation")
    lines.append(f"- Reverse DCF: {valuation.get('reverse_dcf')}")
    lines.append(f"- Market-implied: {valuation.get('market_implied')}")
    lines.append(f"- Sensitivities: {list((model.get('sensitivities') or {}).keys())}")
    lines.append("")

    # External comparison
    lines.append("## External analyst comparison")
    lines.append(
        f"- Frozen before external retrieval: {external.get('retrieved_after_internal_freeze')} (freeze at {result.get('freeze_order', {}).get('internal_frozen_at')}); fingerprint `{frozen.get('fingerprint')}`."
    )
    lines.append(
        f"- External target consensus {_fmt(external_diff.get('external_target_consensus'), 2)}; internal vs external {_pct(external_diff.get('internal_vs_external_pct'))}; external grades consensus {(external_diff.get('external_grades_consensus'))}."
    )
    if external.get("raw", {}).get("warnings"):
        lines.append(f"- External-data warnings: {external['raw']['warnings']}")
    lines.append("")

    # Economic validation and red flags (7.2E service is authoritative)
    lines.append("## Economic validation, financial and management red flags")
    lines.append(
        f"- Economic validation: material departures {len(economic.get('material_departures') or [])}; revisions {len(economic.get('revisions') or [])}; peer medians {economic.get('peer_medians')}; guidance evidence {economic.get('guidance_evidence_count')}, capacity evidence {economic.get('capacity_evidence_count')}, pricing {economic.get('pricing_evidence_count')}, competitive {economic.get('competitive_evidence_count')}."
    )
    lines.append(f"- Forecast checks: {economic.get('forecast_checks')}; macro/sector checks: {economic.get('macro_sector_checks')}")
    _redflag = result.get("redflag_consequences") or {}
    _by_cause = _redflag.get("by_cause") or {}
    _cov = _redflag.get("coverage") or {}
    if _cov:
        lines.append(
            f"- 7.2E red-flag coverage: overall **{_cov.get('overall')}** (assessed {_pct((_cov.get('assessed_fraction') or 0) * 100 if _cov.get('assessed_fraction') is not None else None)}; "
            f"{_cov.get('applicable_rules')} applicable rules; counts {_cov.get('counts')})."
        )
    if isinstance(_by_cause, dict) and _by_cause:
        lines.append("- Authoritative 7.2E findings by cause (financial-data-quality, business-durability, management/governance, model-uncertainty):")
        for cause, row in _by_cause.items():
            lines.append(
                f"  - **{cause}**: findings {row.get('finding_count')}, actionable {row.get('actionable_count')}, max severity {row.get('max_severity')}/{row.get('max_materiality')}; "
                f"representative {row.get('representative_rule')}: {str(row.get('representative_statement') or '')[:160]}"
            )
    lines.extend(_ai_claims(research, "red_flags", 4))
    _legacy_flags = research.get("red_flags") or []
    if _legacy_flags:
        # Legacy heuristics are retained only as supplementary context; they are not authoritative and must
        # not compete with the service above. Shown compactly, not as competing conclusions.
        lines.append(
            "- Supplementary legacy heuristic diagnostics (non-authoritative; superseded by 7.2E where both apply): "
            + _list_text([f"{flag.get('name')}={flag.get('status')}" for flag in _legacy_flags[:8]])
        )
    lines.append("")

    # Confidence/uncertainty
    lines.append("## Confidence, uncertainty and evidence quality")
    lines.append(f"- Overall confidence: **{confidence.get('confidence_label')}** ({confidence.get('overall_score_0_100')}/100).")
    for category, row in (confidence.get("category_assessment") or {}).items():
        lines.append(f"- {category}: {row.get('label')} ({row.get('score')}/100) — {row.get('issues')}")
    lines.append(f"- Dominant uncertainty inputs: {confidence.get('dominant_uncertainty_inputs')}")
    lines.append(f"- Attractiveness note: {confidence.get('investment_attractiveness_note')}")
    lines.append(f"- Uncertainty interval note: {confidence.get('uncertainty_interval_note')}")
    if result.get("ai_stability"):
        st = result["ai_stability"]
        lines.append(
            f"- AI generation stability ({st.get('runs_completed')} runs): base value dispersion mean {_fmt((st.get('value_dispersion') or {}).get('mean'), 2)}, "
            f"min {_fmt((st.get('value_dispersion') or {}).get('min'), 2)}, max {_fmt((st.get('value_dispersion') or {}).get('max'), 2)}, "
            f"relative range {_pct(((st.get('value_dispersion') or {}).get('relative_range_to_mean') or 0) * 100)}; "
            f"material unstable metrics {st.get('material_unstable_metrics')}; drivers {st.get('instability_drivers')}; "
            f"deterministic replay reproducible={st.get('deterministic_replay', {}).get('replay_reproducible')}."
        )
    lines.append("")

    # Eligibility
    eligibility = result.get("eligibility") or {}
    if eligibility:
        lines.append("## Research capability and eligibility statuses")
        for key in (
            "research_available",
            "financially_reconciled",
            "valuation_available",
            "conditional_valuation",
            "eligible_for_portfolio_risk_analysis",
            "eligible_for_valuation_driven_allocation",
            "manual_review_required",
        ):
            lines.append(f"- {key}: **{eligibility.get(key)}**")
        lines.append(f"- Flags: {eligibility.get('flags') or []}")
        lines.append(f"- Basis: {eligibility.get('basis')}")
        lines.append("")

    # Invalidation conditions
    lines.append("## Conditions that would invalidate the thesis")
    if adversarial.get("invalidation_conditions"):
        for item in adversarial["invalidation_conditions"]:
            lines.append(f"- {item}")
    if economic.get("material_departures"):
        lines.append(f"- Evidence contradicting material assumption departures ({', '.join(d['metric'] for d in economic['material_departures'][:4])}) would require assumption reset.")
    if claims_bounds.get("unresolved_items"):
        lines.append(f"- Discovery of material unrecorded claims ({', '.join(claims_bounds['unresolved_items'])}) above bounded assumptions would lower equity value.")
    if not adversarial.get("invalidation_conditions"):
        lines.append("- Evidence contradicting the historical/peer-anchored forecast, funding/capacity constraints, or regulatory/competitive shocks would invalidate the base case.")
    lines.append("")

    # Evidence/provenance and limitations
    lines.append("## Evidence, provenance, interventions and limitations")
    ev_summary = result.get("evidence_summary") or {}
    lines.append(
        f"- Evidence register: {ev_summary.get('total_records')} records; kinds {ev_summary.get('by_kind')}; unique source URLs {ev_summary.get('unique_source_urls')}; providers {ev_summary.get('unique_domains_or_sources')}."
    )
    lines.append(f"- Source URLs sample: {', '.join((ev_summary.get('source_urls') or [])[:15])}")
    lines.append(f"- Interventions/fallbacks: {result.get('interventions') or []}")
    lines.append(f"- Limitations: {result.get('limitations') or []}")
    cache = result.get("cache") or {}
    lines.append(
        f"- Cache: {cache.get('warm_or_cold')} (pre-existing {len(cache.get('pre_existing_files') or [])}, created files {cache.get('created_files')}); HTTP totals {cache.get('http_metrics_totals')}; AI usage {result.get('ai_usage')}."
    )
    lines.append("")
    return "\n".join(lines) + "\n"


def render_comparison_table(results: list[dict]) -> str:
    """Render a consolidated comparison table for one or more analyzed companies."""
    lines = [
        "# Consolidated Investment Research Comparison",
        "",
        "| Ticker | Company | Price / ccy | Base value | Upside/(downside) | Global contraction / Base / Stronger growth (shared scenarios; company outcome varies) | WACC / COE (β) | TV % EV | Peer basket count | Quant. dep. edges | External target (internal vs target) | Claim status | Confidence | Data / Model / Business | Risk eligible | Allocation eligible | Manual review |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|---|---|---|---|---|",
    ]
    for r in results:
        ticker = r.get("ticker")
        market = r.get("market") or {}
        valuation = r.get("valuation") or {}
        model = r.get("valuation_model") or {}
        cc = r.get("cost_of_capital") or {}
        scenarios = model.get("scenarios") or {}
        bear = (scenarios.get("bear") or {}).get("value_per_share")
        bull = (scenarios.get("bull") or {}).get("value_per_share")
        ext = ((r.get("external_analyst_comparison") or {}).get("comparison") or {}).get("difference") or {}
        ext_target = ext.get("external_target_consensus")
        ext_pct = ext.get("internal_vs_external_pct")
        peers = r.get("peers") or {}
        adequate = [name for name, basket in (peers.get("baskets") or {}).items() if basket.get("adequate")]
        conf = r.get("confidence") or {}
        cats = conf.get("category_assessment") or {}
        claims = r.get("claims") or {}
        claim_status = "refused" if r.get("point_estimate_justified") is False else ("conditional" if claims.get("bridge_conditional") else "observed")
        eligibility = r.get("eligibility") or {}
        lines.append(
            f"| {ticker} | {r.get('identity', {}).get('name')} | {_fmt(market.get('price'), 2)} {market.get('price_currency')} | "
            f"{_fmt(r.get('base_value_per_share_published'), 2)} | {_pct(valuation.get('base_upside_downside_pct'))} | "
            f"{_fmt(bear, 2)} / {_fmt(r.get('base_value_per_share_published'), 2)} / {_fmt(bull, 2)} | "
            f"{_pct((cc.get('wacc') or 0) * 100 if cc.get('wacc') is not None else None)} / {_pct((cc.get('cost_of_equity') or 0) * 100 if cc.get('cost_of_equity') is not None else None)} (β {_fmt(cc.get('selected_beta'), 2)}) | "
            f"{_pct(((model.get('terminal_value_dependence') or {}).get('terminal_value_share') or 0) * 100)} | "
            f"{', '.join(f'{name}:{peers.get(chr(98) + chr(97) + chr(115) + chr(107) + chr(101) + chr(116) + chr(115)).get(name, {}).get(chr(99) + chr(111) + chr(117) + chr(110) + chr(116))}' for name in adequate) or 'inadequate'} | "
            f"{(r.get('dependencies', {}).get('coverage') or {}).get('quantitative_edges', 0)} | "
            f"{_fmt(ext_target, 2) if ext_target is not None else 'n/a'} ({_pct(ext_pct) if ext_pct is not None else 'n/a'}) | {claim_status} | {conf.get('confidence_label')} | "
            f"{(cats.get('financial_data_quality') or {}).get('label')} / {(cats.get('model_uncertainty') or {}).get('label')} / {(cats.get('company_business_risk') or {}).get('label')} | "
            f"{eligibility.get('eligible_for_portfolio_risk_analysis')} | {eligibility.get('eligible_for_valuation_driven_allocation')} | {eligibility.get('manual_review_required')} |"
        )
    lines.append("")
    lines.append(
        "**Notes:** Confidence is separate from business risk, data quality and investment attractiveness. All valuations are independent internal estimates frozen before external analyst retrieval; external targets are comparison context only and never feed back into assumptions. Conditional claim status means unresolved optional/senior claims are bounded in the range; refused means an unbounded claim prevented point-estimate publication."
    )
    lines.append("")
    return "\n".join(lines) + "\n"


def render_run_status_banner(results: list[dict], errors: list[dict] | None = None) -> str:
    """Render a prominent status banner (errors first) distinguishing complete/partial/failed/refused."""
    errors = errors or []
    lines = ["# Analysis run status", ""]
    if errors or any((r.get("analysis_status") or {}).get("status") in {"failed", "refused", "partial"} for r in results):
        lines.append("> **ATTENTION — this run did not complete cleanly.** Failures and degradations are listed below before any analysis.")
        lines.append("")
    if errors:
        lines.append("## ❌ Failed tickers")
        for err in errors:
            lines.append(f"- **{err.get('ticker')}**: {err.get('error')}")
        lines.append("")
    if results:
        lines.append("## Per-ticker status")
        lines.append("| Ticker | Status | Reason | Independent research sections |")
        lines.append("|---|---|---|---|")
        for r in results:
            status = r.get("analysis_status") or {}
            sections = status.get("sections_present") or []
            lines.append(f"| {r.get('ticker')} | {status.get('label') or status.get('status') or 'unknown'} | {status.get('reason') or ''} | {', '.join(sections) or 'none'} |")
        lines.append("")
        for r in results:
            md = r.get("market_data") or {}
            if md.get("quote_state") != "ok" or md.get("fallback_used"):
                lines.append(f"**{r.get('ticker')} market data:** provider={md.get('provider')} price={_fmt(md.get('price'), 2)} {md.get('currency') or ''}; fallback_used={md.get('fallback_used')}.")
                for diag in md.get("diagnostics") or []:
                    lines.append(f"- {diag}")
                if md.get("unavailable_reason"):
                    lines.append(f"- **Price unavailable:** {md.get('unavailable_reason')}; valuation refused, independent research continued.")
                lines.append("")
    if not errors and all((r.get("analysis_status") or {}).get("status") == "complete" for r in results) and results:
        lines.append("> Status: **Complete.** Every ticker acquired a market price and published a bounded valuation.")
        lines.append("")
    return "\n".join(lines) + "\n"


def render_analysis_markdown(results: list[dict], errors: list[dict] | None = None) -> str:
    """Render consolidated table, shared-factor verification and full report for each company."""
    parts = [render_run_status_banner(results, errors)]
    parts.append(render_comparison_table(results))
    reuse = shared_factor_reuse_summary(results)
    parts.append("\n## Shared-factor reuse verification\n")
    parts.append(f"- Companies analyzed: {', '.join(reuse['companies_analyzed'])}")
    parts.append(f"- Companies with shared-factor registry: {reuse['companies_with_shared_factor_registry']}; common registry factor IDs: {reuse['common_shared_registry_factor_count']}")
    parts.append(f"- Shared scenario factor paths common to {reuse['scenario_factor_paths_common_across']} companies: {reuse['common_scenario_factor_ids']}")
    parts.append(f"- Quantitative edge factor reuse across companies: {reuse['quantitative_edges_reused_across_multiple_companies']}")
    parts.append(f"- Verification note: {reuse['verification']}")
    for result in results:
        parts.append("\n---\n")
        parts.append(render_company_report(result))
    return "\n".join(parts)


def shared_factor_reuse_summary(results: list[dict]) -> dict:
    """Explicitly verify shared-factor registry/scenario reuse and quantitative edge reuse across companies."""
    reuse: dict[str, list[str]] = {}
    shared_key_sets = []
    scenario_factor_sets = []
    for result in results:
        ticker = result.get("ticker")
        deps = result.get("dependencies") or {}
        coverage = deps.get("coverage") or {}
        quantitative_ids = coverage.get("quantitative_factor_reuse_ids")
        if quantitative_ids is None:
            # Backward-compatible fallback for older result artifacts: derive from edges.
            quantitative_ids = sorted(
                {edge.get("cause_id") for edge in (deps.get("edges") or []) if edge.get("cause_id") and isinstance(edge.get("sensitivity"), dict) and edge["sensitivity"].get("base") not in (None, 0)}
            )
        for factor_id in quantitative_ids or []:
            reuse.setdefault(factor_id, []).append(ticker)
        keys = {item.get("factor_id") for item in (deps.get("shared_factor_keys") or []) if isinstance(item, dict) and item.get("factor_id")}
        if keys:
            shared_key_sets.append(keys)
        scenario_results = deps.get("scenario_results") or {}
        factor_ids = set()
        for scenario in scenario_results.values():
            for path in scenario.get("factor_paths") or []:
                if isinstance(path, dict) and path.get("factor_id"):
                    factor_ids.add(path["factor_id"])
        if factor_ids:
            scenario_factor_sets.append(factor_ids)
    common = set.intersection(*shared_key_sets) if shared_key_sets else set()
    scenario_common = set.intersection(*scenario_factor_sets) if scenario_factor_sets else set()
    reused = {factor: tickers for factor, tickers in reuse.items() if len(set(tickers)) > 1}
    transmission = {}
    for result in results:
        ticker = result.get("ticker")
        coverage = (result.get("dependencies") or {}).get("coverage") or {}
        rows = (result.get("dependencies") or {}).get("dependencies") or []
        affecting_statements = sorted(
            {
                row.get("cause_id")
                for row in rows
                if (row.get("lifecycle") or {}).get("compiled_active") and (row.get("lifecycle") or {}).get("quantified") and (row.get("lifecycle") or {}).get("affects_financial_statements")
            }
        )
        affecting_valuation = sorted(
            {
                row.get("cause_id")
                for row in rows
                if (row.get("lifecycle") or {}).get("compiled_active") and (row.get("lifecycle") or {}).get("quantified") and (row.get("lifecycle") or {}).get("affects_valuation")
            }
        )
        isolated = sorted(factor for factor, impact in (result.get("isolated_factor_valuations") or {}).items() if impact.get("affects_valuation"))
        transmission[ticker] = {
            "compiled_active_quantitative_dependencies": coverage.get("compiled_active_quantitative_affecting_valuation"),
            "quantified_factors_affecting_financial_statements": affecting_statements,
            "quantified_factors_affecting_valuation": affecting_valuation,
            "isolated_factors_affecting_valuation": isolated,
        }
    reused_valuation_factors = {}
    for ticker, row in transmission.items():
        for factor in set(row.get("quantified_factors_affecting_valuation") or []) | set(row.get("isolated_factors_affecting_valuation") or []):
            reused_valuation_factors.setdefault(factor, []).append(ticker)
    reused_valuation = {factor: sorted(set(tickers)) for factor, tickers in reused_valuation_factors.items() if len(set(tickers)) > 1}
    return {
        "companies_analyzed": sorted({r.get("ticker") for r in results if r.get("ticker")}),
        "companies_with_shared_factor_registry": len(shared_key_sets),
        "common_shared_registry_factor_count": len(common),
        "common_shared_registry_factor_ids": sorted(common),
        "scenario_factor_paths_common_across": len(scenario_factor_sets),
        "common_scenario_factor_ids": sorted(scenario_common),
        "quantitative_edge_factor_reuse": {factor: sorted(set(tickers)) for factor, tickers in reuse.items()},
        "quantitative_edges_reused_across_multiple_companies": reused,
        "quantitative_transmission_by_company": transmission,
        "quantitative_valuation_transmission_reused_across_companies": reused_valuation,
        "qualitative_factor_ids_by_company": {
            r.get("ticker"): sorted(
                {
                    edge.get("cause_id")
                    for edge in ((r.get("dependencies") or {}).get("edges") or [])
                    if edge.get("cause_id") and not (isinstance(edge.get("sensitivity"), dict) and edge["sensitivity"].get("base") not in (None, 0))
                }
            )
            for r in results
        },
        "verification": (
            "Shared-factor registry IDs and shared scenario paths are necessary but NOT sufficient evidence of quantitative integration. "
            "Quantitative transmission is verified separately through compiled active edges, financial-statement effects, isolated-factor schedules without generic overlays, and actual valuation scenario audits. "
            "If registry IDs match but no factor appears in quantitative_valuation_transmission_reused_across_companies, the shared factor was not demonstrated to transmit numerically into valuation for multiple companies."
        ),
    }
