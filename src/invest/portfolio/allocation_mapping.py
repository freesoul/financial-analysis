# pylint: disable=line-too-long
"""Milestone 7.2 reliability — canonical position -> allocation asset-class mapping.

The earlier adapter silently bucketed every unrecognised position into equities.
This module instead maps each position to a **detailed** asset class using the
canonical economic classification and the currency model, aggregates to the coarse
allocation buckets the optimiser consumes, and reports any unresolved weight
explicitly (it is never redistributed into equities or any other bucket).

Detailed classes (``detailed``):
ordinary_equity, equity_etf, government_bond, corporate_bond, short_duration_bond,
money_market, overnight_rate, listed_precious_metal, physical_precious_metal,
reit, crypto, cash, restricted, unknown.

Coarse allocation buckets (``ASSET_ORDER``): equities, government_bonds,
corporate_bonds, cash, gold, commodities, crypto, real_estate. ``unresolved`` is a
separate, explicit bucket that is reported but not allocated unless the caller
chooses to (it is excluded from the optimisable base and its weight is disclosed).

Mapping is FX/currency aware: a bond fund quoted in EUR but holding USD credit is a
corporate_bond economically (risk class), and its FX exposure is tracked by the
currency model, not double-counted here.
"""

from __future__ import annotations

from .currency_model import asset_risk_class_from, resolve_instrument_currency

# Detailed class -> coarse allocation bucket. ``None`` means "unresolved, not allocated".
DETAILED_TO_COARSE = {
    "ordinary_equity": "equities",
    "equity_etf": "equities",
    "government_bond": "government_bonds",
    "corporate_bond": "corporate_bonds",
    "short_duration_bond": "corporate_bonds",
    "money_market": "cash",
    "overnight_rate": "cash",
    "listed_precious_metal": "gold",
    "physical_precious_metal": "gold",
    "reit": "real_estate",
    "crypto": "crypto",
    "cash": "cash",
    "restricted": None,
    "unknown": None,
}

COARSE_BUCKETS = ("equities", "government_bonds", "corporate_bonds", "cash", "gold", "commodities", "crypto", "real_estate")


def _detailed_from(classification: dict, risk_class: str, name: str | None, canonical_asset_class: str | None = None) -> str:
    """Resolve a detailed asset class: deterministic classification > currency-model
    risk class > broker canonical class (last resort) > unknown.

    Evidence-backed sources (curated classification, OM3G-style currency evidence via
    the risk class) take precedence over the broker's coarse canonical class, so an
    instrument the broker tags generically as equity (e.g. OM3G, a bond ETF) is not
    mis-bucketed. The broker class is only used when nothing else resolves.
    """
    cls_asset = str(classification.get("asset_class") or "").lower()
    structure = str(classification.get("fund_structure") or "").lower()
    upper_name = str(name or "").upper()
    canonical = str(canonical_asset_class or "").lower()

    # 1. Deterministic classification asset_class (strongest evidence).
    if cls_asset == "crypto":
        return "crypto"
    if cls_asset == "listed_precious_metal" or structure == "etc":
        return "listed_precious_metal"
    if cls_asset == "overnight_rate_etf":
        return "overnight_rate"
    if cls_asset == "government_bond":
        return "short_duration_bond" if _is_short_duration(upper_name) else "government_bond"
    if cls_asset == "corporate_bond":
        return "short_duration_bond" if _is_short_duration(upper_name) else "corporate_bond"
    if cls_asset == "reit":
        return "reit"
    if cls_asset == "equity_etf" or structure == "etf":
        return "equity_etf"
    if cls_asset == "equity":
        return "ordinary_equity"
    # 2. Currency-model risk class (evidence-backed, e.g. OM3G -> corporate_bond).
    if risk_class == "government_bond":
        return "short_duration_bond" if _is_short_duration(upper_name) else "government_bond"
    if risk_class == "corporate_bond":
        return "short_duration_bond" if _is_short_duration(upper_name) else "corporate_bond"
    if risk_class == "cash":
        return "money_market"
    if risk_class == "listed_precious_metal":
        return "listed_precious_metal"
    if risk_class == "crypto":
        return "crypto"
    if risk_class == "reit":
        return "reit"
    if risk_class == "equity":
        return "ordinary_equity"
    # 3. Broker canonical class (only when nothing evidence-backed resolved).
    if canonical in {"equity", "equity_etf"}:
        return "ordinary_equity" if canonical == "equity" else "equity_etf"
    if canonical == "government_bond":
        return "government_bond"
    if canonical == "corporate_bond":
        return "corporate_bond"
    if canonical == "cash":
        return "cash"
    return "unknown"


def _is_short_duration(name: str) -> bool:
    return any(marker in name for marker in ("SHORT DURATION", "SHORT-DURATION", "ULTRA-SHORT", "ULTRASHORT", "0-1", "1-3", "SHORT TERM", "SHORT-TERM", "1-2 YR", "SHORT MATURITY"))


def classify_positions_for_allocation(computed: dict, portfolio: dict | None = None) -> dict:
    """Map every position to detailed + coarse asset classes; report unresolved weight.

    ``computed`` is a ``compute_portfolio`` result. ``portfolio`` (canonical) is used
    to look up instrument classification/ISIN when present, else the position's own
    ``instrument`` fields are used.
    """
    instruments = (portfolio or {}).get("instruments") or {}
    restricted_ids = {row.get("instrument_id") for row in ((computed.get("restricted_assets") or {}).get("restricted_positions") or [])}
    detailed_value: dict[str, float] = {}
    coarse_value: dict[str, float] = {bucket: 0.0 for bucket in COARSE_BUCKETS}
    unresolved_equity_fallback = 0
    rows = []
    total = 0.0
    for position in computed.get("positions", []):
        value = float(position.get("market_value_base") or 0.0)
        total += value
        instrument = instruments.get(position.get("instrument_id")) or {}
        classification = instrument.get("classification") or position.get("classification") or {}
        model = resolve_instrument_currency(position, instrument or {"symbol": position.get("symbol"), "isin": position.get("isin")}, classification)
        risk_class = model.get("asset_risk_class") or asset_risk_class_from(classification, position.get("name"))
        instrument_id = position.get("instrument_id")
        canonical_class = position.get("classification_asset_class") or position.get("asset_class")
        # Ignore the generic 'other'/'default'/'fund' sentinels so they stay unresolved.
        if str(canonical_class or "").lower() in {"other", "default", "unknown", "fund", ""}:
            canonical_class = None
        detailed = "restricted" if instrument_id in restricted_ids else _detailed_from(classification, risk_class, position.get("name") or instrument.get("name"), canonical_class)
        detailed_value[detailed] = detailed_value.get(detailed, 0.0) + value
        coarse = DETAILED_TO_COARSE.get(detailed)
        if coarse is not None:
            coarse_value[coarse] += value
        else:
            unresolved_equity_fallback += 1 if detailed == "unknown" else 0
        rows.append(
            {
                "instrument_id": instrument_id,
                "symbol": position.get("symbol"),
                "value_base": round(value, 2),
                "detailed_class": detailed,
                "coarse_class": coarse,
                "economic_currency": model.get("economic_exposure_currency"),
                "trading_currency": model.get("trading_currency"),
                "fx_hedged": model.get("fx_hedged"),
                "classification_source": classification.get("source"),
                "resolved": coarse is not None,
            }
        )
    # Cash row.
    cash = float((computed.get("totals") or {}).get("total_cash") or 0.0)
    if cash:
        coarse_value["cash"] += cash
        detailed_value["cash"] = detailed_value.get("cash", 0.0) + cash
        total += cash
    unresolved_value = detailed_value.get("unknown", 0.0) + detailed_value.get("restricted", 0.0)
    denom = sum(coarse_value.values()) + unresolved_value
    coarse_weights = {bucket: round(value / denom, 8) for bucket, value in coarse_value.items()} if denom else {bucket: 0.0 for bucket in COARSE_BUCKETS}
    return {
        "detailed_weights": {k: round(v / denom, 8) for k, v in detailed_value.items()} if denom else {},
        "coarse_weights": coarse_weights,
        "unresolved_weight": round(unresolved_value / denom, 8) if denom else 0.0,
        "restricted_weight": round(detailed_value.get("restricted", 0.0) / denom, 8) if denom else 0.0,
        "unknown_weight": round(detailed_value.get("unknown", 0.0) / denom, 8) if denom else 0.0,
        "unresolved_instruments": [row["symbol"] for row in rows if not row["resolved"] and row["symbol"]],
        "positions": rows,
        "note": (
            "Unrecognised or restricted positions are reported as unresolved weight and are NOT redistributed "
            "into equities or any other bucket. Detailed classes use the canonical economic classification and "
            "currency model; economic exposures are not double-counted (FX handled by the currency model)."
        ),
    }


def optimisable_weights(classification: dict) -> dict[str, float]:
    """Return coarse weights for the optimiser, renormalising over resolved buckets only.

    The unresolved weight is excluded from the optimisable base and disclosed; the
    caller must decide whether to hold it aside (recommended) rather than force it
    into a class.
    """
    coarse = dict(classification.get("coarse_weights") or {})
    resolved_total = sum(coarse.values())
    if resolved_total <= 0:
        return {bucket: 0.0 for bucket in COARSE_BUCKETS}
    return {bucket: round(value / resolved_total, 8) for bucket, value in coarse.items()}
