"""Manage manually maintained assets alongside synchronized broker accounts.

Assets are stored as lots on a dedicated ``manual`` "broker" document so broker
synchronization (which only replaces its own account's active state) can never
remove or duplicate them. Manual rows are marked ``external_asset``/``manual``
so sector, geography, analysis and look-through treat them as non-securities.
"""

from __future__ import annotations

import copy
from pathlib import Path

from ..portfolio.accounting import load_portfolio, new_portfolio, save_portfolio
from .errors import BrokerConfigurationError

MANUAL_ACCOUNT = "manual-external"
ASSET_KINDS = ("gold", "metal", "cash", "crypto", "other")


def _new_manual_portfolio(base_currency: str = "EUR") -> dict:
    doc = new_portfolio(base_currency=base_currency, portfolio_id="manual")
    return doc


def load_manual(path: Path) -> dict:
    """Load the manual-assets document, creating an empty one if absent."""
    path = Path(path)
    doc = load_portfolio(path) if path.is_file() else _new_manual_portfolio()
    doc.setdefault("accounts", {}).setdefault(MANUAL_ACCOUNT, {"account_id": MANUAL_ACCOUNT, "broker": "manual", "base_currency": doc.get("base_currency", "EUR")})
    return doc


def _valuation(kind: str, spec: dict) -> tuple[float | None, float | None, str]:
    """Return (unit_price, market_value, valuation_note) in the asset's currency."""
    if kind in ("gold", "metal"):
        weight = spec.get("weight_grams")
        purity = spec.get("purity", 1.0)
        spot = spec.get("spot_price_per_gram")
        if weight is None:
            raise BrokerConfigurationError("metal asset requires weight_grams")
        fine = float(weight) * float(purity)
        unit_price = spot
        value = fine * float(spot) if spot is not None else None
        return unit_price, value, "fine_weight_times_spot"
    if kind == "crypto":
        qty = spec.get("quantity")
        price = spec.get("unit_price")
        if qty is None:
            raise BrokerConfigurationError("crypto asset requires quantity")
        return price, (float(qty) * float(price) if price is not None else None), "quantity_times_unit_price"
    if kind == "cash":
        amount = spec.get("amount")
        if amount is None:
            raise BrokerConfigurationError("cash asset requires amount")
        return 1.0, float(amount), "amount"
    qty = spec.get("quantity", 1.0)
    price = spec.get("unit_price")
    return price, (float(qty) * float(price) if price is not None else None), "quantity_times_unit_price"


def build_asset_lot(kind: str, spec: dict, *, asset_id: str | None = None) -> dict:
    """Create a manual external-asset lot from a validated specification."""
    if kind not in ASSET_KINDS:
        raise BrokerConfigurationError(f"unsupported asset kind: {kind}")
    name = spec.get("name") or spec.get("symbol") or kind
    currency = str(spec.get("currency") or "EUR").upper()
    unit_price, value, note = _valuation(kind, spec)
    lot_id = asset_id or f"manual_{MANUAL_ACCOUNT}_{kind}_{str(name).lower().replace(' ', '_')}"
    liquid = bool(spec.get("liquid", kind not in ("gold", "metal")))
    locked = bool(spec.get("locked", False))
    metadata = {
        "kind": kind,
        "valuation_note": note,
        "valuation_source": spec.get("valuation_source") or "manual_input",
        "acquisition_date": spec.get("acquisition_date"),
        "acquisition_price": spec.get("acquisition_price"),
        "liquid": liquid,
        "locked": locked,
    }
    for key in ("weight_grams", "purity", "spot_price_per_gram", "acquisition_premium_pct", "liquidation_spread_pct", "wallet", "quantity", "unit_price", "amount"):
        if spec.get(key) is not None:
            metadata[key] = spec[key]
    return {
        "account_id": MANUAL_ACCOUNT,
        "lot_id": lot_id,
        "instrument_id": f"manual_{MANUAL_ACCOUNT}_{lot_id}",
        "listing_id": None,
        "issuer_id": None,
        "quantity": spec.get("quantity", spec.get("weight_grams", 1.0)),
        "cost_basis": spec.get("acquisition_price"),
        "cost_currency": currency,
        "market_price": unit_price,
        "market_value": value,
        "market_value_currency": currency,
        "currency": currency,
        "acquisition_date": spec.get("acquisition_date"),
        "source_kind": "manual_asset",
        "external_asset": True,
        "manual": True,
        "locked": locked,
        "nontradable": False,
        "metadata": metadata,
    }


def add_asset(doc: dict, kind: str, spec: dict) -> dict:
    """Add or replace a manual asset lot idempotently by lot id."""
    lot = build_asset_lot(kind, spec)
    existing = {row.get("lot_id"): idx for idx, row in enumerate(doc.get("lots", []))}
    if lot["lot_id"] in existing:
        doc["lots"][existing[lot["lot_id"]]] = lot
    else:
        doc.setdefault("lots", []).append(lot)
    doc.setdefault("instruments", {})[lot["instrument_id"]] = {
        "instrument_id": lot["instrument_id"],
        "issuer_id": None,
        "name": lot["metadata"].get("kind"),
        "asset_class": _asset_class(kind),
        "instrument_type": kind,
        "currency": lot["currency"],
        "external_asset": True,
    }
    return doc


def _asset_class(kind: str) -> str:
    return {"gold": "commodity", "metal": "commodity", "crypto": "crypto", "cash": "cash", "other": "other"}.get(kind, "other")


def remove_asset(doc: dict, lot_id: str) -> bool:
    """Remove a manual asset by lot id; never touches non-manual lots."""
    lots = doc.get("lots", [])
    kept = [row for row in lots if not (row.get("lot_id") == lot_id and row.get("manual"))]
    if len(kept) == len(lots):
        return False
    doc["lots"] = kept
    return True


def save_manual(path: Path, doc: dict) -> None:
    """Persist the manual-assets document atomically."""
    save_portfolio(copy.deepcopy(doc), Path(path))
