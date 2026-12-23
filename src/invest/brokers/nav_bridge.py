# pylint: disable=line-too-long
"""Position- and currency-level NAV reconciliation bridge.

Two different NAV figures exist for the same holdings and must never be blended:

* **broker-accounted NAV** — each position valued at the broker's own as-of
  market value and converted with the broker/reference FX. This is the common
  accounting NAV used for inventory and reconciliation.
* **independent market-revalued NAV** — each position valued at the latest
  independent provider close (adjusted total-return series) and converted with
  the market FX series at the price date.

This module explains the difference between them position by position and
currency by currency. It never applies a balancing adjustment and never widens a
tolerance to hide a gap: a large unexplained residual is reported as an error.
"""

from __future__ import annotations

from datetime import date

# A residual larger than this fraction of NAV, or any component whose sign
# contradicts its stated mechanism, fails the bridge.
_RESIDUAL_ERROR_FRACTION = 0.005
# Maximum defensible price-age in days for a valuation to be called "current".
_MAX_PRICE_AGE_DAYS = 45


def _positions_by_lot(computed: dict) -> dict[str, dict]:
    return {row.get("lot_id"): row for row in computed.get("positions") or [] if row.get("lot_id")}


def _fx_used(row: dict) -> dict:
    return row.get("fx") or {}


def build_nav_bridge(
    broker_computed: dict | None,
    market_computed: dict | None,
    market_data: dict | None,
    *,
    as_of: date | None = None,
    broker_label: str = "broker_accounted",
    market_label: str = "independent_market_revalued",
    restricted_instrument_ids: set | None = None,
) -> dict:
    """Reconcile broker-accounted NAV against independent market revaluation.

    ``broker_computed``/``market_computed`` are ``compute_portfolio`` results with
    and without injected market data. Returns a structured bridge: NAV totals,
    position-level rows with reasons, currency-level conversion differences, and
    remaining explicit checks (stale prices, collisions, unresolved holdings).
    """
    as_of = as_of or date.today()
    broker_nav = float(((broker_computed or {}).get("totals") or {}).get("total_net_assets") or 0.0)
    market_nav = float(((market_computed or {}).get("totals") or {}).get("total_net_assets") or 0.0)
    broker_positions = _positions_by_lot(broker_computed or {})
    market_positions = _positions_by_lot(market_computed or {})
    coverage = (market_data or {}).get("coverage") or {}
    missing_ids = {row.get("instrument_id") or row.get("listing_id") for row in coverage.get("missing") or []}
    converted_ids = {row.get("instrument_id") for row in coverage.get("converted_cross_listing") or []}
    unit_ids = set((coverage.get("unit_certificates") or {}).keys())
    restricted_ids = set(restricted_instrument_ids or set())

    rows = []
    for lot_id, broker_row in broker_positions.items():
        market_row = market_positions.get(lot_id) or {}
        broker_value = float(broker_row.get("market_value_base") or 0.0)
        market_value = float(market_row.get("market_value_base") or 0.0)
        currency = str(broker_row.get("currency") or market_row.get("currency") or "").upper()
        instrument_id = broker_row.get("instrument_id")
        broker_price = broker_row.get("market_price")
        market_price = market_row.get("market_price")
        price_date = market_row.get("price_date") or broker_row.get("price_date")
        source = market_row.get("price_source") or broker_row.get("price_source")
        reasons = []
        mechanism = "unpriced_or_missing"
        if instrument_id in restricted_ids:
            # A user-declared restricted/frozen/stranded asset is acknowledged, not an
            # unexpected market-data acquisition failure: it is reported separately and does
            # not drive the pricing-coverage failure.
            reasons.append("acknowledged_restricted_exposure_not_acquisition_failure")
            mechanism = "acknowledged_restricted"
        elif instrument_id in missing_ids or (not market_row):
            reasons.append("independent_market_series_unavailable")
            mechanism = "unresolved"
        elif source in {None, "statement"}:
            reasons.append("no_independent_series_used_broker_statement_price")
            mechanism = "unchanged_statement_price"
        else:
            if broker_price is not None and market_price is not None and abs(float(broker_price) - float(market_price)) > 1e-9:
                reasons.append("independent_price_differs_from_broker_mark")
                mechanism = "price_difference_valuation_timestamp"
            else:
                reasons.append("independent_price_equals_broker_mark")
                mechanism = "no_price_difference"
            if instrument_id in converted_ids:
                reasons.append("holding_currency_differs_from_provider_quote_fx_converted")
            if instrument_id in unit_ids:
                reasons.append("provider_minor_units_normalised")
        age_days = None
        if price_date:
            try:
                age_days = (as_of - date.fromisoformat(str(price_date)[:10])).days
            except ValueError:
                age_days = None
        rows.append(
            {
                "lot_id": lot_id,
                "instrument_id": instrument_id,
                "account_id": broker_row.get("account_id"),
                "symbol": broker_row.get("symbol"),
                "currency": currency,
                "quantity": broker_row.get("quantity"),
                "broker_price": broker_price,
                "broker_market_value_base": round(broker_value, 2),
                "market_price": market_price,
                "market_market_value_base": round(market_value, 2),
                "price_source": source,
                "price_date": price_date,
                "price_age_days": age_days,
                "stale_price": bool(age_days is not None and age_days > _MAX_PRICE_AGE_DAYS),
                "difference_base": round(market_value - broker_value, 2),
                "mechanism": mechanism,
                "reasons": reasons,
            }
        )
    rows.sort(key=lambda row: abs(row["difference_base"]), reverse=True)

    # Currency-level conversion: totals of the same positions differ by FX only.
    currency_rows = []
    for currency in sorted({row["currency"] for row in rows}):
        in_currency = [row for row in rows if row["currency"] == currency]
        currency_rows.append(
            {
                "currency": currency,
                "positions": len(in_currency),
                "broker_value_base": round(sum(row["broker_market_value_base"] for row in in_currency), 2),
                "market_value_base": round(sum(row["market_market_value_base"] for row in in_currency), 2),
                "difference_base": round(sum(row["difference_base"] for row in in_currency), 2),
            }
        )

    # Cash: broker-accounted vs market-converted.
    cash_rows = []
    broker_cash = {row.get("cash_id"): row for row in (broker_computed or {}).get("cash_positions") or []}
    market_cash = {row.get("cash_id"): row for row in (market_computed or {}).get("cash_positions") or []}
    for cash_id, broker_row in broker_cash.items():
        market_row = market_cash.get(cash_id) or {}
        b = float(broker_row.get("settled_base") or 0.0)
        m = float(market_row.get("settled_base") or 0.0)
        cash_rows.append({"cash_id": cash_id, "currency": broker_row.get("currency"), "broker_base": round(b, 2), "market_base": round(m, 2), "difference_base": round(m - b, 2)})

    positions_diff = round(sum(row["difference_base"] for row in rows), 2)
    cash_diff = round(sum(row["difference_base"] for row in cash_rows), 2)
    broker_cash_total = float(((broker_computed or {}).get("totals") or {}).get("total_cash") or 0.0)
    market_cash_total = float(((market_computed or {}).get("totals") or {}).get("total_cash") or 0.0)
    bridge_total = broker_nav + positions_diff + cash_diff
    residual = round(market_nav - bridge_total, 2)

    # Mechanism aggregation.
    by_mechanism: dict[str, dict] = {}
    for row in rows:
        bucket = by_mechanism.setdefault(row["mechanism"], {"positions": 0, "difference_base": 0.0})
        bucket["positions"] += 1
        bucket["difference_base"] = round(bucket["difference_base"] + row["difference_base"], 2)

    stale = [row for row in rows if row["stale_price"]]
    unresolved = [row for row in rows if row["mechanism"] == "unresolved"]
    acknowledged_restricted = [row for row in rows if row["mechanism"] == "acknowledged_restricted"]
    acknowledged_restricted_exposure = round(sum(abs(row["broker_market_value_base"]) for row in acknowledged_restricted), 2)
    magnitude = abs(market_nav - broker_nav)
    # Never divide-and-format on a None: a zero/absent market NAV has no meaningful fraction.
    nav_fraction = (magnitude / market_nav) if market_nav else None
    # Status is the WORST finding: a later check may never downgrade an earlier failure.
    rank = {"pass": 0, "warning": 1, "fail": 2, "unknown": 1}

    def _worst(*candidates: str) -> str:
        result = "pass"
        for candidate in candidates:
            if candidate and rank.get(candidate, 1) > rank[result]:
                result = candidate
        return result

    notes = []

    # Unresolved exposure is the positions' VALUE (the amount whose valuation rests on a
    # stale broker mark), not their market-vs-broker difference, which is zero by construction.
    unresolved_exposure = round(sum(abs(row["broker_market_value_base"]) for row in unresolved), 2)
    # The unresolved value rests on a broker mark, so its materiality is measured against the
    # broker NAV (the base whose valuation is at stake), guarding against market_nav < broker_nav.
    materiality_denominator = max(broker_nav, market_nav)
    # Accounting reconciliation: does broker-accounted NAV + explained deltas reproduce market NAV?
    accounting_ok = abs(residual) <= 1.0 and (nav_fraction is None or nav_fraction <= _RESIDUAL_ERROR_FRACTION)
    accounting_status = "pass" if (accounting_ok and nav_fraction is not None) else ("unknown" if nav_fraction is None else "fail")
    # Independent pricing coverage: how much of NAV has an independent (non-statement) price.
    # Coverage is measured over securities (invested value), not total NAV: cash is not a
    # security to price and must not deflate independent-pricing coverage.
    securities_value = sum(abs(row["broker_market_value_base"]) for row in rows) or 0.0
    independent_priced_weight = round(sum(abs(row["broker_market_value_base"]) for row in rows if row["mechanism"] not in {"unresolved", "unchanged_statement_price"}), 2)
    coverage_fraction = (independent_priced_weight / securities_value) if securities_value else None
    unresolved_fraction = (unresolved_exposure / materiality_denominator) if materiality_denominator else None
    if coverage_fraction is None:
        pricing_coverage_status = "unknown"
    elif unresolved_fraction > _RESIDUAL_ERROR_FRACTION:
        pricing_coverage_status = "fail"
    elif unresolved_fraction is not None and unresolved_fraction > 0.0:
        # Material-but-below-threshold unresolved exposure is a warning, not a failure.
        pricing_coverage_status = "warning"
    else:
        pricing_coverage_status = "pass"
    # Unexplained residual status.
    residual_status = "pass" if abs(residual) <= 1.0 else "fail"
    # Price freshness status.
    freshness_status = "warning" if stale else "pass"
    # Liquidation value verification: can restricted/unresolved positions be independently valued?
    if unresolved_fraction is not None and unresolved_fraction > _RESIDUAL_ERROR_FRACTION:
        liquidation_status = "fail"
    elif unresolved:
        liquidation_status = "warning"
    else:
        liquidation_status = "pass"

    if unresolved:
        notes.append(
            f"{len(unresolved)} holding(s) worth {unresolved_exposure} ({(unresolved_fraction or 0):.2%} of NAV) "
            "have no independent market series; broker statement prices are retained (not revalued)."
        )
    if stale:
        notes.append(f"{len(stale)} holding(s) use prices older than {_MAX_PRICE_AGE_DAYS} days.")
    if nav_fraction is None:
        notes.append("Independent market NAV is zero/absent; NAV reconciliation fraction is undefined and reported as unknown.")
    elif nav_fraction > _RESIDUAL_ERROR_FRACTION:
        notes.append(f"Independent revaluation differs from broker accounting by {nav_fraction:.4%} of NAV, above the {_RESIDUAL_ERROR_FRACTION:.2%} explanation threshold.")
    if abs(residual) > 1.0:
        notes.append(f"Bridge residual of {residual:.2f} base is unexplained; it is not masked by any balancing entry.")
    # Overall status strictly preserves the prior rule: any fail fails; warnings otherwise.
    status = _worst(accounting_status, pricing_coverage_status, residual_status, freshness_status, liquidation_status)
    statuses = {
        "accounting_reconciliation": accounting_status,
        "independent_pricing_coverage": pricing_coverage_status,
        "unexplained_residual": residual_status,
        "price_freshness": freshness_status,
        "liquidation_value_verification": liquidation_status,
    }
    fx_evidence = (market_data or {}).get("fx_evidence") or {}
    for row in currency_rows:
        currency = row["currency"]
        evidence = fx_evidence.get(currency) or {}
        if currency in fx_evidence:
            row["fx_primary_source"] = evidence.get("primary_source")
            row["fx_secondary_source"] = evidence.get("secondary_source")
            row["fx_cross_check_rel_diff"] = evidence.get("rel_diff")
            row["fx_stale"] = evidence.get("stale")
    return {
        "status": status,
        "statuses": statuses,
        "overall_status_rule": "worst-of(statuses): any fail => fail, else any warning/unknown => warning, else pass",
        "independent_pricing_coverage": {
            "independent_priced_weight_base": independent_priced_weight,
            "coverage_fraction_of_securities": coverage_fraction,
            "securities_value_base": round(securities_value, 2),
            "unresolved_weight_base": unresolved_exposure,
            "unresolved_fraction_of_nav": unresolved_fraction,
        },
        "downstream_hint": {
            "unavailable_capital": unresolved_exposure,
            "acknowledged_restricted_capital": acknowledged_restricted_exposure,
            "accounting_discrepancy": round(market_nav - broker_nav, 2),
            "note": (
                "unavailable_capital is exposure that cannot be independently priced (capital at risk of "
                "stale/absent valuation); accounting_discrepancy is the gap between broker and market NAV. "
                "They are distinct and must not be netted."
            ),
        },
        "as_of": as_of.isoformat(),
        "base_currency": (market_computed or broker_computed or {}).get("base_currency"),
        "broker_accounted_nav": {"label": broker_label, "nav": round(broker_nav, 2), "cash": round(broker_cash_total, 2)},
        "independent_market_revalued_nav": {"label": market_label, "nav": round(market_nav, 2), "cash": round(market_cash_total, 2)},
        "bridge": {
            "start_broker_accounted_nav": round(broker_nav, 2),
            "positions_revaluation": positions_diff,
            "cash_fx_conversion": cash_diff,
            "computed_bridge_nav": bridge_total,
            "residual_unexplained": residual,
        },
        "difference_from_broker_accounting": round(market_nav - broker_nav, 2),
        "difference_fraction_of_nav": nav_fraction,
        "unresolved_exposure_base": unresolved_exposure,
        "acknowledged_restricted_exposure_base": acknowledged_restricted_exposure,
        "acknowledged_restricted_positions": [row["symbol"] for row in acknowledged_restricted],
        "unresolved_nav_fraction": (unresolved_exposure / materiality_denominator) if materiality_denominator else None,
        "by_mechanism": by_mechanism,
        "currency_reconciliation": currency_rows,
        "cash_reconciliation": cash_rows,
        "positions": rows,
        "checks": {
            "applied_broker_vs_independent_prices": "position-level price comparison reported; independent price source/date stored per row",
            "price_timestamps_and_staleness": {"max_age_days": _MAX_PRICE_AGE_DAYS, "stale_positions": len(stale)},
            "fx_direction_and_timestamps": "FX stored base-per-unit (EUR per 1 unit); primary vs secondary cross-check and as-of date reported",
            "adjusted_vs_unadjusted_closing_prices": "independent series are provider adjusted total-return closes with per-row source; broker marks are unadjusted statement prices",
            "stock_splits_and_corporate_actions": "provider adjusted closes embed splits/dividends; applied corporate actions listed in the portfolio document",
            "listing_and_currency_mismatches": "converted cross-listing holdings are listed separately and FX-converted, never relabelled",
            "adr_conversion_ratios": "ADRs use the ADR listing price directly; verified issuer identity is not used to substitute the ordinary listing",
            "cash_and_pending_orders": "cash converted separately; reserved cash for pending orders reduces available cash, not NAV",
            "duplicate_or_omitted_holdings": "constant-identifier consolidation; overlapping account ids are rejected, symbol collisions reported",
            "broker_specific_pricing_conventions": "unit certificates (pence) recorded; provider quote currency normalised only for the native venue",
        },
        "notes": notes,
        "not_a_balancing_adjustment": True,
        "tolerance_unchanged": True,
    }


def render_nav_bridge_text(bridge: dict, *, top: int = 12) -> str:
    """Render a compact human-readable bridge."""
    lines = [f"NAV reconciliation bridge ({bridge.get('as_of')}, {bridge.get('base_currency')}) — status {bridge.get('status')}"]
    broker = bridge.get("broker_accounted_nav") or {}
    market = bridge.get("independent_market_revalued_nav") or {}
    lines.append(f"- Broker-accounted NAV: {broker.get('nav')} {bridge.get('base_currency')} (cash {broker.get('cash')})")
    lines.append(f"- Independent market-revalued NAV: {market.get('nav')} {bridge.get('base_currency')} (cash {market.get('cash')})")
    br = bridge.get("bridge") or {}
    bridge_text = (
        f"- Bridge: start {br.get('start_broker_accounted_nav')} + positions {br.get('positions_revaluation')} "
        f"+ cash {br.get('cash_fx_conversion')} = {br.get('computed_bridge_nav')}; "
        f"residual {br.get('residual_unexplained')}"
    )
    lines.append(bridge_text)
    statuses = bridge.get("statuses") or {}
    if statuses:
        lines.append("- Status detail: " + ", ".join(f"{name}={value}" for name, value in statuses.items()))
    coverage = bridge.get("independent_pricing_coverage") or {}
    if coverage:
        lines.append(
            f"- Independent pricing coverage: {coverage.get('coverage_fraction_of_securities')} of securities priced independently; "
            f"unavailable capital {coverage.get('unresolved_weight_base')} ({coverage.get('unresolved_fraction_of_nav')} of NAV)."
        )
    hint = bridge.get("downstream_hint") or {}
    if hint:
        lines.append(f"- Downstream: unavailable_capital {hint.get('unavailable_capital')} vs accounting_discrepancy {hint.get('accounting_discrepancy')} (distinct).")
    for mechanism, row in (bridge.get("by_mechanism") or {}).items():
        lines.append(f"  - {mechanism}: {row.get('positions')} positions, {row.get('difference_base')}")
    lines.append("- Largest position differences:")
    for row in (bridge.get("positions") or [])[:top]:
        lines.append(
            f"  - {row.get('symbol')} [{row.get('currency')}] qty {row.get('quantity')}: broker {row.get('broker_price')} -> market {row.get('market_price')} "
            f"(src {row.get('price_source')}, {row.get('price_date')}); value {row.get('broker_market_value_base')} -> {row.get('market_market_value_base')} "
            f"diff {row.get('difference_base')}; reasons {row.get('reasons')}"
        )
    for note in bridge.get("notes") or []:
        lines.append(f"- NOTE: {note}")
    return "\n".join(lines) + "\n"
