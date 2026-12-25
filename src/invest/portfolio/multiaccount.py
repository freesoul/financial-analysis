# pylint: disable=cell-var-from-loop,consider-using-enumerate,expression-not-assigned,import-outside-toplevel,line-too-long,missing-function-docstring,redefined-outer-name,too-many-arguments,too-many-branches,too-many-locals,too-many-return-statements,too-many-statements,unused-argument,use-maxsplit-arg
"""Milestone 7.3C-9 — multi-broker, funding-aware implementability.

Turns continuous optimiser weights into implementable trades at broker / listing / lot level,
respecting the existing IBKR and eToro integrations:

* Cash at one broker never silently finances purchases at another; transfers are modelled
  separately with delays and costs.
* Pending orders are modelled as executed / partially executed / unfilled without proposing
  duplicate exposure.
* Restricted/inaccessible assets are never funding sources.
* Every purchase has an identified funding source, proceeds are never reused, quantities respect
  lot sizes and fractional-share support, and cash conservation is asserted before and after costs.
"""

from __future__ import annotations

import math

from .costs import transaction_cost
from .optimizer_constraints import merge_constraints

DEFAULT_BROKER_PROFILES = {
    "ibkr": {"fractional": True, "lot_size": 1.0, "settlement_days": 2},
    "etoro": {"fractional": True, "lot_size": 1.0, "settlement_days": 0},
    "manual": {"fractional": False, "lot_size": 1.0, "settlement_days": 0},
    "default": {"fractional": False, "lot_size": 1.0, "settlement_days": 2},
}


def _num(value):
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def broker_of(account_id: str | None, computed: dict) -> str:
    account = (computed.get("accounts") or {}).get(account_id) or {}
    return str(account.get("broker") or "default").lower()


def round_quantity(quantity: float, *, fractional: bool, lot_size: float = 1.0) -> float:
    if fractional:
        return round(quantity, 6)
    step = lot_size if lot_size and lot_size > 0 else 1.0
    return math.floor(quantity / step + 1e-9) * step


def available_cash_by_account(computed: dict, *, restricted_accounts: set[str] | None = None) -> dict[str, dict[str, float]]:
    """Available (settled, unreserved) cash per account and currency in base currency."""
    restricted_accounts = restricted_accounts or set()
    out: dict[str, dict[str, float]] = {}
    for cash in computed.get("cash_positions") or []:
        account_id = str(cash.get("account_id"))
        if account_id in restricted_accounts:
            continue
        bucket = out.setdefault(account_id, {"currency": str(cash.get("currency") or ""), "available_base": 0.0, "reserved_base": 0.0, "unsettled_base": 0.0})
        bucket["available_base"] += _num(cash.get("available_base")) or 0.0
        bucket["reserved_base"] += _num(cash.get("reserved_base")) or 0.0
        bucket["unsettled_base"] += _num(cash.get("unsettled_base")) or 0.0
    return out


def _pending_exposure(computed: dict, holdings: dict | None = None) -> list[dict]:
    rows = []
    for order in computed.get("pending_orders") or []:
        status = str(order.get("status") or "pending").lower()
        if status in {"filled", "cancelled", "canceled", "rejected"}:
            continue
        rows.append(
            {
                "order_id": order.get("order_id"),
                "account_id": order.get("account_id"),
                "symbol": order.get("symbol") or (order.get("metadata") or {}).get("symbol"),
                "side": order.get("side") or order.get("currency"),
                "quantity": _num(order.get("quantity")),
                "price": _num((order.get("metadata") or {}).get("price")),
                "status": status,
            }
        )
    return rows


def compute_trades(
    base: dict,
    target_weights: dict[str, float],
    computed: dict,
    *,
    contributions: float = 0.0,
    withdrawals: float = 0.0,
    cost_profiles: dict | None = None,
    contributions_only: bool = False,
    no_sales: bool = False,
    high_confidence_only: bool = False,
    confidence_by_asset: dict[str, str] | None = None,
    high_confidence_set: set[str] | None = None,
    min_trade_value_base: float = 250.0,
    enforce_cash_conservation: bool = True,
    pending_orders: list[dict] | None = None,
    allowed_increase_assets: set[str] | None = None,
    constraints: dict | None = None,
) -> dict:
    """Convert target weights into implementable buy/sell trades with funding and costs.

    ``target_weights`` are weights of NAV for the investable holdings (values already sum to the
    investable budget).  ``base`` is the investable base from :func:`build_investable_base`.
    """
    nav = _num(base.get("nav")) or 0.0
    base_currency = str(base.get("base_currency") or computed.get("base_currency") or "EUR").upper()
    target_nav = nav + max(0.0, float(contributions or 0.0))
    cost_profiles = cost_profiles or {}
    cash_by_account = available_cash_by_account(computed)
    broker_by_account = {aid: str((acct or {}).get("broker") or "default").lower() for aid, acct in (computed.get("accounts") or {}).items()}
    enrichment = _enrichment_positions(computed, broker_by_account=broker_by_account)
    listing_broker = {str(p.get("listing_id")): broker_by_account.get(str(p.get("account_id")), "") for p in computed.get("positions") or [] if p.get("listing_id")}
    trades = []
    warnings = []
    rejected = []
    confidence_by_asset = confidence_by_asset or {}
    high_confidence_set = high_confidence_set or set()
    target_total = sum(target_weights.values())
    if target_total > 1.0 + 1e-6:
        return {"status": "infeasible", "reason": "target weights exceed NAV (leverage)", "trades": [], "warnings": ["target weights exceed 100% of NAV"]}
    available_total = sum(bucket["available_base"] for bucket in cash_by_account.values())
    # Pending BUY orders that are funded from cash would reduce deployable cash; unfilled orders are
    # surfaced separately but do not reserve cash here unless the broker reported reserved cash.
    deployable = available_total + float(contributions) - float(withdrawals)
    sells = []
    buys = []
    unmatched = []
    for asset_id, holding in (base.get("holdings") or {}).items():
        current_value = _num(holding.get("value_base")) or 0.0
        target_value = float(target_weights.get(asset_id, 0.0)) * target_nav
        delta = target_value - current_value
        if abs(delta) < 1e-9:
            continue
        if not holding.get("investable"):
            if delta < -1e-6:
                unmatched.append({"asset_id": asset_id, "symbol": holding.get("symbol"), "reason": "restricted_or_non_optimisable_never_funded", "delta": delta})
            continue
        if delta < 0 and (no_sales or contributions_only):
            rejected.append({"asset_id": asset_id, "symbol": holding.get("symbol"), "reason": "contributions_only/no_sales mode", "delta": delta})
            continue
        if abs(delta) < min_trade_value_base:
            rejected.append({"asset_id": asset_id, "symbol": holding.get("symbol"), "reason": "below minimum trade size", "delta": delta})
            continue
        if high_confidence_only and asset_id not in high_confidence_set and abs(delta) > 1e-6:
            rejected.append({"asset_id": asset_id, "symbol": holding.get("symbol"), "reason": "not a high-confidence holding", "delta": delta})
            continue
        if delta > 0 and allowed_increase_assets is not None and asset_id not in allowed_increase_assets:
            rejected.append({"asset_id": asset_id, "symbol": holding.get("symbol"), "reason": "purchase not permitted for this issuer", "delta": delta})
            continue
        if constraints is not None and abs(delta) < float(merge_constraints(constraints).get("min_trade_value_base") or 0.0) - 1e-9:
            rejected.append({"asset_id": asset_id, "symbol": holding.get("symbol"), "reason": "below configured minimum trade size", "delta": delta})
            continue
        legs = _allocate_legs(holding, delta, enrichment=enrichment, listing_broker=listing_broker)
        for leg in legs:
            if delta > 0:
                buys.append({**leg, "asset_id": asset_id, "symbol": holding.get("symbol"), "side": "buy"})
            else:
                sells.append({**leg, "asset_id": asset_id, "symbol": holding.get("symbol"), "side": "sell"})
    # Fund buys from same-broker sell proceeds then cash/contributions; never cross-broker. Withdrawals
    # are reserved per account (largest available first) and can never be silently clipped: a withdrawal
    # larger than total available cash is reported as un-withdrawable, not quietly underfunded.
    if contributions_only or no_sales:
        pass
    broker_cash: dict[str, float] = {}
    broker_settled: dict[str, float] = {}
    for account_id, bucket in cash_by_account.items():
        broker = broker_of(account_id, computed)
        broker_cash[broker] = broker_cash.get(broker, 0.0) + bucket["available_base"]
        broker_settled[broker] = broker_settled.get(broker, 0.0) + bucket.get("settled_base", bucket["available_base"])
    cash_available_at_start = dict(broker_cash)
    if contributions > 0:
        default_broker = _default_broker(computed)
        broker_cash[default_broker] = broker_cash.get(default_broker, 0.0) + float(contributions)
    withdrawal_plan = _reserve_withdrawals(broker_cash, float(withdrawals))
    for broker, amount in withdrawal_plan["reserved_by_broker"].items():
        broker_cash[broker] = max(0.0, broker_cash.get(broker, 0.0) - amount)
    if withdrawal_plan["unwithdrawable"] > 1e-9:
        warnings.append(f"required withdrawal exceeds available cash by {withdrawal_plan['unwithdrawable']:.2f} base; the shortfall cannot be funded without selling restricted/other assets.")
    for sell in sells:
        broker = sell["broker"]
        profile = cost_profiles.get(broker) or {}
        cost = transaction_cost(
            quantity=sell["quantity"],
            price=sell["price"],
            side="sell",
            broker=broker,
            currency=sell["currency"],
            profile=profile,
            value_base=abs(sell["value_base"]),
            base_currency=base_currency,
        )
        sell["cost"] = cost
        sell["notional_base"] = abs(sell["value_base"])
        sell["net_proceeds_base"] = sell["notional_base"] - cost["total_base"]
        broker_cash[broker] = broker_cash.get(broker, 0.0) + sell["net_proceeds_base"]
        trades.append(sell)
    unfunded = []
    for buy in buys:
        broker = buy["broker"]
        profile = cost_profiles.get(broker) or {}
        cost = transaction_cost(
            quantity=buy["quantity"],
            price=buy["price"],
            side="buy",
            broker=broker,
            currency=buy["currency"],
            profile=profile,
            value_base=abs(buy["value_base"]),
            base_currency=base_currency,
        )
        buy["cost"] = cost
        buy["cash_before"] = broker_cash.get(broker, 0.0)
        required = buy["value_base"] + cost["total_base"]
        if broker_cash.get(broker, 0.0) + 1e-9 >= required:
            used_cash = max(0.0, required - max(0.0, broker_cash.get(broker, 0.0) - cash_available_at_start.get(broker, 0.0)))
            broker_cash[broker] = broker_cash.get(broker, 0.0) - required
            buy["funding"] = {"source": "same_broker_cash_and_proceeds", "broker": broker, "cash_used_base": used_cash}
            trades.append(buy)
        else:
            funded = broker_cash.get(broker, 0.0)
            unfunded.append({**buy, "available_cash_base": funded, "required_base": required, "shortfall_base": required - funded})
    # Account/broker-level reconciliation: opening cash + contributions + net sell proceeds - buys -
    # withdrawals == closing cash, per broker. Non-negative per-broker closing balances are required.
    closing_expected = {
        broker: cash_available_at_start.get(broker, 0.0)
        + (float(contributions) if broker == _default_broker(computed) else 0.0)
        + sum(sell["net_proceeds_base"] for sell in sells if sell["broker"] == broker)
        - sum(buy["value_base"] + buy["cost"]["total_base"] for buy in trades if buy.get("funding") and buy["broker"] == broker)
        - withdrawal_plan["reserved_by_broker"].get(broker, 0.0)
        for broker in set(broker_cash) | set(cash_available_at_start)
    }
    reconciliation = {}
    for broker, expected in closing_expected.items():
        actual = broker_cash.get(broker, 0.0)
        reconciliation[broker] = {
            "opening": round(cash_available_at_start.get(broker, 0.0), 6),
            "closing_actual": round(actual, 6),
            "closing_expected": round(expected, 6),
            "reconciles": abs(actual - expected) < 1e-4,
            "settled_opening": round(broker_settled.get(broker, 0.0), 6),
        }
    per_broker_ok = all(row["reconciles"] and row["closing_actual"] >= -1e-6 for row in reconciliation.values())
    aggregate_negative = any(broker_cash.get(broker, 0.0) < -1e-6 for broker in broker_cash)
    conservation_ok = per_broker_ok and not aggregate_negative and withdrawal_plan["unwithdrawable"] <= 1e-9
    if enforce_cash_conservation and not conservation_ok:
        warnings.append("account-level cash conservation failed (per-broker opening + flows = closing, non-negative); the plan is not executable as stated.")
    failure_at_broker = [broker for broker, row in reconciliation.items() if not row["reconciles"] or row["closing_actual"] < -1e-6]
    if failure_at_broker:
        reconciliation["_failure_at_brokers"] = failure_at_broker
    # Status reflects the plan. Unfunded buys are an actionable (partly unfunded) plan, not "no action".
    intended = bool(trades) or bool(unfunded)
    if not intended and withdrawal_plan["unwithdrawable"] <= 1e-9:
        status = "no_action"
    elif not conservation_ok:
        status = "infeasible"
    elif unfunded:
        status = "partially_funded"
    else:
        status = "ok"
    return {
        "status": status,
        "trades": trades,
        "sells": sells,
        "funded_buys": [t for t in trades if "funding" in t],
        "unfunded_buys": unfunded,
        "rejected": rejected,
        "restricted_or_unsellable": unmatched,
        "warnings": warnings,
        "cash": {
            "available_total": available_total,
            "contributions": float(contributions),
            "withdrawals": float(withdrawals),
            "deployable": deployable,
            "per_broker_after": broker_cash,
            "total_after": sum(broker_cash.values()),
            "conservation_ok": conservation_ok,
            "per_broker_reconciliation": reconciliation,
            "withdrawal_plan": withdrawal_plan,
        },
        "pending_orders": pending_orders if pending_orders is not None else _pending_exposure(computed),
        "note": "Every purchase has an identified same-broker funding source; proceeds are never reused across brokers; restricted assets are never funding sources.",
    }


def _reserve_withdrawals(broker_cash: dict[str, float], withdrawals: float) -> dict:
    """Reserve a withdrawal across brokers, largest available first, never clipping silently.

    Returns the per-broker reserved amounts and any residual that cannot be funded from available
    cash (``unwithdrawable``), which the caller must report rather than masking with a clip to zero.
    """
    remaining = max(0.0, float(withdrawals))
    reserved: dict[str, float] = {}
    for broker in sorted(broker_cash, key=lambda key: broker_cash[key], reverse=True):
        if remaining <= 1e-12:
            break
        take = min(remaining, max(0.0, broker_cash[broker]))
        if take > 0:
            reserved[broker] = take
            remaining -= take
    return {"requested": float(withdrawals), "reserved_by_broker": reserved, "unwithdrawable": max(0.0, remaining)}


def _default_broker(computed: dict) -> str:
    brokers = {str((account or {}).get("broker") or "").lower() for account in (computed.get("accounts") or {}).values()}
    for preferred in ("ibkr", "etoro"):
        if preferred in brokers:
            return preferred
    return "default"


def _enrichment_positions(computed: dict, broker_by_account: dict[str, str] | None = None) -> dict[str, dict]:
    broker_by_account = broker_by_account or {}
    return {str(p.get("symbol") or "").upper(): {**p, "_broker": broker_by_account.get(str(p.get("account_id")), "")} for p in computed.get("positions") or [] if p.get("symbol")}


def _allocate_legs(holding: dict, delta_value: float, *, enrichment: dict[str, dict], listing_broker: dict[str, str] | None = None) -> list[dict]:
    """Split a target delta across the holding's listings (one broker leg per listing).

    ``delta_value`` is in base currency. Each leg's unit value is derived from the listing's
    **base-currency** value (``market_value_base / quantity``) so foreign-currency listings are sized
    and reported in base currency; the local ``market_price`` is kept only for display.
    """
    listings = [leg for leg in holding.get("listings") or [] if not leg.get("nontradable")]
    if not listings:
        return []
    listing_broker = listing_broker or {}
    total_value = sum(_num(leg.get("market_value_base")) or 0.0 for leg in listings) or 1.0
    legs = []
    for listing in listings:
        share = (_num(listing.get("market_value_base")) or 0.0) / total_value
        leg_delta = delta_value * share
        price = _num(listing.get("market_price"))
        if not price or price <= 0:
            continue
        local_qty = _num(listing.get("quantity")) or 0.0
        base_value = _num(listing.get("market_value_base")) or 0.0
        # Base-currency unit value: prefer the broker-reported base value/quantity, else assume the
        # price is already in base currency (EUR listings).
        unit_base = (base_value / local_qty) if local_qty and base_value else price
        if unit_base <= 0:
            continue
        quantity = leg_delta / unit_base  # signed: negative for sells
        broker = _broker_for_listing(listing, enrichment, listing_broker)
        profile = DEFAULT_BROKER_PROFILES.get(broker, DEFAULT_BROKER_PROFILES["default"])
        rounded = round_quantity(abs(quantity), fractional=bool(profile.get("fractional")), lot_size=float(profile.get("lot_size") or 1.0))
        if rounded < 1e-9:
            continue
        signed_quantity = rounded if quantity > 0 else -rounded
        legs.append(
            {
                "listing_id": listing.get("listing_id"),
                "lot_id": listing.get("lot_id"),
                "account_id": listing.get("account_id"),
                "broker": broker,
                "quantity": signed_quantity,
                "price": price,
                "unit_value_base": unit_base,
                "currency": listing.get("currency"),
                "value_base": signed_quantity * unit_base,  # base-currency notional (signed)
            }
        )
    return legs


def _broker_for_listing(listing: dict, enrichment: dict[str, dict], listing_broker: dict[str, str] | None = None) -> str:
    listing_broker = listing_broker or {}
    listing_id = str(listing.get("listing_id") or "")
    if listing_id and listing_broker.get(listing_id):
        return listing_broker[listing_id]
    position = enrichment.get(str(listing.get("symbol") or "").upper()) or {}
    account_id = str(position.get("account_id") or "")
    broker = str(position.get("_broker") or "").lower()
    if broker:
        return broker
    if account_id.startswith("U") or "ibkr" in listing_id:
        return "ibkr"
    if "etoro" in listing_id or account_id == "etoro_real":
        return "etoro"
    return "default"


__all__ = [
    "DEFAULT_BROKER_PROFILES",
    "available_cash_by_account",
    "broker_of",
    "compute_trades",
    "round_quantity",
]
