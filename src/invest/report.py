import json


def report_to_json(report: dict) -> str:
    return json.dumps(report, sort_keys=True, indent=2, ensure_ascii=True) + "\n"


def render_text(report: dict) -> str:
    lines: list[str] = []
    lines.append(f"{report['title']}")
    lines.append(
        f"run={report['run_id']}  as_of={report['as_of']}  currency={report['currency']}"
    )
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
