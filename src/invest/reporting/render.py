"""Text and JSON renderers for offline, coverage, identity and data reports."""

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
            f"  duty horizons: 1y={duty['one_year_impact_per_share']:.6f}/share  "
            f"3y={duty['three_year_impact_per_share']:.6f}/share  "
            f"terminal_unchanged={duty['terminal_value_unchanged']:.4f}"
        )
        lines.append(f"  evidence: {', '.join(company['evidence_ids'])}")
        lines.append("")

    lines.append("Diagnostics:")
    for message in report["diagnostics"]:
        lines.append(f"  - {message}")
    manifest = report["manifest"]
    lines.append("")
    lines.append(
        f"Manifest: fingerprint={manifest['fingerprint']}  formulas={len(manifest['formulas'])}  "
        f"evidence_records={len(manifest['evidence'])}  skipped={len(manifest['skipped'])}"
    )
    replay_verification = manifest.get("replay_verification")
    if replay_verification:
        lines.append(
            "Replay verification: "
            f"verified={replay_verification['verified']} "
            f"source_run={replay_verification['source_run_id']} "
            f"external_calls={replay_verification['external_calls']}"
        )
    return "\n".join(lines) + "\n"


def render_coverage_text(snapshot: dict) -> str:
    """Render a coverage snapshot as human-readable text."""
    lines: list[str] = []
    lines.append("Pilot worldwide coverage scorecard")
    lines.append(
        f"generated_at={snapshot.get('generated_at')}  mode={snapshot.get('mode')}  "
        f"cost_eur={snapshot.get('cost_incurred_eur', 0.0):.2f}"
    )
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
    gaps = [
        row
        for row in snapshot.get("scorecard", [])
        if row["status"] in ("missing", "limited", "not_integrated", "requires_credentials")
    ]
    lines.append(f"Visible gaps: {len(gaps)}")
    for row in gaps:
        if row["field"] in ("prices_ohlcv", "analyst_views", "fx_rates"):
            continue
        lines.append(
            f"  - {row['company']} / {row['field']}: {row['status']}; {row['limitation']}; fallback: {row['fallback']}"
        )
    lines.append("")
    lines.append("Special cases:")
    for case in snapshot.get("special_cases", []):
        lines.append(
            f"  - {case.get('case_type')}: {case.get('name')} "
            f"{case.get('ordinary_shares_per_unit') or case.get('former_names') or ''}"
        )
    lines.append("")
    lines.append("Limitations:")
    for limitation in snapshot.get("limitations", []):
        lines.append(f"  - {limitation}")
    return "\n".join(lines) + "\n"


def _render_coverage_section(coverage: dict) -> list[str]:
    lines = [
        (
            f"Coverage scorecard: generated_at={coverage['generated_at']} mode={coverage['mode']} "
            f"rows={len(coverage['scorecard'])} gaps={len(coverage['gaps'])}"
        ),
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
        (
            f"Real SEC filing: {filing['issuer_name']} CIK {filing['cik']} "
            f"{filing_meta['form']} accession {filing_meta['accession']}"
        ),
        (
            f"  accepted_at={filing_meta['accepted_at']} report_date={filing_meta['report_date']} "
            f"source={filing_meta['source_url']}"
        ),
        "  Normalized facts (USD_m):",
    ]
    for metric, fact in filing["facts"].items():
        if fact is None:
            lines.append(f"    {metric}: missing")
        else:
            lines.append(
                f"    {metric}: {fact['value']:.3f} {fact['standard_unit']} "
                f"period={fact['period_start']}..{fact['period_end']} tag={fact['original_tag']} "
                f"form={fact['form']} acc={fact['accession']}"
            )
    rec = filing["reconciliation"]
    lines.append(
        f"  Balance reconciliation: {rec['status']} difference={rec['difference']} "
        f"tolerance={rec['tolerance']} — {rec['message']}"
    )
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
        (
            f"  Twitter delisted: before={twitter['before_delisting']['status']} "
            f"after={twitter['after_delisting']['status']} status={twitter['listing_status']} "
            f"valid_to={twitter['valid_to']}"
        ),
        (
            f"  Apple split: ratio={split['ratio']} 100@{split['input_price']} -> "
            f"{split['adjusted_quantity']}@{split['adjusted_price']} verified via {split['source_url']}"
        ),
    ]


def _render_lots_section(lots: dict) -> list[str]:
    lines = [
        (
            f"Lots case: prices_verification={lots['prices_verification']} "
            f"both_lots_preserved={lots['one_issuer_two_currencies_lots_preserved']}"
        )
    ]
    for listing_id, source in (lots.get("price_sources") or {}).items():
        lines.append(
            f"  price {listing_id}: {source['provider']} {source['symbol']} "
            f"close={source['close']} date={source['date']} "
            f"sha256={source['sha256'][:12]} source={source['source_url']}"
        )
    for pair, source in (lots.get("fx_sources") or {}).items():
        lines.append(f"  fx {pair}: {source['provider']} rate={source['rate']} date={source['date']}")
    for issuer in lots["valuation"]["issuers"]:
        lines.append(
            f"  {issuer['issuer_name']}: ordinary_units={issuer['ordinary_units']:.4f} "
            f"value_EUR={issuer['value_reporting']:.4f}"
        )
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
        lines.append(
            f"Replay verification: verified={replay['verified']} "
            f"source_run={replay['source_run_id']} external_calls={replay['external_calls']}"
        )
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
        (
            f"listing {listing['ticker']} MIC={listing['mic']} currency={listing['currency']} "
            f"venue={listing['venue']} active_from={listing['valid_from']} active_to={listing['valid_to']}"
        ),
        (
            f"method={resolution['method']} matched_ticker={resolution.get('matched_ticker')} "
            f"active_listings={len(resolution['active_listings'])}"
        ),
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
        (
            f"  European local ESEF: {esef['document']['entity_name']} "
            f"period_end={esef['period_end']} source={esef['document']['source_url']}"
        ),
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
        (
            f"  Asian local MOPS annual: {mops['annual']['document']['title']} "
            f"units={mops['annual']['document']['unit_label_zh']} / "
            f"{mops['annual']['document']['unit_label_en']}"
        ),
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
        (
            f"  FCFF drivers={bridge['fcff_drivers']:.2f} FCFF OCF bridge="
            f"{bridge['fcff_ocf_bridge']:.2f} difference={bridge['difference']:.2f} "
            f"status={bridge['status']}"
        ),
    ]
    for name, result in cash_flow["scenarios"].items():
        lines.append(
            f"  scenario {name}: EV={result['enterprise_value']:.2f} "
            f"equity={result['equity_value']:.2f} per_share={result['value_per_share']:.2f} "
            f"terminal_share={result['terminal_value_share']:.1%}"
        )
    lines.append(
        "  sensitivity (WACC, g -> per share): "
        + "; ".join(
            f"{row['wacc']:.0%}/{row['terminal_growth']:.1%}={row['value_per_share']:.2f}"
            for row in cash_flow["sensitivity"]
        )
    )
    market = cash_flow.get("market_price_reference")
    if market:
        lines.append(
            f"  market reference: {market['provider']} {market['symbol']} "
            f"close={market['close']} {market['currency']} date={market['date']} "
            "(not used in intrinsic value)"
        )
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
        lines.append(
            f"  {unit['source']}: {unit['normalization']} -> {unit['standard_unit']} "
            f"(example {unit['example_raw_value']} -> {unit['example_standard_value']})"
        )
    lines.extend(["", "Translated evidence:"])
    for row in report["asian_local_filing"]["translation_evidence"][:8]:
        lines.append(
            f"  {row['metric']}: {row['original_label']} -> {row['translated_label']} "
            f"[{row['translation_evidence']['review_status']}]"
        )
    release = report["corrected_release"]
    lines.extend(
        [
            "",
            "Corrected release (TSMC 6-K -> 6-K/A):",
            (
                f"  before {release['before_cutoff']}: {release['before_claim']['text']} "
                f"({release['before_claim']['claim_id']})"
            ),
            (
                f"  after {release['after_cutoff']}: {release['after_claim']['text']} "
                f"({release['after_claim']['claim_id']})"
            ),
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
        lines.append(
            f"Replay verification: verified={replay['verified']} "
            f"source_run={replay['source_run_id']} external_calls={replay['external_calls']}"
        )
    return "\n".join(lines) + "\n"
