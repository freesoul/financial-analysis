# pylint: disable=line-too-long,too-many-return-statements,unused-argument,missing-function-docstring,too-many-locals,too-many-branches,too-many-statements,too-many-arguments,too-many-nested-blocks
"""Look-through economic factor exposure built from shared dependency graphs and portfolio holdings."""

from __future__ import annotations

TAXONOMY = [
    "interest_rates",
    "inflation",
    "credit_spreads",
    "oil_energy",
    "semiconductor_demand_capacity",
    "ai_infrastructure_capex",
    "software_demand",
    "consumer_demand",
    "fx",
    "tariffs_trade_restrictions",
    "supply_chain_disruptions",
    "geopolitical_concentration",
    "regulatory_changes",
]

FACTOR_LABELS = {
    "interest_rates": "Interest rates",
    "inflation": "Inflation",
    "credit_spreads": "Credit spreads",
    "oil_energy": "Oil and energy",
    "semiconductor_demand_capacity": "Semiconductor demand and capacity",
    "ai_infrastructure_capex": "AI infrastructure expenditure",
    "software_demand": "Enterprise software demand",
    "consumer_demand": "Consumer demand",
    "fx": "Foreign exchange",
    "tariffs_trade_restrictions": "Trade restrictions and tariffs",
    "supply_chain_disruptions": "Supply-chain disruptions",
    "geopolitical_concentration": "Geopolitical concentration",
    "regulatory_changes": "Regulatory changes",
    "unmapped": "Unmapped economic exposure",
}


def classify_economic_factor(cause_id: str, name: str = "", mechanism: str = "", factor_key: dict | None = None) -> str:
    text = " ".join([str(cause_id or ""), str(name or ""), str(mechanism or ""), str((factor_key or {}).get("subject") or ""), str((factor_key or {}).get("metric") or "")]).lower()
    if any(term in text for term in ("brent", "crude", "oil", "jet fuel", "fuel", "natural gas", "energy", "refin", "lng")):
        return "oil_energy"
    if any(term in text for term in ("semiconductor", "foundry", "wafer", "wafer output", "chip", "tsmc", "advanced node", "capacity utilization", "top_foundry")):
        return "semiconductor_demand_capacity"
    if any(term in text for term in ("enterprise software", "software demand", "software spending")):
        return "software_demand"
    if any(term in text for term in ("ai capex", "ai capital", "data center", "data-centre", "hyperscaler", "artificial intelligence", "gpu", "ai infrastructure", "cloud capex")):
        return "ai_infrastructure_capex"
    if any(term in text for term in ("credit spread", "high yield", "high-yield", "oas", "default rate", "corporate credit")):
        return "credit_spreads"
    if any(term in text for term in ("interest rate", "treasury yield", "policy rate", "borrowing rate", "refinancing rate", "rate hike", "rate cut", "us ten year")):
        return "interest_rates"
    if any(term in text for term in ("inflation", "cpi", "ppi", "wage growth", "wage cost", "consumer price")):
        return "inflation"
    if any(term in text for term in ("tariff", "trade restriction", "export control", "import duty", "trade barrier", "trade policy")):
        return "tariffs_trade_restrictions"
    if any(term in text for term in ("supply chain", "supply-chain", "shipping", "freight", "port closure", "logistics disruption", "supply disruption")):
        return "supply_chain_disruptions"
    if any(term in text for term in ("geopolitical", "strait of hormuz", "sanction", "war ", "military conflict", "taiwan strait", "country concentration")):
        return "geopolitical_concentration"
    if any(term in text for term in ("regulatory", "regulation", "antitrust", "compliance", "license", "tax policy", "price cap")):
        return "regulatory_changes"
    if any(term in text for term in ("fx", "foreign exchange", "exchange rate", "usd/twd", "twd/usd", "eur/usd", "usd/eur", "currency", "dollar", "euro")):
        return "fx"
    if any(term in text for term in ("consumer demand", "premium air", "travel demand", "air traffic", "retail demand", "customer demand", "volume growth", "demand")):
        return "consumer_demand"
    if cause_id in TAXONOMY:
        return cause_id
    if str(cause_id).startswith("dynamic:"):
        return str(cause_id)
    return f"dynamic:{cause_id}" if cause_id else "unmapped"


def classify_exposure_scope(edge: dict, category_hint: str | None = None) -> str:
    if category_hint in {"direct_balance_sheet", "revenue", "manufacturing", "supplier", "customer", "financing", "indirect_fund"}:
        return category_hint
    text = " ".join([str(edge.get("mechanism") or ""), str(edge.get("scope") or ""), str(edge.get("financial_line") or ""), str(edge.get("cause_id") or "")]).lower()
    if any(term in text for term in ("supplier", "vendor", "feedstock", "input cost", "procurement", "raw material")):
        return "supplier"
    if any(term in text for term in ("customer", "demand", "traffic", "volume", "subscriber", "utilization")):
        return "customer"
    if any(term in text for term in ("manufactur", "foundry", "plant", "production", "fab", "capacity")):
        return "manufacturing"
    if any(term in text for term in ("interest expense", "borrowing", "debt", "credit facility", "financing", "refinanc")):
        return "financing"
    if any(term in text for term in ("balance sheet", "asset", "inventory", "capex", "cash")):
        return "direct_balance_sheet"
    if any(term in text for term in ("revenue", "sales", "price")):
        return "revenue"
    return "direct_balance_sheet"


def _analysis_for_position(analysis_results: dict, position: dict) -> dict | None:
    if not analysis_results:
        return None
    keys = [position.get("listing_id"), position.get("symbol"), position.get("issuer_id"), position.get("instrument_id")]
    for key in keys:
        if key is None:
            continue
        text = str(key).upper()
        for candidate in (text, text.replace(" ", "").replace("-", "_"), str(key)):
            if candidate in analysis_results:
                return analysis_results[candidate]
    # Fallback: match issuer name/sector records by ticker contained in listing_id.
    listing = str(position.get("listing_id") or "").upper()
    for record in analysis_results.values():
        ticker = str(record.get("ticker") or "").upper()
        if ticker and (ticker in listing.split("_") or listing.startswith(ticker + "_")):
            return record
    return None


def _position_category(position: dict) -> str:
    asset_class = str(position.get("asset_class") or "equity").lower()
    if asset_class in {"fund", "etf"}:
        return "indirect_fund"
    if asset_class in {"bond", "money_market", "cash", "crypto", "physical_precious_metal"}:
        return "direct_balance_sheet"
    return "direct_balance_sheet"


def _status_for_edge(edge: dict) -> str:
    method = str(edge.get("estimation_method") or "").upper()
    sensitivity = edge.get("sensitivity") or edge.get("uncertainty")
    has_number = isinstance(sensitivity, dict) and sensitivity.get("base") is not None
    if edge.get("direction") in (0, None) or not has_number:
        return "qualitative_unresolved"
    if method.startswith("E"):
        return "assumption_based"
    if method.startswith(("A", "B", "C", "D")):
        return "verified_quantitative"
    return "qualitative_unresolved"


def _validated_analysis(analysis: dict | None) -> tuple[bool, list[str]]:
    if not analysis:
        return False, ["no_company_analysis"]
    reasons = []
    if analysis.get("eligible_for_portfolio_risk_analysis") is False:
        reasons.append("not_eligible_for_portfolio_risk_analysis")
    reliability = analysis.get("valuation_reliability") or {}
    if reliability.get("central_estimate_refused"):
        reasons.append("central_valuation_estimate_refused")
    if analysis.get("point_estimate_justified") is False:
        reasons.append("point_estimate_not_justified")
    if analysis.get("valuation_available") is False:
        reasons.append("valuation_not_available")
    return len(reasons) == 0, reasons


def economic_factor_exposure_analysis(
    computed: dict,
    portfolio: dict,
    analysis_results: dict | None = None,
    market_data: dict | None = None,
    *,
    config: dict | None = None,
) -> dict:
    analysis_results = analysis_results or {}
    market_data = market_data or {}
    base_currency = str(computed.get("base_currency") or "EUR").upper()
    total_nav = float((computed.get("totals") or {}).get("total_net_assets") or 0.0)
    positions = [p for p in computed.get("positions") or [] if float(p.get("market_value_base") or 0.0) > 0]
    position_by_listing = {}
    for row in positions:
        key = row.get("listing_id") or row.get("instrument_id") or row.get("symbol")
        position_by_listing.setdefault(key, []).append(row)
    factor_records = []
    unmapped_records = []
    analysis_reuse = []
    valuation_inputs_rejected = []
    dependency_edge_count = 0
    shared_factor_count = 0
    taxonomy_dynamic = set()
    # Look-through holdings: allocate fund value to underlying exposures and keep uncovered residual as fund-level indirect exposure.
    lookthrough_rows = portfolio.get("lookthrough_holdings") or []
    lookthrough_by_fund = {}
    for row in lookthrough_rows:
        fund_id = row.get("fund_instrument_id") or row.get("fund_listing_id")
        lookthrough_by_fund.setdefault(str(fund_id), []).append(row)

    def _record_slice(
        slice_record: dict,
        value: float,
        *,
        category: str,
        source: str,
        edge: dict | None = None,
        factor_hint: str | None = None,
        analysis: dict | None = None,
        position: dict | None = None,
        extra: dict | None = None,
    ):
        nonlocal dependency_edge_count, shared_factor_count
        if value <= 0:
            return
        identity = slice_record or position or {}
        if edge is not None:
            dependency_edge_count += 1
            cause_id = str(edge.get("cause_id") or "")
            factor_name = str(edge.get("factor_name") or edge.get("cause_name") or cause_id)
            factor_id = classify_economic_factor(cause_id, factor_name, str(edge.get("mechanism") or ""), edge.get("factor_key"))
            if factor_id.startswith("dynamic:"):
                taxonomy_dynamic.add(factor_id)
            status = _status_for_edge(edge)
            direction = edge.get("direction")
            sensitivity = edge.get("sensitivity") or edge.get("uncertainty")
            affected_share = edge.get("affected_share")
            affected_share = 1.0 if affected_share is None else max(0.0, min(1.0, float(affected_share)))
            pass_through = edge.get("pass_through")
            pass_through = 0.0 if pass_through is None else max(0.0, min(1.0, float(pass_through)))
            hedge = float(edge.get("hedge_coverage") or 0.0)
            # Match transmission semantics: protection = (1 - hedge) * (1 - pass_through_offset);
            # pass_through here is the fraction offset/passed through, not retained exposure.
            protection = max(0.0, 1.0 - min(1.0, max(0.0, hedge))) * max(0.0, 1.0 - min(1.0, max(0.0, pass_through))) if pass_through is not None else max(0.0, 1.0 - min(1.0, max(0.0, hedge)))
            net_share = affected_share * protection
            exposure_value = value * net_share
            scope = classify_exposure_scope(edge)
            if scope == "indirect_fund":
                scope = category
            record = {
                "position_id": identity.get("lot_id") or identity.get("listing_id"),
                "listing_id": identity.get("listing_id"),
                "symbol": identity.get("symbol"),
                "issuer_id": identity.get("issuer_id"),
                "issuer_name": identity.get("issuer_name"),
                "asset_class": identity.get("asset_class"),
                "taxonomy_factor": factor_id,
                "taxonomy_label": FACTOR_LABELS.get(factor_id, factor_id),
                "raw_factor_id": cause_id,
                "factor_name": factor_name,
                "exposure_category": scope,
                "exposure_value_base": exposure_value,
                "gross_slice_value_base": value,
                "affected_share": affected_share,
                "pass_through_offset": pass_through,
                "hedge_coverage": hedge,
                "effective_exposure_share": net_share,
                "sensitivity_status": status,
                "sensitivity_direction": direction,
                "sensitivity_payload": sensitivity,
                "estimation_method": edge.get("estimation_method"),
                "evidence_ids": edge.get("evidence_ids") or edge.get("supporting_evidence_ids") or [],
                "financial_line": edge.get("financial_line"),
                "scope": edge.get("scope"),
                "source": source,
                "edge_id": edge.get("edge_id") or edge.get("dependency_id"),
                "provenance": "shared_economic_dependency_graph",
                "is_additive_exposure_slice": False,
                "overlap_group": f"factor_map:{listing_key(identity)}",
                **(extra or {}),
            }
            factor_records.append(record)
        else:
            if factor_hint is None and analysis:
                # derive from explicit map or sector mapping
                factor_hint = None
            if factor_hint is None:
                factor_hint = _default_factor_for_exposure(identity, category, market_data, analysis)
            if factor_hint is None:
                unmapped_records.append(
                    {
                        "position_id": identity.get("lot_id") or identity.get("listing_id"),
                        "listing_id": identity.get("listing_id"),
                        "symbol": identity.get("symbol"),
                        "issuer_id": identity.get("issuer_id"),
                        "asset_class": identity.get("asset_class"),
                        "exposure_category": category,
                        "exposure_value_base": value,
                        "source": source,
                        "reason": "no_dependency_or_mapping_found_unmapped_not_zero",
                        **(extra or {}),
                    }
                )
                return
            if factor_hint.startswith("dynamic:"):
                taxonomy_dynamic.add(factor_hint)
            factor_records.append(
                {
                    "position_id": identity.get("lot_id") or identity.get("listing_id"),
                    "listing_id": identity.get("listing_id"),
                    "symbol": identity.get("symbol"),
                    "issuer_id": identity.get("issuer_id"),
                    "issuer_name": identity.get("issuer_name"),
                    "asset_class": identity.get("asset_class"),
                    "taxonomy_factor": factor_hint,
                    "taxonomy_label": FACTOR_LABELS.get(factor_hint, factor_hint),
                    "raw_factor_id": factor_hint,
                    "factor_name": factor_hint,
                    "exposure_category": category,
                    "exposure_value_base": value,
                    "gross_slice_value_base": value,
                    "affected_share": 1.0,
                    "pass_through": 1.0,
                    "hedge_coverage": 0.0,
                    "effective_exposure_share": 1.0,
                    "sensitivity_status": "qualitative_unresolved",
                    "sensitivity_direction": None,
                    "sensitivity_payload": None,
                    "estimation_method": "asset_class_or_sector_mapping",
                    "evidence_ids": [],
                    "source": source,
                    "provenance": "asset_class_or_sector_mapping",
                    "is_additive_exposure_slice": True,
                    "overlap_group": f"factor_map:{listing_key(identity)}",
                    **(extra or {}),
                }
            )

    def listing_key(position: dict) -> str:
        return str(position.get("listing_id") or position.get("instrument_id") or position.get("symbol") or "unknown")

    # Direct positions and fund lookthrough.
    for position in positions:
        key = position.get("listing_id") or position.get("instrument_id") or position.get("symbol")
        fund_rows = (
            lookthrough_by_fund.get(str(position.get("instrument_id"))) or lookthrough_by_fund.get(str(position.get("listing_id"))) or lookthrough_by_fund.get(str(position.get("symbol"))) or []
        )
        market_value = float(position.get("market_value_base") or 0.0)
        asset_class = str(position.get("asset_class") or "").lower()
        analysis = _analysis_for_position(analysis_results, position)
        validated, invalid_reasons = _validated_analysis(analysis)
        if analysis:
            analysis_reuse.append(
                {
                    "position_id": position.get("lot_id"),
                    "symbol": position.get("symbol"),
                    "issuer_id": position.get("issuer_id"),
                    "analysis_ticker": analysis.get("ticker"),
                    "market_value_base": market_value,
                    "issuer_level_research_reused": True,
                    "price_not_transferred": True,
                    "validated_for_valuation_stress": validated,
                    "reasons": invalid_reasons,
                }
            )
        if fund_rows and asset_class in {"fund", "etf"}:
            covered_value = 0.0
            for lt in fund_rows:
                value = float(lt.get("exposure_value") or 0.0)
                if not value and lt.get("weight") is not None:
                    value = market_value * float(lt.get("weight") or 0.0)
                value = min(value, max(0.0, market_value - covered_value)) if covered_value < market_value else 0.0
                if value <= 0:
                    continue
                covered_value += value
                synthetic_position = {
                    "lot_id": f"{position.get('lot_id') or key}:lookthrough:{lt.get('underlying_instrument_id')}",
                    "listing_id": lt.get("underlying_instrument_id") or lt.get("underlying_listing_id") or key,
                    "instrument_id": lt.get("underlying_instrument_id"),
                    "symbol": lt.get("underlying_instrument_id"),
                    "issuer_id": lt.get("issuer_id"),
                    "issuer_name": lt.get("issuer_name") or lt.get("issuer_id"),
                    "asset_class": lt.get("asset_class") or "equity",
                    "sector": lt.get("sector"),
                    "country": lt.get("country"),
                }
                underlying_analysis = _analysis_for_position(analysis_results, synthetic_position)
                underlying_valid, underlying_reasons = _validated_analysis(underlying_analysis)
                edges = _analysis_edges(underlying_analysis)
                if edges:
                    for edge in edges:
                        _record_slice(
                            synthetic_position,
                            value,
                            category="indirect_fund",
                            source="etf_lookthrough_dependency",
                            edge=edge,
                            analysis=underlying_analysis,
                            position=position,
                            extra={
                                "lookthrough_fund": position.get("symbol"),
                                "underlying_weight": lt.get("weight"),
                                "issuer_research_reused": True,
                                "underlying_analysis_validated": underlying_valid,
                            },
                        )
                else:
                    factor_hint = _map_lookup(market_data, synthetic_position, underlying_analysis) or _sector_default(synthetic_position)
                    _record_slice(
                        synthetic_position,
                        value,
                        category="indirect_fund",
                        source="etf_lookthrough_mapping",
                        factor_hint=factor_hint,
                        analysis=underlying_analysis,
                        position=position,
                        extra={
                            "lookthrough_fund": position.get("symbol"),
                            "underlying_weight": lt.get("weight"),
                            "underlying_analysis_validated": underlying_valid,
                            "underlying_reasons": underlying_reasons,
                        },
                    )
            residual = max(0.0, market_value - covered_value)
            if residual > 1e-9:
                _record_slice(
                    position,
                    residual,
                    category="indirect_fund",
                    source="fund_uncovered_residual",
                    factor_hint=_map_lookup(market_data, position, analysis) or _sector_default(position),
                    analysis=analysis,
                    position=position,
                    extra={"lookthrough_coverage_ratio": covered_value / market_value if market_value else 0.0},
                )
            continue
        # Non-fund direct position (or fund without lookthrough rows)
        edges = _analysis_edges(analysis)
        if edges:
            for edge in edges:
                _record_slice(
                    position,
                    market_value,
                    category=_position_category(position),
                    source="dependency_graph",
                    edge=edge,
                    analysis=analysis,
                    position=position,
                    extra={"analysis_validated_for_fundamental_stress": validated},
                )
        else:
            factor_hint = _map_lookup(market_data, position, analysis) or _sector_default(position)
            _record_slice(position, market_value, category=_position_category(position), source="factor_mapping_no_dependency_edges", factor_hint=factor_hint, analysis=analysis, position=position)
        # Fundamental valuation sensitivities from isolated factor valuations if research validated.
        if analysis and not invalid_reasons:
            dep_by_id = {row.get("edge_id"): row for row in ((analysis.get("dependencies") or {}).get("dependencies") or []) if isinstance(row, dict)}
            for factor_id, impact in (analysis.get("isolated_factor_valuations") or {}).items():
                if not impact.get("affects_valuation") or not impact.get("dependency_only") or not impact.get("generic_overlay_held_at_zero"):
                    continue
                taxonomy = classify_economic_factor(factor_id, mechanism=str(impact.get("description") or ""))
                iv = impact.get("intrinsic_value_per_share") or {}
                pct_change = iv.get("pct_change")
                factor_shocks = impact.get("factor_shocks") or []
                shock_change_pct = None
                if factor_shocks:
                    shock = factor_shocks[0]
                    base = shock.get("baseline_value") or shock.get("baseline")
                    delta = shock.get("shock_value") or shock.get("delta")
                    if delta is None:
                        path_deltas = shock.get("path_deltas") or {}
                        if isinstance(path_deltas, dict) and path_deltas:
                            first_value = path_deltas.get("0")
                            if first_value is None:
                                first_value = next(iter(path_deltas.values()))
                            delta = first_value
                    if base in (None, 0):
                        for scenario in ((analysis.get("dependencies") or {}).get("scenario_results") or {}).values():
                            for path in scenario.get("factor_paths") or []:
                                if path.get("factor_id") == factor_id and path.get("baseline") not in (None, 0):
                                    base = path.get("baseline")
                                    break
                            if base not in (None, 0):
                                break
                    if base in (None, 0) and str(shock.get("unit") or "").lower() in {"percent", "percentage_points", "pp"} and delta is not None:
                        shock_change_pct = float(delta)
                    elif base not in (None, 0) and delta is not None:
                        shock_change_pct = float(delta) / float(base) * 100.0
                if pct_change is not None and shock_change_pct not in (None, 0):
                    sensitivity_pct_per_1pct = float(pct_change) / float(shock_change_pct)
                    for record in factor_records:
                        if (
                            record.get("position_id") in {position.get("lot_id"), f"{position.get('lot_id') or key}:lookthrough"} or record.get("listing_id") == position.get("listing_id")
                        ) and record.get("taxonomy_factor") == taxonomy:
                            record["fundamental_equity_sensitivity_pct_per_1pct_factor"] = sensitivity_pct_per_1pct
                            record["fundamental_equity_sensitivity_source"] = "isolated_dependency_valuation"
                            record["fundamental_sensitivity_quality"] = "verified_company_specific" if record.get("sensitivity_status") == "verified_quantitative" else "assumption_company_specific"
                            record["fundamental_valuation_impact"] = {
                                "factor_id": factor_id,
                                "taxonomy_factor": taxonomy,
                                "description": impact.get("description"),
                                "value_change_pct": pct_change,
                                "factor_shock_change_pct": shock_change_pct,
                                "intrinsic_value_per_share": iv,
                                "financial_statement_adjustments_year1": impact.get("financial_statement_adjustments_year1"),
                                "forecast_fcff": impact.get("forecast_fcff"),
                                "dependency_edges": [
                                    {
                                        "edge_id": (dep_by_id.get(edge.get("edge_id")) or edge).get("edge_id"),
                                        "estimation_method": (dep_by_id.get(edge.get("edge_id")) or edge).get("estimation_method"),
                                        "financial_line": (dep_by_id.get(edge.get("edge_id")) or edge).get("financial_line"),
                                        "direction": (dep_by_id.get(edge.get("edge_id")) or edge).get("direction"),
                                        "direction_status": (dep_by_id.get(edge.get("edge_id")) or edge).get("direction_status"),
                                        "sensitivity": (dep_by_id.get(edge.get("edge_id")) or edge).get("sensitivity") or (dep_by_id.get(edge.get("edge_id")) or edge).get("uncertainty"),
                                        "scope": (dep_by_id.get(edge.get("edge_id")) or edge).get("scope"),
                                        "basis_label": (dep_by_id.get(edge.get("edge_id")) or edge).get("basis_label"),
                                        "financial_statement_schedule": edge.get("financial_statement_schedule") if isinstance(edge, dict) else None,
                                    }
                                    for edge in (impact.get("dependency_edges") or [])
                                ],
                                "generic_overlay_held_at_zero": True,
                                "dependency_only": True,
                            }
        else:
            if analysis and analysis.get("isolated_factor_valuations"):
                valuation_inputs_rejected.append(
                    {
                        "position_id": position.get("lot_id"),
                        "symbol": position.get("symbol"),
                        "reasons": invalid_reasons or ["analysis_not_validated"],
                        "note": "Unreliable/refused intrinsic valuation not used as authoritative risk input.",
                    }
                )

    # Cash and deposits by currency: base cash is nominal principal exposed to rates/inflation;
    # foreign cash additionally retains FX exposure. Overlapping channels share the slice in allocation.
    base_currency = str(computed.get("base_currency") or "EUR").upper()
    cash_by_currency = {}
    for cash_row in computed.get("cash_positions") or []:
        currency = str(cash_row.get("currency") or base_currency).upper()
        value = float(cash_row.get("settled_base") or 0.0) + float(cash_row.get("unsettled_base") or 0.0)
        if value > 0:
            cash_by_currency[currency] = cash_by_currency.get(currency, 0.0) + value
    if not cash_by_currency:
        cash_total = float((computed.get("totals") or {}).get("total_cash") or 0.0)
        if cash_total > 0:
            cash_by_currency[base_currency] = cash_total
    for currency, cash_value in sorted(cash_by_currency.items()):
        cash_position = {
            "lot_id": f"CASH_{currency}",
            "listing_id": f"CASH_{currency}",
            "instrument_id": f"CASH_{currency}",
            "issuer_id": f"cash_{currency}",
            "issuer_name": f"{currency} cash and deposits",
            "asset_class": "cash",
            "symbol": f"CASH_{currency}",
            "currency": currency,
            "quantity": cash_value,
        }
        hints = ["fx", "interest_rates", "inflation"] if currency != base_currency else ["interest_rates", "inflation"]
        for factor_hint in hints:
            _record_slice(
                cash_position,
                cash_value,
                category="direct_balance_sheet",
                source="cash_mapping",
                factor_hint=factor_hint,
                extra={
                    "cash_nominal_preservation": True,
                    "counterparty_exposure": True,
                    "cash_bucket": "base_currency_nominal_cash" if currency == base_currency else "foreign_currency_cash",
                },
            )

    # Aggregate factor exposures (allocated exposure and gross overlapping exposure reported separately).
    factor_aggregates = {}
    for record in factor_records:
        factor_id = record["taxonomy_factor"]
        agg = factor_aggregates.setdefault(
            factor_id,
            {
                "factor_id": factor_id,
                "label": FACTOR_LABELS.get(factor_id, factor_id),
                "allocated_exposure_base": 0.0,
                "gross_overlapping_exposure_base": 0.0,
                "by_category": {},
                "by_sensitivity_status": {"verified_quantitative": 0.0, "assumption_based": 0.0, "qualitative_unresolved": 0.0},
                "positions": [],
                "unresolved_risk": False,
                "verified_quantitative": False,
                "assumption_based": False,
                "qualitative_risk": False,
            },
        )
        allocated = float(record["exposure_value_base"]) / max(1, sum(1 for r in factor_records if r.get("position_id") == record.get("position_id") and r.get("source") == record.get("source")))
        agg["allocated_exposure_base"] += allocated
        agg["gross_overlapping_exposure_base"] += float(record["gross_slice_value_base"])
        agg["by_category"][record["exposure_category"]] = agg["by_category"].get(record["exposure_category"], 0.0) + allocated
        status = record["sensitivity_status"]
        agg["by_sensitivity_status"][status] = agg["by_sensitivity_status"].get(status, 0.0) + allocated
        agg["verified_quantitative"] = agg["verified_quantitative"] or status == "verified_quantitative"
        agg["assumption_based"] = agg["assumption_based"] or status == "assumption_based"
        agg["qualitative_risk"] = agg["qualitative_risk"] or status == "qualitative_unresolved"
        agg["unresolved_risk"] = agg["unresolved_risk"] or status in {"qualitative_unresolved", "assumption_based"}
        agg["positions"].append(
            {
                "symbol": record.get("symbol"),
                "issuer_id": record.get("issuer_id"),
                "position_id": record.get("position_id"),
                "exposure_category": record.get("exposure_category"),
                "allocated_exposure_base": allocated,
                "gross_slice_value_base": record.get("gross_slice_value_base"),
                "sensitivity_status": status,
                "direction": record.get("sensitivity_direction"),
                "sensitivity_payload": record.get("sensitivity_payload"),
                "estimation_method": record.get("estimation_method"),
                "evidence_ids": record.get("evidence_ids"),
                "financial_line": record.get("financial_line"),
                "scope": record.get("scope"),
                "edge_id": record.get("edge_id"),
                "fundamental_equity_sensitivity_pct_per_1pct_factor": record.get("fundamental_equity_sensitivity_pct_per_1pct_factor"),
                "edge_overlap_note": "Multiple edges on one issuer are overlapping exposure channels; allocated exposure is not a sum of independent risks.",
            }
        )
    for agg in factor_aggregates.values():
        agg["share_of_nav"] = (agg["allocated_exposure_base"] / total_nav) if total_nav else 0.0
        agg["gross_share_of_nav"] = (agg["gross_overlapping_exposure_base"] / total_nav) if total_nav else 0.0
    unmapped_total = sum(row["exposure_value_base"] for row in unmapped_records)
    mapped_total = sum(agg["allocated_exposure_base"] for agg in factor_aggregates.values())
    factor_shares = {fid: agg["share_of_nav"] for fid, agg in factor_aggregates.items()}
    concentration_hhi = sum(share * share for share in factor_shares.values() if share > 0)
    top_factors = sorted(
        [
            {"factor_id": fid, "label": agg["label"], "allocated_exposure_base": agg["allocated_exposure_base"], "share_of_nav": agg["share_of_nav"], "unresolved_risk": agg["unresolved_risk"]}
            for fid, agg in factor_aggregates.items()
        ],
        key=lambda row: row["allocated_exposure_base"],
        reverse=True,
    )
    issuer_exposure = {p.get("issuer_id") or p.get("symbol"): p.get("market_value_base") for p in positions}
    # Include lookthrough underlying issuer exposure but note overlap with fund.
    return {
        "base_currency": base_currency,
        "total_nav_base": total_nav,
        "taxonomy": [*TAXONOMY, *sorted(taxonomy_dynamic), "unmapped"],
        "taxonomy_labels": FACTOR_LABELS,
        "factor_exposures": factor_aggregates,
        "exposures": factor_records,
        "unmapped_exposure_base": unmapped_total,
        "unmapped_share_of_nav": (unmapped_total / total_nav) if total_nav else None,
        "unmapped_exposures": unmapped_records,
        "mapped_allocated_exposure_base": mapped_total,
        "mapped_share_of_nav": (mapped_total / total_nav) if total_nav else None,
        "economic_factor_concentration": {"hhi": concentration_hhi, "effective_number_of_factors": (1.0 / concentration_hhi) if concentration_hhi > 0 else None, "top_factors": top_factors},
        "issuer_exposure_base": issuer_exposure,
        "issuer_concentration": {"hhi": sum((v / total_nav) ** 2 for v in issuer_exposure.values() if total_nav and v > 0) if total_nav else None, "positions_count": len(issuer_exposure)},
        "dependency_graph_integration": {
            "dependency_edges_used": dependency_edge_count,
            "distinct_dynamic_factors": sorted(taxonomy_dynamic),
            "shared_economic_dependency_graph": True,
            "unresolved_risk_note": "Qualitative and assumption-based exposures are reported as unresolved/assumption stress risks; they are not treated as zero impact.",
        },
        "analysis_reuse": analysis_reuse,
        "valuation_inputs_rejected": valuation_inputs_rejected,
        "analysis_coverage": {
            "positions_with_any_analysis": len(analysis_reuse),
            "positions_with_validated_analysis": sum(1 for row in analysis_reuse if row.get("validated_for_valuation_stress")),
            "validated_analysis_market_value_base": sum(float(row.get("market_value_base") or 0.0) for row in analysis_reuse if row.get("validated_for_valuation_stress")),
            "validated_analysis_nav_share": (sum(float(row.get("market_value_base") or 0.0) for row in analysis_reuse if row.get("validated_for_valuation_stress")) / total_nav) if total_nav else 0.0,
            "rejected_valuation_inputs_count": len(valuation_inputs_rejected),
        },
        "coverage_block": {
            "positions_count": len(positions),
            "mapped_share_of_nav": (mapped_total / total_nav) if total_nav else None,
            "unmapped_share_of_nav": (unmapped_total / total_nav) if total_nav else None,
            "factor_channels_used": len(factor_aggregates),
            "dependency_edges_used": dependency_edge_count,
            "distinct_dynamic_factors": sorted(taxonomy_dynamic),
            "positions_with_any_analysis": len(analysis_reuse),
            "positions_with_validated_analysis": sum(1 for row in analysis_reuse if row.get("validated_for_valuation_stress")),
            "unmapped_instruments": sorted({row.get("symbol") for row in unmapped_records if row.get("symbol")}),
            "source_notes": (
                "Factor mapping uses an explicit economic_factor_map when present, else deterministic economic classification + sector defaults; unmapped value is reported, never treated as zero."
            ),
        },
        "double_counting_controls": {
            "lookthrough_fund_value_allocated_to_underlyings": True,
            "fund_residual_kept_as_indirect_fund": True,
            "allocated_exposure_is_non_additive_across_overlapping_factor_channels": True,
            "mapped_plus_unmapped_allocated_share": ((mapped_total + unmapped_total) / total_nav) if total_nav else None,
        },
    }


def is_direct_company_edge(edge: dict, analysis: dict | None = None) -> bool:
    """Return True when a dependency edge terminates at a company node.

    Deep upstream expansion adds factor-to-factor propagation edges
    (``upstream_factor -> seed_factor``); those are transmission links, not
    independent holding exposures, and must not be counted again alongside
    the seed factor's direct ``seed_factor -> company.*`` edge.  An edge is
    direct when its ``effect_id`` starts with ``"<company_id>."`` where the
    company id comes from the top-level analysis record (falling back to the
    nested dependencies payload, the edge itself, then the ticker for legacy
    shapes).  Legacy rows without an ``effect_id``/``effect_node``, or with
    no company identifier anywhere, cannot be classified as propagation
    edges and are kept to preserve legacy shape compatibility.
    """
    if not isinstance(edge, dict):
        return False
    effect_id = str(edge.get("effect_id") or edge.get("effect_node") or "").strip()
    if not effect_id:
        return True
    # The top-level analysis company_id is authoritative; nested/edge/ticker
    # identifiers are legacy fallbacks used only when it is absent.
    company_id: str | None = None
    sources: list[dict] = []
    if isinstance(analysis, dict):
        sources.append(analysis)
        identity = analysis.get("identity")
        if isinstance(identity, dict):
            sources.append(identity)
        nested = analysis.get("dependencies")
        if isinstance(nested, dict):
            sources.append(nested)
            company_map = nested.get("company_map")
            if isinstance(company_map, dict):
                sources.append(company_map)
    sources.append(edge)
    for source in sources:
        raw_company_id = source.get("company_id") if isinstance(source, dict) else None
        if raw_company_id and str(raw_company_id).strip():
            company_id = str(raw_company_id).strip()
            break
    if company_id is None and isinstance(analysis, dict):
        ticker = analysis.get("ticker")
        if ticker and str(ticker).strip():
            company_id = str(ticker).strip()
    if company_id is None:
        return True
    return effect_id.lower().startswith(f"{company_id.lower()}.")


def _analysis_edges(analysis: dict | None) -> list[dict]:
    if not analysis:
        return []
    dependencies = analysis.get("dependencies") or {}
    rows = dependencies.get("dependencies") if isinstance(dependencies, dict) else []
    edges = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        lifecycle = row.get("lifecycle") or {}
        if lifecycle.get("validated") is False:
            continue
        if lifecycle.get("superseded_by_edge_id") or str(lifecycle.get("compile_role") or "").startswith("superseded"):
            continue
        if not is_direct_company_edge(row, analysis):
            continue
        edges.append(row)
    return edges


def _map_lookup(market_data: dict, position: dict, analysis: dict | None) -> str | None:
    mapping = market_data.get("economic_factor_map") or {}
    candidates = [
        position.get("listing_id"),
        position.get("instrument_id"),
        position.get("symbol"),
        str(position.get("symbol") or "").upper(),
        position.get("issuer_id"),
        str(position.get("issuer_id") or "").upper(),
        (analysis or {}).get("ticker"),
        str((analysis or {}).get("ticker") or "").upper(),
        position.get("sector"),
        (analysis or {}).get("sector"),
        position.get("asset_class"),
    ]
    for key in candidates:
        if not key:
            continue
        value = mapping.get(key) or mapping.get(str(key))
        if isinstance(value, str):
            if value in TAXONOMY or value.startswith("dynamic:"):
                return value
            return classify_economic_factor(value, value)
        if isinstance(value, list) and value:
            first = value[0]
            if first in TAXONOMY or str(first).startswith("dynamic:"):
                return first
            return classify_economic_factor(first, first)
    return None


def _sector_default(position: dict) -> str | None:
    # Prefer the deterministic economic classification when the broker left the sector
    # generic, so sector-default factors reflect classified instead of coarse brokers data.
    sector = position.get("sector") if position.get("sector") not in (None, "", "Unknown") else ""
    text = f"{sector} {position.get('classification_asset_class') or position.get('asset_class') or ''} {position.get('symbol') or ''} {position.get('name') or ''}".lower()
    if any(t in text for t in ("bond", "fixed", "government", "treasury", "short_duration", "money_market", "cash")):
        return "interest_rates"
    if any(t in text for t in ("crypto", "digital assets", "physical gold", "gold", "precious", "commodit")):
        if "gold" in text or "precious" in text:
            return "inflation"
        return "dynamic:crypto"
    if any(t in text for t in ("technology", "semiconductor", "software", "information technology")):
        return "ai_infrastructure_capex"
    if any(t in text for t in ("energy", "oil", "gas", "petroleum")):
        return "oil_energy"
    if any(t in text for t in ("financial", "bank", "insurance")):
        return "interest_rates"
    if any(t in text for t in ("consumer", "retail", "staples", "discretionary")):
        return "consumer_demand"
    if any(t in text for t in ("industrial", "materials", "manufacturing")):
        return "supply_chain_disruptions"
    if any(t in text for t in ("real estate", "reit")):
        return "interest_rates"
    if "equity" in text or "stock" in text:
        return "consumer_demand"
    return None


def _default_factor_for_exposure(position: dict, category: str, market_data: dict, analysis: dict | None) -> str | None:
    """Resolve an exposure factor from explicit mapping or sector/asset-class fallback."""
    mapped = _map_lookup(market_data, position, analysis)
    if mapped:
        return mapped
    if category == "indirect_fund":
        return "consumer_demand"
    return _sector_default(position)
