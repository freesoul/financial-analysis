"""Text and JSON renderers for offline, coverage, identity and data reports."""

# ruff: noqa: E501
# pylint: disable=line-too-long,duplicate-code,too-many-lines

import json


def report_to_json(report: dict) -> str:
    """Render a report as deterministic JSON."""
    return json.dumps(report, sort_keys=True, indent=2, ensure_ascii=True) + "\n"


def render_text(report: dict) -> str:
    """Render the offline case report as text."""
    lines: list[str] = []
    lines.append(f"{report['title']}")
    lines.append(f"run={report['run_id']}  as_of={report['as_of']}  currency={report['currency']}")
    costs = report["cost_summary"]
    lines.append(
        "costs: "
        f"external_calls={costs['external_calls']}  cache_hits={costs['cache_hits']}  "
        f"paid_provider_calls={costs['paid_provider_calls']}  ai_calls={costs['ai_calls']}  "
        f"estimated_cost_eur={costs['estimated_cost_eur']:.2f}"
    )
    lines.append("")
    for company in report["companies"]:
        issuer = company["issuer"]
        lines.append(f"{issuer['name']} [{issuer['issuer_id']}] ({issuer['reporting_currency']})")
        for listing in company["listings"]:
            lines.append(
                f"  listing {listing['ticker']} ({listing['mic']}, {listing['currency']}, "
                f"{listing['venue']}): base={listing['base_value_per_listing_unit']:.6f} "
                f"duty-adjusted={listing['duty_adjusted_value_per_listing_unit']:.6f} "
                f"ordinary_per_unit={listing['ordinary_shares_per_unit']:g}"
            )
        base = company["base_valuation"]
        lines.append(
            f"  base valuation: TV={base['terminal_value']:.4f}  EV={base['enterprise_value']:.6f}  "
            f"equity={base['equity_value']:.6f}  per_share={base['value_per_share']:.6f} "
            f"terminal_share={base['terminal_value_share']:.1%}"
        )
        exposure = company["duty_exposure"]
        duty = company["duty_result"]
        lines.append(
            f"  duty exposure: duty_rate={exposure['duty_rate']:.4%}  "
            f"customs_value={exposure['customs_value']:.2f}  "
            f"recovery={exposure['recovery_rate']:.2%} ({exposure['recovery_origin']})  "
            f"tax={exposure['tax_rate']:.2%}  duration={exposure['duration_years']}y"
        )
        lines.append(
            f"  duty result: annual_EBIT_loss={duty['annual_ebit_loss']:.4f}  "
            f"annual_after_tax={duty['annual_after_tax_cash_cost']:.4f}  "
            f"impact_per_share={duty['impact_per_share']:.6f}  "
            f"value_per_share={duty['value_per_share']:.6f}"
        )
        lines.append(
            f"  duty horizons: 1y={duty['one_year_impact_per_share']:.6f}/share  3y={duty['three_year_impact_per_share']:.6f}/share  terminal_unchanged={duty['terminal_value_unchanged']:.4f}"
        )
        lines.append(f"  evidence: {', '.join(company['evidence_ids'])}")
        lines.append("")

    lines.append("Diagnostics:")
    for message in report["diagnostics"]:
        lines.append(f"  - {message}")
    manifest = report["manifest"]
    lines.append("")
    lines.append(f"Manifest: fingerprint={manifest['fingerprint']}  formulas={len(manifest['formulas'])}  evidence_records={len(manifest['evidence'])}  skipped={len(manifest['skipped'])}")
    replay_verification = manifest.get("replay_verification")
    if replay_verification:
        lines.append(f"Replay verification: verified={replay_verification['verified']} source_run={replay_verification['source_run_id']} external_calls={replay_verification['external_calls']}")
    return "\n".join(lines) + "\n"


def render_coverage_text(snapshot: dict) -> str:
    """Render a coverage snapshot as human-readable text."""
    lines: list[str] = []
    lines.append("Pilot worldwide coverage scorecard")
    lines.append(f"generated_at={snapshot.get('generated_at')}  mode={snapshot.get('mode')}  cost_eur={snapshot.get('cost_incurred_eur', 0.0):.2f}")
    lines.append("")
    lines.append("Summary by field:")
    for field, counts in sorted(snapshot.get("summary", {}).items()):
        parts = ", ".join(f"{status}={count}" for status, count in sorted(counts.items()))
        lines.append(f"  {field}: {parts}")
    lines.append("")
    lines.append("Scorecard:")
    rows_by_company: dict[str, list[dict]] = {}
    for row in snapshot.get("scorecard", []):
        rows_by_company.setdefault(row["company_id"], []).append(row)
    for company_rows in rows_by_company.values():
        first = company_rows[0]
        lines.append(f"  {first['company']} [{first['market']}]")
        for row in company_rows:
            detail = row["value"]
            if row["status"] != "verified":
                detail = f"{detail} | fallback: {row['fallback']}"
            lines.append(f"    {row['field']}: {row['status']} via {row['provider']} — {detail}")
    lines.append("")
    gaps = [row for row in snapshot.get("scorecard", []) if row["status"] in ("missing", "limited", "not_integrated", "requires_credentials")]
    lines.append(f"Visible gaps: {len(gaps)}")
    for row in gaps:
        if row["field"] in ("prices_ohlcv", "analyst_views", "fx_rates"):
            continue
        lines.append(f"  - {row['company']} / {row['field']}: {row['status']}; {row['limitation']}; fallback: {row['fallback']}")
    lines.append("")
    lines.append("Special cases:")
    for case in snapshot.get("special_cases", []):
        lines.append(f"  - {case.get('case_type')}: {case.get('name')} {case.get('ordinary_shares_per_unit') or case.get('former_names') or ''}")
    lines.append("")
    lines.append("Limitations:")
    for limitation in snapshot.get("limitations", []):
        lines.append(f"  - {limitation}")
    return "\n".join(lines) + "\n"


def _render_coverage_section(coverage: dict) -> list[str]:
    lines = [
        (f"Coverage scorecard: generated_at={coverage['generated_at']} mode={coverage['mode']} rows={len(coverage['scorecard'])} gaps={len(coverage['gaps'])}"),
        "Summary by field:",
    ]
    for field, counts in sorted(coverage["summary"].items()):
        parts = ", ".join(f"{status}={count}" for status, count in sorted(counts.items()))
        lines.append(f"  {field}: {parts}")
    lines.append("Compact status matrix:")
    by_company: dict[str, list[dict]] = {}
    for row in coverage["scorecard"]:
        by_company.setdefault(row["company_id"], []).append(row)
    for rows in by_company.values():
        first = rows[0]
        matrix = "; ".join(f"{row['field']}={row['status']}" for row in rows)
        lines.append(f"  {first['company']} [{first['market']}]: {matrix}")
    lines.append("Visible gaps by field/status:")
    gap_counts: dict[tuple[str, str], int] = {}
    for gap in coverage["gaps"]:
        key = (gap["field"], gap["status"])
        gap_counts[key] = gap_counts.get(key, 0) + 1
    for (field, status), count in sorted(gap_counts.items()):
        lines.append(f"  {field}/{status}: {count}")
    return lines


def _render_filing_section(report: dict) -> list[str]:
    filing = report["sec_filing_case"]
    filing_meta = filing["filing"]
    lines = [
        (f"Real SEC filing: {filing['issuer_name']} CIK {filing['cik']} {filing_meta['form']} accession {filing_meta['accession']}"),
        (f"  accepted_at={filing_meta['accepted_at']} report_date={filing_meta['report_date']} source={filing_meta['source_url']}"),
        "  Normalized facts (USD_m):",
    ]
    for metric, fact in filing["facts"].items():
        if fact is None:
            lines.append(f"    {metric}: missing")
        else:
            lines.append(
                f"    {metric}: {fact['value']:.3f} {fact['standard_unit']} period={fact['period_start']}..{fact['period_end']} tag={fact['original_tag']} form={fact['form']} acc={fact['accession']}"
            )
    rec = filing["reconciliation"]
    lines.append(f"  Balance reconciliation: {rec['status']} difference={rec['difference']} tolerance={rec['tolerance']} — {rec['message']}")
    primary = filing.get("primary_document") or {}
    if primary:
        lines.append(
            f"  Real filing excerpt: bytes={primary.get('full_document_bytes')} "
            f"sha256={primary.get('full_document_sha256')} "
            f"contains_name={primary.get('contains_registrant_name')} "
            f"contains_revenue_display={primary.get('contains_reported_revenue_display')}"
        )
    lines.append("")
    lines.append("Point-in-time checks:")
    for check in report["point_in_time_checks"]:
        filing_info = check["latest_annual_filing"]
        revenue = check["selected_revenue_fact"]
        lines.append(
            f"  cutoff={check['cutoff']} latest_annual={filing_info['form'] if filing_info else None} "
            f"{filing_info['accession'] if filing_info else None} "
            f"revenue={revenue['value'] if revenue else None} "
            f"fy2026_visible={check['fy2026_revenue_visible']}"
        )
    return lines


def _render_identity_section(identities: dict) -> list[str]:
    msft = identities["microsoft_two_route_resolution"]
    ferrari = identities["two_listings_same_issuer_ferrari"]
    tsmc = identities["depositary_receipt_tsmc"]
    meta = identities["renamed_security_meta"]
    twitter = identities["delisted_security_twitter"]
    split = identities["apple_split_arithmetic"]
    return [
        "Identity and history cases:",
        f"  Microsoft: ISIN={msft['by_isin']['status']} ticker+MIC={msft['by_ticker_venue']['status']}",
        (
            f"  Ferrari: same security two currencies={ferrari['same_security_two_currencies']}; "
            f"ambiguous RACE without MIC={ferrari['ambiguous_ticker_without_mic']['status']} "
            f"candidates={len(ferrari['ambiguous_ticker_without_mic'].get('candidates', []))}; "
            f"with MIC={ferrari['ticker_with_mic']['status']}"
        ),
        (
            f"  TSMC DR: ordinary={tsmc['ordinary']['status']} adr={tsmc['adr']['status']} "
            f"ratio={tsmc['adr_ratio_ordinary_shares_per_unit']} "
            f"ratio_verified={tsmc['adr_ratio_verified_from_filing_text']}"
        ),
        (
            f"  Meta renamed: FB@2022={meta['old_ticker_fb_2022']['status']} "
            f"META@2023={meta['new_ticker_meta_2023']['status']} "
            f"FB@2023={meta['old_ticker_after_change']['status']} "
            f"former_names={meta['former_names']}"
        ),
        (f"  Twitter delisted: before={twitter['before_delisting']['status']} after={twitter['after_delisting']['status']} status={twitter['listing_status']} valid_to={twitter['valid_to']}"),
        (f"  Apple split: ratio={split['ratio']} 100@{split['input_price']} -> {split['adjusted_quantity']}@{split['adjusted_price']} verified via {split['source_url']}"),
    ]


def _render_lots_section(lots: dict) -> list[str]:
    lines = [(f"Lots case: prices_verification={lots['prices_verification']} both_lots_preserved={lots['one_issuer_two_currencies_lots_preserved']}")]
    for listing_id, source in (lots.get("price_sources") or {}).items():
        lines.append(f"  price {listing_id}: {source['provider']} {source['symbol']} close={source['close']} date={source['date']} sha256={source['sha256'][:12]} source={source['source_url']}")
    for pair, source in (lots.get("fx_sources") or {}).items():
        lines.append(f"  fx {pair}: {source['provider']} rate={source['rate']} date={source['date']}")
    for issuer in lots["valuation"]["issuers"]:
        lines.append(f"  {issuer['issuer_name']}: ordinary_units={issuer['ordinary_units']:.4f} value_EUR={issuer['value_reporting']:.4f}")
        for lot in issuer["lots"]:
            lines.append(
                f"    lot={lot['lot_id']} {lot['units']:g} {lot['local_currency']} "
                f"@{lot['price_local']:g} local={lot['value_local']:.2f} "
                f"EUR={lot['value_reporting']:.4f} fx={lot['fx_rate']:.6f} "
                f"fx_date={lot['fx_rate_date']} inverted={lot['fx_inverted']}"
            )
    return lines


def render_data_case_text(report: dict) -> str:
    """Render the combined real-data report as text."""
    costs = report["cost_summary"]
    lines = [
        report["title"],
        (
            f"run={report['run_id']}  as_of={report['as_of']}  "
            f"external_calls={costs['external_calls']}  paid_calls={costs['paid_provider_calls']}  "
            f"ai_calls={costs['ai_calls']}  cost_eur={costs['estimated_cost_eur']:.2f}"
        ),
        "",
    ]
    lines.extend(_render_coverage_section(report["coverage"]))
    lines.append("")
    lines.extend(_render_filing_section(report))
    lines.append("")
    lines.extend(_render_identity_section(report["identity_cases"]))
    lines.append("")
    lines.extend(_render_lots_section(report["lots_case"]))
    lines.extend(["", "Diagnostics:"])
    lines.extend(f"  - {message}" for message in report["diagnostics"])
    manifest = report["manifest"]
    lines.extend(
        [
            "",
            f"Manifest: fingerprint={manifest['fingerprint']} verification={manifest['verification']}",
        ]
    )
    replay = manifest.get("replay_verification")
    if replay:
        lines.append(f"Replay verification: verified={replay['verified']} source_run={replay['source_run_id']} external_calls={replay['external_calls']}")
    return "\n".join(lines) + "\n"


def render_identity_text(resolution: dict) -> str:
    """Render an identity resolution as text."""
    issuer = resolution["issuer"]
    security = resolution["security"]
    listing = resolution["listing"]
    lines = [
        f"{issuer['name']} [{issuer['issuer_id']}] LEI={issuer.get('lei')} CIK={issuer.get('cik')}",
        (
            f"security {security['security_id']} {security['share_class']} "
            f"ISIN={security.get('isin')} "
            f"share_class_figi={security.get('share_class_figi')} "
            f"ordinary_per_unit={security['ordinary_shares_per_unit']:g}"
        ),
        (f"listing {listing['ticker']} MIC={listing['mic']} currency={listing['currency']} venue={listing['venue']} active_from={listing['valid_from']} active_to={listing['valid_to']}"),
        (f"method={resolution['method']} matched_ticker={resolution.get('matched_ticker')} active_listings={len(resolution['active_listings'])}"),
    ]
    return "\n".join(lines) + "\n"


def _render_statements_documents(report: dict) -> list[str]:
    msft = report["microsoft"]
    esef = report["european_local_filing"]
    mops = report["asian_local_filing"]
    lines = [
        "Microsoft annual and interim:",
        (
            f"  annual {msft['annual']['filing']['form']} "
            f"{msft['annual']['filing']['accession']} accepted "
            f"{msft['annual']['filing']['accepted_at']} report_date "
            f"{msft['annual']['filing']['report_date']}"
        ),
        (
            f"    revenue={msft['annual']['facts']['revenue']['value']:.3f} "
            f"net_income={msft['annual']['facts']['net_income']['value']:.3f} "
            f"assets={msft['annual']['facts']['assets']['value']:.3f} "
            f"liabilities={msft['annual']['facts']['liabilities']['value']:.3f} "
            f"equity={msft['annual']['facts']['equity']['value']:.3f} USD_m"
        ),
        (
            f"  interim {msft['interim']['filing']['form']} "
            f"{msft['interim']['filing']['accession']} accepted "
            f"{msft['interim']['filing']['accepted_at']} report_date "
            f"{msft['interim']['filing']['report_date']}"
        ),
        (
            f"    revenue={msft['interim']['facts']['revenue']['value']:.3f} "
            f"net_income={msft['interim']['facts']['net_income']['value']:.3f} "
            f"assets={msft['interim']['facts']['assets']['value']:.3f} "
            f"liabilities={msft['interim']['facts']['liabilities']['value']:.3f} "
            f"equity={msft['interim']['facts']['equity']['value']:.3f} USD_m"
        ),
        (f"  European local ESEF: {esef['document']['entity_name']} period_end={esef['period_end']} source={esef['document']['source_url']}"),
        (
            f"    revenue={esef['facts']['revenue']['standard_value']:.3f} EUR_m "
            f"profit={esef['facts']['profit_loss']['standard_value']:.3f} EUR_m "
            f"assets={esef['facts']['assets']['standard_value']:.3f} EUR_m "
            f"equity={esef['facts']['equity']['standard_value']:.3f} EUR_m"
        ),
        (
            f"    derived liabilities={esef['derived']['liabilities_from_equity_and_liabilities_minus_equity']:.3f} "
            f"EUR_m; balance={esef['balance_check']['status']} "
            f"difference={esef['balance_check']['difference']:.6f}"
        ),
        (f"  Asian local MOPS annual: {mops['annual']['document']['title']} units={mops['annual']['document']['unit_label_zh']} / {mops['annual']['document']['unit_label_en']}"),
        (
            f"    revenue={mops['annual']['facts']['revenue']['standard_value']:.3f} TWD_m "
            f"assets={mops['annual']['facts']['assets']['standard_value']:.3f} TWD_m "
            f"liabilities={mops['annual']['facts']['liabilities']['standard_value']:.3f} TWD_m "
            f"equity={mops['annual']['facts']['equity']['standard_value']:.3f} TWD_m"
        ),
        f"  Asian local MOPS interim: {mops['interim']['document']['title']}",
        (
            f"    revenue={mops['interim']['facts']['revenue']['standard_value']:.3f} TWD_m "
            f"({mops['interim']['facts']['revenue']['period_kind']}); "
            f"OCF={mops['interim']['facts']['operating_cash_flow']['standard_value']:.3f} TWD_m "
            f"({mops['interim']['facts']['operating_cash_flow']['period_kind']})"
        ),
    ]
    return lines


def _render_statements_cash_flow(report: dict) -> list[str]:
    cash_flow = report["cash_flow_model"]
    bridge = cash_flow["actual_bridge"]
    lines = [
        "Initial consolidated FCFF model (USD_m):",
        f"  actual period: {cash_flow['base']['actual_period']}",
        (
            f"  actual bridge: cash_tax_rate={bridge['cash_tax_rate']:.4%} "
            f"NOPAT={bridge['nopat']:.2f} D&A={bridge['depreciation_amortization']:.2f} "
            f"capex={bridge['capex']:.2f} NWC_change={bridge['nwc_change']:.2f}"
        ),
        (f"  FCFF drivers={bridge['fcff_drivers']:.2f} FCFF OCF bridge={bridge['fcff_ocf_bridge']:.2f} difference={bridge['difference']:.2f} status={bridge['status']}"),
    ]
    for name, result in cash_flow["scenarios"].items():
        lines.append(
            f"  scenario {name}: EV={result['enterprise_value']:.2f} equity={result['equity_value']:.2f} per_share={result['value_per_share']:.2f} terminal_share={result['terminal_value_share']:.1%}"
        )
    lines.append("  sensitivity (WACC, g -> per share): " + "; ".join(f"{row['wacc']:.0%}/{row['terminal_growth']:.1%}={row['value_per_share']:.2f}" for row in cash_flow["sensitivity"]))
    market = cash_flow.get("market_price_reference")
    if market:
        lines.append(f"  market reference: {market['provider']} {market['symbol']} close={market['close']} {market['currency']} date={market['date']} (not used in intrinsic value)")
    return lines


def render_statements_text(report: dict) -> str:
    """Render the global statements and cash-flow report as text."""
    costs = report["cost_summary"]
    lines = [
        report["title"],
        (
            f"run={report['run_id']} as_of={report['as_of']} "
            f"external_calls={costs['external_calls']} paid_calls={costs['paid_provider_calls']} "
            f"ai_calls={costs['ai_calls']} cost_eur={costs['estimated_cost_eur']:.2f}"
        ),
        "",
    ]
    lines.extend(_render_statements_documents(report))
    lines.extend(["", "Units:"])
    for unit in report["units_summary"]:
        lines.append(f"  {unit['source']}: {unit['normalization']} -> {unit['standard_unit']} (example {unit['example_raw_value']} -> {unit['example_standard_value']})")
    lines.extend(["", "Translated evidence:"])
    for row in report["asian_local_filing"]["translation_evidence"][:8]:
        lines.append(f"  {row['metric']}: {row['original_label']} -> {row['translated_label']} [{row['translation_evidence']['review_status']}]")
    release = report["corrected_release"]
    lines.extend(
        [
            "",
            "Corrected release (TSMC 6-K -> 6-K/A):",
            (f"  before {release['before_cutoff']}: {release['before_claim']['text']} ({release['before_claim']['claim_id']})"),
            (f"  after {release['after_cutoff']}: {release['after_claim']['text']} ({release['after_claim']['claim_id']})"),
            "  history versions: " + ", ".join(str(item["version"]) for item in release["claim_history"]),
            "",
        ]
    )
    lines.extend(_render_statements_cash_flow(report))
    lines.append("")
    lines.append("Checks:")
    for check in report["checks"]:
        lines.append(f"  {check['name']}: {check['status']}")
    lines.extend(["", "Diagnostics:"])
    lines.extend(f"  - {message}" for message in report["diagnostics"])
    manifest = report["manifest"]
    lines.extend(
        [
            "",
            f"Manifest: fingerprint={manifest['fingerprint']} verification={manifest['verification']}",
        ]
    )
    replay = manifest.get("replay_verification")
    if replay:
        lines.append(f"Replay verification: verified={replay['verified']} source_run={replay['source_run_id']} external_calls={replay['external_calls']}")
    return "\n".join(lines) + "\n"


def _render_conditions_macro(macro: dict) -> list[str]:
    ea = macro["euro_area"]
    us = macro["united_states"]
    us_yield = us["yield_curve"]
    us_detail = macro["us"]
    inflation = us_detail["inflation"]
    employment = us_detail["employment"]
    activity = us_detail["activity_and_demand"]
    rates = us_detail["yield_curve_and_real_rates"]
    credit = us_detail["credit_and_lending"]
    stress = us_detail["financial_stress_and_liquidity"]
    recession = us_detail["recession_indicators"]
    lines = [
        "Macro conditions:",
        (
            f"  Euro area policy rate {ea['policy_rate']['latest']['value']}% on "
            f"{ea['policy_rate']['latest']['date']} ({ea['policy_rate']['direction']}, "
            f"3m change {ea['policy_rate']['change_3m']:+.2f}pp)"
        ),
        (
            f"  Euro area HICP primary {ea['hicp']['latest']['value']}% for "
            f"{ea['hicp']['latest']['period']}; stale={ea['hicp']['stale']} "
            f"age={ea['hicp']['staleness_days']}d; selection={macro['europe']['hicp_selection']['status']}"
        ),
    ]
    selected_hicp = macro["europe"]["hicp_selection"].get("selected")
    if selected_hicp:
        lines.append(f"  Euro area HICP selected {selected_hicp.get('value'):.2f}% on {selected_hicp.get('date')} from {selected_hicp.get('source', {}).get('series_id')}")
    lines.extend(
        [
            (
                f"  US FRED inflation: headline CPI {inflation['headline_cpi_yoy'].get('value', 0):.2f}%, "
                f"core CPI {inflation['core_cpi_yoy'].get('value', 0):.2f}%, "
                f"core PCE {inflation['core_pce_yoy'].get('value', 0):.2f}% yoy"
            ),
            (
                f"  US employment: unemployment {employment['unemployment_rate'].get('value')}%, "
                f"payrolls yoy {employment['payrolls_yoy'].get('value', 0):.2f}%, "
                f"initial claims {employment['initial_claims'].get('value')}"
            ),
            (
                f"  US activity/demand: IP yoy {activity['industrial_production_yoy'].get('value', 0):.2f}%, "
                f"real PCE yoy {activity['real_pce_yoy'].get('value', 0):.2f}%, "
                f"retail sales yoy {activity['retail_sales_yoy'].get('value', 0):.2f}%"
            ),
            (
                f"  US rates: 10Y-2Y {rates['slope_10y_2y'].get('value'):.2f}pp, "
                f"10Y-3M {rates['slope_10y_3m'].get('value'):.2f}pp, "
                f"10Y TIPS real {rates['ten_year_real_yield'].get('value'):.2f}%, "
                f"inversion days 3m {rates['inversion_days_3m']}"
            ),
            (
                f"  US credit/stress: HY OAS {credit['hy_oas'].get('value'):.2f}%, "
                f"IG OAS {credit['ig_oas'].get('value'):.2f}%, Baa-10Y {credit['baa_10y_spread'].get('value'):.2f}%, "
                f"NFCI {stress['nfci'].get('value')}, STLFSI4 {stress['stlfsi4'].get('value')}"
            ),
            (
                f"  US recession indicators: Sahm {recession['sahm_realtime'].get('value')}, "
                f"NBER indicator {recession['nber_recession_indicator'].get('value')}, "
                f"CFNAI {recession['cfnai'].get('value')}"
            ),
            (
                f"  US Treasury 2Y={us_yield['two_year']:.2f}% 10Y={us_yield['ten_year']:.2f}% "
                f"30Y={us_yield['thirty_year']:.2f}% slope={us_yield['slope_10y_2y']:.2f}pp "
                f"on {us_yield['date']} ({us_yield['curve_shape']})"
            ),
        ]
    )
    for region, label in (
        ("united_states", "US"),
        ("euro_area_worldbank", "Euro area"),
        ("china", "China"),
    ):
        data = macro[region]["worldbank"] if region == "united_states" else macro[region]
        growth = data["gdp_growth"]["latest"]
        inflation_wb = data["inflation"]["latest"]
        lines.append(
            f"  {label} World Bank {growth['year']}: GDP growth {growth['value']:.2f}%, "
            f"inflation {inflation_wb['value']:.2f}%, unemployment "
            f"{data['unemployment']['latest']['value']:.2f}% (annual, lagged)"
        )
    lines.append("  Regional independence: US panels use US series; Europe/Asia have separate sources and gaps; US conditions are not treated as universal.")
    lines.append("  Scenario path IDs: " + ", ".join(path["path_id"] for path in macro["scenario_paths"]))
    return lines


def _render_conditions_volatility(vol: dict) -> list[str]:
    vx = vol.get("vix_futures", {})
    options = vol.get("vix_options", {})
    term = vx.get("term_structure", {}) if isinstance(vx, dict) else {}
    lines = [
        "Volatility conditions:",
        (
            f"  VIX {vol['vix_close']} on {vol['observation_date']} "
            f"(1d {vol['vix_1d_change']:+.2f}, 5d {vol['vix_5d_change']:+.2f}, "
            f"3y percentile {vol['vix_percentile_3y']:.1%}, band {vol['stress_band']})"
        ),
        (f"  SPX realized vol 20d {vol['spx_20d_realized_volatility_pct']:.2f}% gap={vol['vix_minus_realized_vol']:.2f} drawdown={vol['spx_drawdown_from_peak']:.2%}"),
        (f"  VIX 90% statistical 20d band: {vol['vix_uncertainty_90pct_20d']['low']:.2f} to {vol['vix_uncertainty_90pct_20d']['high']:.2f}"),
        (
            f"  VX futures status={vx.get('status')}: "
            f"front={term.get('front_settle')} second={term.get('second_settle')} "
            f"structure={term.get('structure')} volume_vs_median="
            f"{vx.get('turnover', {}).get('volume_vs_60s_median')}"
        ),
        (
            f"  VIX options status={options.get('status')}: put/call volume="
            f"{options.get('put_call_volume_ratio')} call={options.get('volume', {}).get('call')} "
            f"put={options.get('volume', {}).get('put')} OI call={options.get('open_interest', {}).get('call')} "
            f"put={options.get('open_interest', {}).get('put')}"
        ),
        (f"  Historical coverage: sessions={vol['historical_coverage'].get('vix_spx_sessions')} 3y percentile sufficient={vol['historical_coverage'].get('percentile_3y_sufficient')}"),
        f"  Missing components: {', '.join(vol.get('missing_components', []))}",
    ]
    return lines


def _render_conditions_event(event: dict) -> list[str]:
    duration = event["duration_model"]
    lines = [
        "Event duration:",
        (f"  {event['event_id']} [{event['jurisdiction']}] {event['name']}; age {event['event_age_months']:.1f} months; status {event['status']}"),
        (f"  Expected total duration {duration['expected_duration_months']:.1f} months; median {duration['median_duration_months']:.1f}; range {duration['range_months']} months"),
        (f"  Conditional remaining {duration.get('conditional_expected_remaining_months', 0):.1f} months; forward survival {duration.get('forward_survival_probabilities', {})}"),
        f"  Probability basis: {event['probability_basis']}",
    ]
    for document in event["timeline"]:
        lines.append(f"    {document['publication_date']} {document['document_number']} {document.get('citation') or ''} {document['title']}")
    return lines


def _render_conditions_sectors(sectors: dict) -> list[str]:
    summary = sectors["market_summary"]
    benchmark = sectors["benchmark_returns"]
    lines = [
        "Sector conditions:",
        (
            f"  Benchmark SPY {sectors['observation_date']}: 1m={benchmark['1m']:.2%} "
            f"3m={benchmark['3m']:.2%} 6m={benchmark['6m']:.2%} 12m={benchmark['12m']:.2%}; "
            f"drawdown={sectors['benchmark_drawdown_from_1y_peak']:.2%}"
        ),
        (
            f"  Breadth above 200d={summary['breadth_above_200d']:.1%}; median relative 6m="
            f"{summary['median_relative_6m_return']:.2%}; IQR={summary['relative_6m_dispersion_iqr']:.2%}; "
            f"operating proxy missing={summary['operating_proxy_missing_share']:.1%}"
        ),
    ]
    for sector in sectors["sectors"]:
        view = sector.get("market_price_view", {})
        relative = view.get("relative_returns_vs_spy", {})
        operating = sector.get("operating_cycle_view", {})
        lines.append(
            f"  {sector['proxy_etf']} {sector['sector']}: class={sector['classification']} "
            f"lead={sector.get('market_lead')} rel6m={relative.get('6m')} "
            f"op_level={operating.get('level_score')} op_momentum={operating.get('momentum_score')} "
            f"indicators={operating.get('indicator_count')} valuation={sector.get('valuation_view', {}).get('status')}"
        )
    return lines


def _render_conditions_risk(risk: dict) -> list[str]:
    lines = [
        "Risk panels (observable bands, no numeric probabilities):",
    ]
    for key, label in (
        ("current_recession", "current recession"),
        ("recession_risk_6m", "recession risk 6m"),
        ("recession_risk_12m", "recession risk 12m"),
        ("financial_system_stress", "financial system stress"),
    ):
        panel = risk[key]
        triggered = [signal["name"] for signal in panel.get("signals", []) if signal.get("triggered")]
        lines.append(f"  {label}: band={panel.get('band')} triggered={panel.get('triggered_count')}/{panel.get('signal_count')} [{', '.join(triggered)}]")
    market = risk["market_correction_crash"]
    lines.append(
        f"  market correction/crash: correction_band={market['correction_risk_band']} "
        f"crash_band={market['crash_risk_band']} triggered={market['triggered_count']}/"
        f"{market['signal_count']} probability_published={market['probability_published']}"
    )
    lines.append(f"  Separation: {risk['separation_note']}")
    return lines


def _render_conditions_validation(report: dict) -> list[str]:
    pit = report.get("point_in_time_checks", {})
    cache = report.get("shared_condition_cache_demo", {})
    lines = [
        "Point-in-time and shared-condition validation:",
        f"  macro vintage revisions: {pit.get('macro_revision_checks')}",
        f"  market close check: {pit.get('market_close_checks')}",
        f"  verified: {pit.get('verified')}",
        (f"  shared condition changed={cache.get('changed_condition')} -> invalidated={cache.get('invalidated_keys')} unaffected={cache.get('unaffected_keys')}"),
    ]
    return lines


def render_conditions_text(report: dict) -> str:
    """Render the shared conditions report as text."""
    costs = report["cost_summary"]
    lines = [
        report["title"],
        (
            f"run={report['run_id']} as_of={report['as_of']} "
            f"external_calls={costs['external_calls']} paid_calls={costs['paid_provider_calls']} "
            f"ai_calls={costs['ai_calls']} cost_eur={costs['estimated_cost_eur']:.2f}"
        ),
        f"Separation: {report['separation']['statement']}",
        "",
    ]
    lines.extend(_render_conditions_macro(report["macro_conditions"]))
    lines.append("")
    lines.extend(_render_conditions_volatility(report["volatility_conditions"]))
    lines.append("")
    lines.extend(_render_conditions_event(report["event_duration"]))
    lines.append("")
    lines.extend(_render_conditions_sectors(report["sector_conditions"]))
    lines.append("")
    lines.extend(_render_conditions_risk(report["risk_panels"]))
    lines.append("")
    lines.extend(_render_conditions_validation(report))
    lines.extend(["", "Checks:"])
    lines.extend(f"  {check['name']}: {check['status']}" for check in report["checks"])
    lines.extend(["", "Diagnostics:"])
    lines.extend(f"  - {message}" for message in report["diagnostics"])
    manifest = report["manifest"]
    lines.extend(
        [
            "",
            f"Manifest: fingerprint={manifest['fingerprint']} verification={manifest['verification']}",
        ]
    )
    replay = manifest.get("replay_verification")
    if replay:
        lines.append(f"Replay verification: verified={replay['verified']} source_run={replay['source_run_id']} external_calls={replay['external_calls']}")
    return "\n".join(lines) + "\n"


def render_provider_status_text(report: dict) -> str:
    """Render provider diagnostic status as a Markdown-style table."""
    lines = [
        report["title"],
        f"generated_at={report['generated_at']} date={report['date']} cache_dir={report['cache_dir']}",
        "",
        "| Provider | Status | Requests today | Cache hit | Errors | Notes |",
        "|---|---|---:|---:|---:|---|",
    ]
    for row in report["providers"]:
        cache = f"{row['cache_hit_pct']:.0%}" if row.get("cache_hit_pct") is not None else "-"
        errors = str(row["errors"]) if row.get("errors") is not None else "-"
        notes = str(row.get("notes", "")).replace("|", "\\|")
        lines.append(f"| {row['provider']} | {row['status']} | {row['requests_today']} | {cache} | {errors} | {notes} |")
    summary = report.get("summary", {})
    if summary:
        lines.extend(
            [
                "",
                (f"Summary: {summary.get('healthy', 0)} healthy, {summary.get('degraded', 0)} degraded, {summary.get('missing_key', 0)} missing key, {summary.get('unconfigured', 0)} unconfigured."),
            ]
        )
    return "\n".join(lines) + "\n"


def render_company_case_text(report: dict) -> str:
    """Render company intelligence report as concise text."""
    lines = [
        report["title"],
        f"run={report['run_id']} as_of={report['as_of']} ai_mode={report['separation']['ai_mode']}",
    ]
    usage = report["separation"].get("ai_usage", {})
    lines.append(f"AI: calls={usage.get('calls', 0)} input_tokens={usage.get('input_tokens', 0)} output_tokens={usage.get('output_tokens', 0)} cost_eur={usage.get('estimated_cost_eur', 0):.4f}")
    for company in report["companies"]:
        lines.extend(
            [
                "",
                f"{company['company']} [{company['company_id']}] {company['reporting_currency']} {company['region']}",
                f"  business: {company['business_model']['classification']} tags={company['business_model']['tags']}",
                f"  segments: {[(s['segment_id'], round(s['share'], 3) if s['share'] is not None else None) for s in company['segments']['segments']]}",
                f"  metrics: {company['financial_metrics']}",
                f"  red_flags: {[(f['name'], f['status']) for f in company['red_flags']]}",
                f"  peers: {[p['company_id'] for p in company['peer_discovery']['accepted_peers']]} baskets={company['peer_discovery']['separate_baskets']}",
                f"  ai_status: {company['ai_analysis']['status'].get('status')} errors={company['ai_analysis']['status'].get('errors')}",
            ]
        )
    lines.append("")
    lines.append(f"Guidance accuracy: {report['realized_guidance_accuracy']}")
    lines.append("Diagnostics:")
    lines.extend(f"  - {m}" for m in report["diagnostics"])
    lines.append(f"Manifest: fingerprint={report['manifest']['fingerprint']}")
    return "\n".join(lines) + "\n"


def _fmt_change(value) -> str:
    if value is None:
        return "n/a"
    return f"{float(value):+.3f}"


def render_dependencies_text(report: dict) -> str:
    """Render dependency framework report for CLI inspection."""
    lines = [
        report["title"],
        f"run={report['run_id']} as_of={report['as_of']} ai_mode={report['separation']['ai_mode']}",
    ]
    usage = report["separation"].get("ai_usage", {})
    metadata = usage.get("snapshot_metadata", {}) if isinstance(usage.get("snapshot_metadata"), dict) else {}
    lines.append(
        f"AI: mode={usage.get('mode')} calls={usage.get('calls', 0)} recorded_calls={metadata.get('calls', 0)} "
        f"recorded_input_tokens={metadata.get('input_tokens', 0)} recorded_output_tokens={metadata.get('output_tokens', 0)} "
        f"recorded_cost_eur={metadata.get('estimated_cost_eur', 0.0)}"
    )
    framework = report.get("framework", {})
    registry = framework.get("factor_registry", {})
    lines.append(f"Factors: count={registry.get('factor_count')} shared_conditions_integrated={len(framework.get('conditions_integration', []))}")
    lines.append("Checks:")
    for check in report.get("checks", []):
        lines.append(f"  - {check['status']}: {check['name']} — {check['detail']}")

    for company_id, company in report.get("companies", {}).items():
        lines.extend(["", f"=== {company['company']} [{company_id}] ({company.get('source')}) {company.get('reporting_currency')} {company.get('unit')} ==="])
        segments = company.get("segments", [])
        if segments:
            lines.append("  segments: " + ", ".join(f"{seg.get('segment_id')}={float(seg.get('share', 0)):.1%}" for seg in segments))
        lines.append("  strongest exposures:")
        for exposure in company.get("strongest_exposures", [])[:6]:
            sens = exposure.get("sensitivity") or {}
            magnitude = "qualitative (no supported coefficient)" if exposure.get("qualitative") else f"{sens.get('base')} {exposure.get('financial_line')} per {sens.get('unit') or 'unit'}"
            lines.append(
                f"    - {exposure['factor_id']} -> {exposure['operating_driver']} [{exposure['financial_line']}] "
                f"sign={exposure['direction']:+d} magnitude={magnitude} share={exposure.get('affected_share')} "
                f"hedge={exposure.get('hedge_coverage')} pass_through={exposure.get('pass_through')} "
                f"lag={exposure.get('time_lag')} status={exposure['status']} evidence={exposure.get('supporting_evidence_ids')}"
            )
            lines.append(f"      mechanism: {exposure['mechanism']}")
        if company.get("shock_summary"):
            lines.append("  shocks:")
            for scenario_id, scenario in company["shock_summary"].items():
                shocks_desc = ", ".join(f"{item.get('factor_id')} {item.get('spec', item.get('label', item.get('delta')))}" for item in scenario.get("shock_inputs", []))
                lines.append(f"    scenario {scenario_id}: {shocks_desc}")
                for line, data in scenario.get("financial_estimate_changes", {}).items():
                    changes = ", ".join(f"Q{row['period'] + 1} {_fmt_change(row['delta'])} (baseline {row.get('baseline')}, after {row.get('baseline_after')})" for row in data.get("periods", []))
                    lines.append(f"      {line}: {changes}")
                for driver in scenario.get("operating_driver_changes", []):
                    changes = ", ".join(f"Q{row['period'] + 1} {_fmt_change(row['delta'])}" for row in driver.get("changes", []) if abs(row.get("delta", 0)) > 1e-12)
                    if changes:
                        lines.append(f"      driver {driver['node_id']}: {changes}")
                for qual in scenario.get("qualitative_dependencies", []):
                    lines.append(f"      qualitative: {qual.get('cause_id')} -> {qual.get('effect_id')} ({qual.get('mechanism')})")
                for row in scenario.get("break_even", []):
                    lines.append(
                        f"      break_even {row.get('edge_id')}: coefficient={row.get('coefficient_status')} required_factor_move={row.get('required_factor_move_for_threshold')} gap={row.get('gap')}"
                    )
        risks = company.get("unresolved_risks", {})
        unresolved = risks.get("unresolved_dependencies", [])
        qualitative = risks.get("qualitative_dependencies", [])
        if unresolved or qualitative:
            lines.append("  unresolved risks:")
            for item in unresolved[:6]:
                lines.append(f"    - unresolved: {item.get('description') or item.get('node_id')} reason={item.get('reason')} next={item.get('next_question')}")
            for item in qualitative[:6]:
                lines.append(f"    - qualitative: {item.get('cause_id')} -> {item.get('effect_id')} ({item.get('reason')})")
        sources = company.get("sources", [])
        lines.append(f"  sources ({len(sources)}): " + ", ".join(source["evidence_id"] for source in sources[:20]))
        lines.append(f"  mermaid: invest drivers-case --company {company_id} --format mermaid")
    lines.append("")
    lines.append("Graph compilation:")
    compiled = report.get("graph_compilation", {}).get("synthetic_baseline", {})
    lines.append(f"  synthetic baseline: nodes={compiled.get('node_count')} edges={compiled.get('edge_count')} DAG={compiled.get('is_dag')}")
    lines.append(f"  pruned_by_materiality: {[item.get('edge_id') for item in report.get('materiality_and_recursion', {}).get('pruned_edges', [])]}")
    lines.append(f"  duplicates_removed: {[item.get('dropped_edge_id') for item in report.get('materiality_and_recursion', {}).get('duplicates_removed', [])]}")
    lines.append(f"  overlap_resolutions: {report.get('materiality_and_recursion', {}).get('overlap_resolutions', [])}")
    cycles = report.get("graph_compilation", {}).get("cycle_validation", {})
    lines.append(f"  time_lagged_feedback: {cycles.get('time_lagged_feedback', {}).get('representable_with_lags')} compiled_DAG={cycles.get('time_lagged_feedback', {}).get('compiled_is_dag')}")
    lines.append(f"  same_period_cycle_rejected: {cycles.get('same_period_cycle', {}).get('prohibited_cycle_rejection', {}).get('rejected')}")
    cache = report.get("cache_and_invalidation", {})
    lines.append(f"  selective_invalidation: invalidated={cache.get('brent_update', {}).get('invalidated_consumers')} unaffected={cache.get('brent_update', {}).get('unaffected_consumers')}")
    lines.append(f"  point_in_time_replay: before={cache.get('replay_before_update', {}).get('status')} after={cache.get('replay_after_update', {}).get('status')}")
    lines.append("")
    lines.append(f"Manifest: fingerprint={report['manifest']['fingerprint']}")
    return "\n".join(lines) + "\n"


def render_dependencies_mermaid(report: dict, company_id: str | None = None) -> str:
    """Render one company's dependency graph as Mermaid."""
    companies = report.get("companies", {})
    if company_id is None:
        if len(companies) != 1:
            raise ValueError("mermaid output requires --company when multiple companies are selected")
        company_id = next(iter(companies))
    if company_id not in companies:
        raise ValueError(f"unknown company for mermaid export: {company_id}")
    return companies[company_id]["mermaid"] + "\n"


def _fmt_num(value, digits: int = 3) -> str:
    if value is None:
        return "n/a"
    try:
        return f"{float(value):+.{digits}f}"
    except (TypeError, ValueError):
        return str(value)


def render_dependencies_research_text(report: dict) -> str:  # pylint: disable=too-many-branches,too-many-statements,too-many-locals
    """Render company-level Milestone 5.1 research reports for CLI inspection."""
    lines = [
        report["title"],
        f"run={report['run_id']} as_of={report['as_of']} ai_mode={report['separation']['ai_mode']} model={report['separation'].get('model')}",
    ]
    cost = report.get("cost_and_cache", {})
    lines.append(
        f"AI snapshot: calls={cost.get('recorded_snapshot_ai_calls', 0)} input_tokens={cost.get('recorded_snapshot_input_tokens', 0)} "
        f"output_tokens={cost.get('recorded_snapshot_output_tokens', 0)} cost_usd={cost.get('recorded_snapshot_cost_usd', 0.0)} "
        f"cost_eur={cost.get('recorded_snapshot_cost_eur', 0.0)}"
    )
    lines.append(
        f"Milestone development usage: calls={cost.get('global_development_ai_calls', 0)} input_tokens={cost.get('global_development_input_tokens', 0)} "
        f"output_tokens={cost.get('global_development_output_tokens', 0)} cost_usd={cost.get('global_development_cost_usd', 0.0)} "
        f"cost_eur={cost.get('global_development_cost_eur', 0.0)} budget_eur={cost.get('milestone_budget_eur', 3.0)} "
        f"remaining_eur={cost.get('budget_remaining_eur')}"
    )
    lines.append(
        f"Sources/cache: unique_sources={cost.get('external_sources_retrieved', 0)} cached_http_hits={cost.get('http_cache_hits', 0)} "
        f"external_http_calls_during_recorded_run={cost.get('http_external_calls', 0)} AI_new_evidence={cost.get('ai_new_evidence_count', 0)} "
        f"pre_acquired_seed_evidence={cost.get('pre_acquired_seed_evidence_count', 0)}"
    )
    materiality = report.get("materiality_summary", {})
    lines.append(
        f"Dependency totals: accepted={materiality.get('total_accepted_dependencies')} methods={materiality.get('dependency_counts_by_method')} "
        f"bands={materiality.get('materiality_bands')} (counts and estimated materiality are distinct; impacts not additive across overlapping routes)"
    )
    lines.append("Validation checks:")
    for check in report.get("validation_checks", []):
        lines.append(f"  - {check['status']}: {check['name']} — {check['detail']}")
    empirical = report.get("empirical_models", [])
    if empirical:
        lines.append("")
        lines.append("Empirical model safeguards:")
        for model in empirical:
            audit = model.get("audit", {})
            lines.append(
                f"  - {model['edge_id']}: method={model['method']} sample={audit.get('sample_size')} coverage={audit.get('coverage_start')}..{audit.get('coverage_end')} "
                f"frequency={audit.get('frequency')} transform={audit.get('transform')} selected_lag={audit.get('selected_lag')} r2={audit.get('r2')} "
                f"selected_beta={audit.get('selected_beta')} slope_range=({audit.get('slope_low')},{audit.get('slope_high')}) "
                f"causal_status={model.get('causal_status')}"
            )
            lines.append(f"    lags_tested={[(r.get('lag'), round(r.get('beta', 0), 4), round(r.get('t_stat', 0), 2)) for r in audit.get('lags_tested', [])]}")
            lines.append(f"    spurious_checks={audit.get('spurious_correlation_checks')}")
            lines.append(f"    stability={audit.get('stability')} structural_break={audit.get('structural_break')}")
            lines.append(f"    out_of_sample={audit.get('out_of_sample')}")
            lines.append(f"    regime={audit.get('regime')}")
            lines.append(f"    limitations={model.get('limitations')}")
    benchmark = report.get("comparable_benchmarks", [])
    if benchmark:
        lines.append("")
        lines.append("Comparable benchmark:")
        for row in benchmark:
            lines.append(f"  - {row.get('subject')}: {row.get('results')}")
            lines.append(f"    inputs={row.get('inputs')} limitations={row.get('limitations')}")
    for company_id, company in report.get("companies", {}).items():
        lines.extend(["", f"=== {company['company']} [{company_id}] {company['reporting_currency']} {company['unit']} ==="])
        lines.append(f"  notes: {company.get('notes')}")
        counts = company.get("dependency_counts", {})
        mat = company.get("materiality_summary", {})
        lines.append(
            f"  dependencies: total={counts.get('total_accepted_dependencies')} by_method={counts.get('by_method')} bands={counts.get('materiality_bands')} unresolved_rejected={counts.get('unresolved_or_rejected')}"
        )
        lines.append(
            f"  materiality: max_scenario_impact_pct_by_line={mat.get('max_scenario_impact_pct_by_line')} material>=1%={mat.get('material_dependency_count_ge_1pct')} sum_abs_indicator={mat.get('sum_abs_edge_max_impact_pct_indicator'):.2f}%"
        )
        if company.get("segments"):
            lines.append("  segments: " + ", ".join(f"{seg.get('segment_id')}={seg.get('share')}" for seg in company["segments"]))
        lines.append("  quantified / estimated dependencies:")
        for exposure in company.get("quantified_dependencies", []) + company.get("proxy_or_assumption_dependencies", []):
            sens = exposure.get("sensitivity") or {}
            lines.append(
                f"    - [{exposure['estimation_method']}] {exposure['cause_id']} -> {exposure['effect_id']} ({exposure['financial_line']}) "
                f"sign={exposure['direction']:+d} sensitivity low/base/high={sens.get('low')}/{sens.get('base')}/{sens.get('high')} {sens.get('unit')} "
                f"class={exposure['evidence_class']} band={exposure['materiality_band']} max_scenario_impact_pct={exposure.get('max_scenario_impact_pct')} "
                f"confidence={exposure['confidence']} causal={exposure['causal_status']}"
            )
            lines.append(f"      mechanism: {exposure['mechanism']}")
            audit = exposure.get("calculation_audit", {})
            lines.append(f"      calculation: formula={audit.get('formula')} substituted={audit.get('substituted_formula')} constants={audit.get('constants_used')}")
            if audit.get("inputs"):
                lines.append(
                    "      inputs: "
                    + "; ".join(
                        f"{inp['name']}={inp.get('base')} (low={inp.get('low')}, high={inp.get('high')}, unit={inp.get('unit')}, assumption={inp.get('assumption')}, evidence={inp.get('evidence_ids')})"
                        for inp in audit.get("inputs", [])
                    )
                )
            if audit.get("empirical"):
                emp = audit["empirical"]
                lines.append(f"      empirical: sample={emp.get('sample_size')} lag={emp.get('selected_lag')} r2={emp.get('r2')} beta={emp.get('selected_beta')} regime={emp.get('regime')}")
            for scenario_id, impact in exposure.get("scenario_impacts", {}).items():
                if abs(impact.get("total_delta", 0.0)) > 1e-12 or (impact.get("change_pct") or 0) != 0:
                    lines.append(
                        f"      scenario {scenario_id}: total_delta={impact.get('total_delta'):.3f} low/high={impact.get('total_low'):.3f}/{impact.get('total_high'):.3f} "
                        f"baseline={impact.get('baseline')} change_pct={impact.get('change_pct')}"
                    )
            lines.append(f"      limitations: {exposure.get('estimation_limitations')}")
            lines.append(f"      uncertainty: {exposure.get('uncertainty')}")
            lines.append(f"      evidence: {exposure.get('supporting_evidence_ids')}")
        if company.get("unquantified_dependencies"):
            lines.append("  unquantified / refused dependencies:")
            for exposure in company["unquantified_dependencies"]:
                lines.append(
                    f"    - [{exposure['estimation_method']}] {exposure['cause_id']} -> {exposure['effect_id']} ({exposure['financial_line']}) "
                    f"mechanism={exposure['mechanism']} missing_information={exposure.get('missing_information')} "
                    f"reason={exposure.get('calculation_audit', {}).get('reason')} evidence={exposure.get('supporting_evidence_ids')}"
                )
        lines.append("  scenario-specific financial impacts:")
        for scenario_id, data in company.get("scenario_impacts", {}).items():
            lines.append(f"    {scenario_id}: {data.get('description')}")
            if data.get("applicable_factor_paths"):
                lines.append("      factor_paths=" + "; ".join(f"{p.get('factor_name')}:{p.get('mode')}:{p.get('input_values')}->{p.get('path_levels')}" for p in data["applicable_factor_paths"]))
            for line, impact in data.get("financial_estimates", {}).items():
                if abs(impact.get("total_delta", 0.0)) > 1e-12:
                    lines.append(
                        f"      {line}: total_delta={impact['total_delta']:.3f} low/high={impact['total_low']:.3f}/{impact['total_high']:.3f} "
                        f"baseline={impact.get('baseline')} pct={impact.get('total_change_pct')} periods={impact.get('periods')}"
                    )
            for node_id, driver in data.get("operating_drivers", {}).items():
                if abs(driver.get("total_delta", 0.0)) > 1e-12:
                    lines.append(f"      driver {node_id}: total_delta={driver['total_delta']:.3f} {driver.get('unit')}")
            if data.get("qualitative_impacts"):
                lines.append(f"      qualitative={[item.get('cause_id') for item in data['qualitative_impacts']]}")
            if data.get("break_even"):
                lines.append(f"      break_even={data['break_even']}")
        lines.append(f"  missing information: {company.get('missing_information')}")
        coverage = company.get("research_coverage", {})
        lines.append(
            f"  research coverage: initial_documents={coverage.get('initial_evidence_count', 0)} "
            f"AI_requests={len(coverage.get('planner_requests', []))} new_evidence={len(coverage.get('new_evidence_ids', []))} "
            f"plan_status={[row.get('source_route') + ':' + str(row.get('status')) for row in coverage.get('execution_ledger', [])]}"
        )
        if coverage.get("planner_assessment"):
            lines.append(f"    planner assessment: {coverage['planner_assessment']}")
        if coverage.get("research_stop_conditions"):
            lines.append(f"    stopping conditions: {coverage['research_stop_conditions']}")
        if coverage.get("additional_information_worth_acquiring"):
            lines.append(f"    additional information worth acquiring: {coverage['additional_information_worth_acquiring']}")
        if coverage.get("rejected_proposals"):
            lines.append(f"    rejected proposals: {coverage['rejected_proposals']}")
        sources = company.get("sources", [])
        lines.append(f"  sources ({len(sources)}):")
        for source in sources[:12]:
            lines.append(
                f"    - {source.get('evidence_id')} [{source.get('origin')}] {source.get('provider')} {source.get('source_url')} "
                f"locator={source.get('locator')} available_at={source.get('available_at')} rights={source.get('rights')}"
            )
        lines.append(f"  mermaid: invest drivers-research --company {company_id} --format mermaid")
    lines.append("")
    lines.append(f"Manifest: fingerprint={report['manifest']['fingerprint']}")
    return "\n".join(lines) + "\n"


def render_dependencies_research_mermaid(report: dict, company_id: str) -> str:
    """Render one Milestone 5.1 company dependency graph as Mermaid."""
    if company_id not in report.get("companies", {}):
        raise ValueError(f"unknown company for mermaid export: {company_id}")
    return report["companies"][company_id]["mermaid"] + "\n"


def render_valuation_report_text(report: dict) -> str:  # pylint: disable=too-many-branches,too-many-statements
    """Render readable company-level independent valuation and decision analysis report."""
    lines = [
        report["title"],
        f"run={report['run_id']} as_of={report['as_of']} milestone={report['milestone']}",
    ]
    cost = report.get("cost_summary", {})
    lines.append(
        f"M6 AI usage: calls={cost.get('milestone_ai_calls', 0)} input_tokens={cost.get('milestone_input_tokens', 0)} "
        f"output_tokens={cost.get('milestone_output_tokens', 0)} estimated_usd={cost.get('milestone_estimated_cost_usd', 0.0)} "
        f"estimated_eur={cost.get('milestone_estimated_cost_eur', 0.0)} budget_eur={cost.get('milestone_budget_eur')} "
        f"remaining_eur={cost.get('milestone_budget_remaining_eur')}"
    )
    sep = report.get("separation", {})
    lines.append(f"Policy: {sep.get('statement')}")
    lines.append(f"Cost of capital: {sep.get('cost_of_capital_double_counting_policy')}")
    lib = report.get("template_library", {})
    lines.append(f"Template library {lib.get('library_version')}: {len(lib.get('templates', []))} templates; statuses={sorted({item.get('status') for item in lib.get('templates', [])})}")
    sources_summary = report.get("sources_retrieved_summary", {})
    lines.append(f"Sources retrieved: unique={sources_summary.get('unique_source_urls_count')} breakdown={sources_summary.get('actual_retrieved_counts')}")
    lines.append("Validation checks:")
    for check in report.get("validation_checks", []):
        lines.append(f"  - {check['status']}: {check['name']} — {check['detail']}")
    for cid in report.get("company_order", list(report.get("companies", {}))):
        company = report["companies"][cid]
        profile = company.get("profile", {})
        lines.extend(["", f"=== {profile.get('name', cid)} [{cid}] {profile.get('ticker')} ({company.get('valuation_currency')}, {company.get('unit')}) ==="])
        lines.append(
            f"  market price={company.get('market_price'):.2f} {company.get('price_currency')} | base value/share={company.get('base_value_per_share'):.2f} | "
            f"upside/downside={company.get('base_upside_downside_pct'):+.1f}% | confidence={(company.get('confidence') or {}).get('confidence_label')} "
            f"| frozen_fingerprint={company.get('frozen_valuation', {}).get('fingerprint')}"
        )
        if company.get("profile_notes"):
            lines.append(f"  business/evidence notes: {company['profile_notes']}")
        for note in company.get("fx_notes", []):
            lines.append(f"  fx note: {note}")
        for note in company.get("derived_notes", []):
            lines.append(f"  derived note: {note}")
        external = company.get("external_crosscheck") or {}
        if external and external.get("comparison"):
            comp = external["comparison"]
            diff = comp.get("difference", {})
            lines.append(
                f"  external cross-check: frozen_before_external_verified={external.get('frozen_before_external_verified')} "
                f"internal={diff.get('internal_value_per_share')} external_target={diff.get('external_target_consensus')} "
                f"internal_vs_external_pct={diff.get('internal_vs_external_pct')} direction={diff.get('direction')} "
                f"grades_consensus={(external.get('grades_consensus') or {}).get('consensus')} "
                f"analyst_estimate_rows={external.get('analyst_estimates_rows')} warnings={external.get('warnings')}"
            )
            for item in comp.get("explanation", {}).get("observable_differences", []):
                lines.append(f"    explanation: {item}")
        else:
            lines.append(f"  external cross-check: {external.get('status') or external.get('note')}")
        lines.append("  selected methods and valuation range:")
        for method in company.get("methods", []):
            outputs = method.get("outputs") or {}
            lines.append(
                f"    - {method['template_id']} v{method.get('template_version')} [{method.get('status')}]: value/share={outputs.get('value_per_share')} "
                f"EV={outputs.get('enterprise_value')} equity={outputs.get('equity_value')} "
                f"range={outputs.get('value_per_share_range')} terminal_share={outputs.get('terminal_value_share')} "
                f"warnings={method.get('warnings')}"
            )
        mc = company.get("method_combination", {})
        lines.append(f"  method combination: consensus={mc.get('consensus')} mechanical_cross_basis_average_prohibited={mc.get('mechanical_cross_basis_average_prohibited')}")
        lines.append(f"  disagreement reasons: {company.get('method_disagreement')}")
        cc = company.get("cost_of_capital") or {}
        if cc:
            lines.append(
                f"  cost of capital: currency={cc.get('currency')} rf={cc.get('risk_free_rate'):.4f} ERP={cc.get('equity_risk_premium'):.4f} "
                f"company_beta={cc.get('company_beta')} bottom_up_beta={(cc.get('bottom_up_beta') or {}).get('relevered_beta')} selected_beta={cc.get('selected_beta'):.4f} "
                f"country_CRP={cc.get('country_risk_premium_weighted'):.4f} COE={cc.get('cost_of_equity'):.4f} "
                f"pre_tax_Kd={(cc.get('cost_of_debt') or {}).get('selected_pre_tax_cost_of_debt'):.4f} tax={cc.get('tax_rate'):.4f} WACC={cc.get('wacc')} "
                f"weights D/E={(cc.get('capital_structure') or {}).get('debt_weight')}/{(cc.get('capital_structure') or {}).get('equity_weight')} warnings={cc.get('warnings')}"
            )
            lines.append(f"    country exposures={cc.get('country_exposures')} basis={cc.get('country_exposure_basis')}")
        assumptions = company.get("assumptions")
        if isinstance(assumptions, list) and assumptions:
            lines.append("  forecast assumptions (provenance distinguished):")
            for row in assumptions:
                lines.append(
                    f"    - {row.get('metric')}: {row.get('values')} provenance={row.get('provenance')} confidence={row.get('confidence')} "
                    f"evidence={row.get('evidence_ids')} rationale={row.get('rationale')}"
                )
        elif isinstance(assumptions, dict):
            lines.append(f"  model assumptions: {assumptions}")
        ai_val = company.get("ai_validation") or {}
        if ai_val:
            lines.append(
                f"  AI forecast requirements/missing: requirements={len(ai_val.get('forecasting_requirements', []))} missing_info={ai_val.get('missing_information')} rejected={ai_val.get('rejected')}"
            )
        base_forecast = company.get("base_forecast") or {}
        if base_forecast.get("rows"):
            lines.append("  base FCFF forecast:")
            lines.append("    year | revenue | EBIT | cash tax | NOPAT | D&A | capex | ΔNWC | SBC | after-tax adj | FCFF")
            for row in base_forecast["rows"]:
                lines.append(
                    f"    {row.get('year')} | {row.get('adjusted_revenue'):.1f} | {row.get('ebit'):.1f} | {row.get('cash_taxes'):.1f} | "
                    f"{row.get('nopat'):.1f} | {row.get('depreciation_amortization'):.1f} | {row.get('capex'):.1f} | "
                    f"{row.get('nwc_change'):.1f} | {row.get('sbc'):.1f} | {row.get('after_tax_earnings_adjustment'):.1f} | {row.get('fcff'):.1f}"
                )
            lines.append(f"    provenance={base_forecast.get('provenance_counts')} sbc_treatment={base_forecast.get('sbc_treatment')} metric_safeguards={base_forecast.get('metric_safeguards')}")
        lines.append("  scenarios (unweighted; shared dependency and assumption overlays explicit):")
        for scenario_id, scenario in (company.get("scenarios") or {}).items():
            audit = (company.get("scenario_audit") or {}).get(scenario_id, {})
            schedule = audit.get("schedule") or {}
            lines.append(
                f"    - {scenario_id}: value/share={scenario.get('value_per_share')} equity={scenario.get('equity_value')} "
                f"upside={(((scenario.get('value_per_share') / company['market_price']) - 1) * 100) if scenario.get('value_per_share') is not None else None}% "
                f"shared_scenario={schedule.get('shared_scenario')} applied_lines={schedule.get('applied_lines')} "
                f"dropped_overlap={schedule.get('dropped_overlapping_lines')} generic_overlay={audit.get('generic_overlay_applied')} "
                f"qualitative={scenario.get('qualitative_dependencies')}"
            )
        lines.append(f"  scenario summary: range={company.get('scenario_summary', {}).get('valuation_range')} unweighted={company.get('scenario_summary', {}).get('unweighted')}")
        if company.get("reverse_dcf"):
            lines.append(f"  market-implied / reverse DCF: {company.get('market_implied_expectations')}")
            lines.append(f"  break-even assumptions: {company.get('break_even')}")
        if company.get("market_implied"):
            lines.append(f"  market-implied: {company.get('market_implied')}")
        if company.get("terminal_value_dependence"):
            lines.append(f"  terminal value dependence: {company.get('terminal_value_dependence')}")
        if company.get("driver_contributions"):
            lines.append(f"  driver contributions: {[(item.get('driver'), round(item.get('value_change', 0), 3)) for item in company['driver_contributions'].get('drivers', [])]}")
        if company.get("sensitivity"):
            for name, table in company["sensitivity"].items():
                if isinstance(table, dict) and "cells" in table:
                    lines.append(f"  sensitivity {name}: rows={table.get('row_parameter')} {table.get('row_values')} cols={table.get('column_parameter')} {table.get('column_values')}")
                    for row in table["cells"]:
                        lines.append(f"    {table.get('row_parameter')}={row.get('row_value')}: {[cell.get('value') for cell in row.get('cells', [])]}")
        failed_checks = [ch for ch in company.get("consistency_checks", []) if not ch.get("passed", True)]
        lines.append(f"  consistency checks: total={len(company.get('consistency_checks', []))} failed_or_warned={[(ch.get('name'), ch.get('message')) for ch in failed_checks[:10]]}")
        lines.append(
            f"  confidence: score={((company.get('confidence') or {}).get('confidence_score'))} label={((company.get('confidence') or {}).get('confidence_label'))} reasons={(company.get('confidence') or {}).get('reasons')}"
        )
        lines.append(f"  missing information: {company.get('missing_information')}")
        lines.append(f"  data gaps: {company.get('data_gaps')}")
        m51 = company.get("milestone_5_1_integration") or {}
        if m51.get("company_has_quantitative_dependencies"):
            lines.append(
                f"  5.1 dependencies integrated: exposures={len(m51.get('strongest_exposures', []))} empirical_models={len(m51.get('empirical_models', []))} scenario_audit={m51.get('scenario_audit')}"
            )
        sources = company.get("sources", [])
        lines.append(f"  sources ({len(sources)}): " + ", ".join(item.get("evidence_id", "") for item in sources[:20]))
    lines.append("")
    lines.append(f"Manifest: fingerprint={report['manifest']['fingerprint']}")
    return "\n".join(lines) + "\n"


def render_valuation_templates_text(templates: list[dict]) -> str:
    """Render valuation template library contracts for CLI inspection."""
    lines = ["Valuation template library"]
    for item in templates:
        lines.append(
            f"- {item['template_id']} v{item['version']} [{item['status']}] {item['name']} ({item['family']}): "
            f"required={item['required_inputs']} refusal_conditions={item['refusal_conditions']} fixture={item['test_fixture_reference']}"
        )
    return "\n".join(lines) + "\n"


def render_stock_valuation_text(report: dict) -> str:
    """Render generic cold-cache stock valuation outputs for CLI inspection."""
    lines = [
        "Generic cold-cache stock valuation",
        f"as_of={report.get('as_of')} tickers={report.get('tickers')} budget_eur={report.get('budget_eur')} remaining_eur={report.get('budget_remaining_eur')}",
        f"cache_root={report.get('cache_root')}",
    ]
    usage = report.get("ai_usage", {})
    lines.append(
        f"AI usage: calls={usage.get('calls')} input_tokens={usage.get('input_tokens')} output_tokens={usage.get('output_tokens')} "
        f"cost_usd={usage.get('estimated_cost_usd')} cost_eur={usage.get('estimated_cost_eur')}"
    )
    for error in report.get("errors", []):
        lines.append(f"ERROR {error.get('ticker')}: {error.get('error')}")
    for item in report.get("results", []):
        valuation = item.get("valuation", {})
        profile = valuation.get("profile", {})
        cc = item.get("cost_of_capital", {})
        lines.append("")
        lines.append(
            f"{item.get('ticker')} {profile.get('name')} [{profile.get('archetype')}] "
            f"price={profile.get('price'):.2f} {profile.get('valuation_currency')} base={valuation.get('base_value_per_share'):.2f} "
            f"upside={valuation.get('base_upside_downside_pct'):.1f}% confidence={(valuation.get('confidence') or {}).get('confidence_label')}"
        )
        lines.append(
            f"  methods={[(m.get('template_id'), round((m.get('outputs') or {}).get('value_per_share', 0.0), 2) if m.get('applicable', True) else 'refused') for m in valuation.get('methods', [])]}"
        )
        lines.append(
            f"  scenarios={ {k: round(v.get('value_per_share', 0.0), 2) for k, v in (valuation.get('scenarios') or {}).items() if isinstance(v, dict) and v.get('value_per_share') is not None} }"
        )
        lines.append(
            f"  cost_of_capital: beta={cc.get('selected_beta')} basis={cc.get('beta_choice_basis')} "
            f"coe={cc.get('cost_of_equity'):.2%} wacc={cc.get('wacc'):.2%} country_crp={cc.get('country_risk_premium_weighted'):.2%}"
        )
        lines.append(
            f"  assumptions_fixture={item.get('assumptions_fixture', {}).get('terminal_growth')} terminal_roi={item.get('assumptions_fixture', {}).get('terminal_roi')} terminal_margin={item.get('assumptions_fixture', {}).get('terminal_margin')}"
        )
        lines.append(f"  stale_metrics={item.get('company_inputs', {}).get('stale_metrics')}")
        lines.append(f"  interventions={item.get('manual_or_deterministic_interventions')}")
        lines.append(f"  unavailable_inputs={item.get('unavailable_inputs')}")
        lines.append(f"  frozen_fingerprint={item.get('frozen_valuation', {}).get('fingerprint')}")
        lines.append(f"  cache={item.get('cache')}")
    return "\n".join(lines) + "\n"
