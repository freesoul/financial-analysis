"""Multi-currency holding lot valuation and issuer-level aggregation."""

import math
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from ..errors import ValidationError
from .corporate import FxTable
from .identity import IdentityRegistry


@dataclass(frozen=True)
class HoldingLot:
    """Holding lot expressed in listing units."""

    lot_id: str
    account_id: str
    listing_id: str
    units: float
    cost_basis_local: float | None = None
    acquired_date: date | None = None

    def validate(self) -> None:
        """Validate fields and raise a validation error on invalid input."""
        if self.units < 0 or not math.isfinite(self.units):
            raise ValidationError("lot units must be non-negative and finite")
        if self.cost_basis_local is not None and self.cost_basis_local < 0:
            raise ValidationError("cost basis cannot be negative")


@dataclass(frozen=True)
class ValuedLot:
    """Holding lot valued in local and reporting currencies."""

    lot_id: str
    account_id: str
    listing_id: str
    issuer_id: str
    security_id: str
    mic: str
    ticker: str
    units: float
    ordinary_units: float
    local_currency: str
    price_local: float
    value_local: float
    reporting_currency: str
    value_reporting: float
    fx_rate: float
    fx_rate_date: date
    fx_source_url: str
    fx_inverted: bool

    def to_dict(self) -> dict:
        """Return a JSON-serializable dictionary representation."""
        return {
            "lot_id": self.lot_id,
            "account_id": self.account_id,
            "listing_id": self.listing_id,
            "issuer_id": self.issuer_id,
            "security_id": self.security_id,
            "mic": self.mic,
            "ticker": self.ticker,
            "units": self.units,
            "ordinary_units": self.ordinary_units,
            "local_currency": self.local_currency,
            "price_local": self.price_local,
            "value_local": self.value_local,
            "reporting_currency": self.reporting_currency,
            "value_reporting": self.value_reporting,
            "fx_rate": self.fx_rate,
            "fx_rate_date": self.fx_rate_date.isoformat(),
            "fx_source_url": self.fx_source_url,
            "fx_inverted": self.fx_inverted,
        }


def load_lots(payload: dict[str, Any]) -> list[HoldingLot]:
    """Load holding lots from a payload."""
    lots = []
    for item in payload.get("lots", []):
        lot = HoldingLot(
            lot_id=item["lot_id"],
            account_id=item["account_id"],
            listing_id=item["listing_id"],
            units=float(item["units"]),
            cost_basis_local=(float(item["cost_basis_local"]) if item.get("cost_basis_local") is not None else None),
            acquired_date=(date.fromisoformat(item["acquired_date"]) if item.get("acquired_date") else None),
        )
        lot.validate()
        lots.append(lot)
    return lots


def value_lots(
    lots: list[HoldingLot],
    prices_local: dict[str, float],
    registry: IdentityRegistry,
    fx: FxTable,
    as_of: datetime,
    reporting_currency: str = "EUR",
) -> dict:
    """Value holding lots and aggregate them once by issuer."""
    if as_of.tzinfo is None:
        raise ValidationError("as_of requires an explicit timezone")
    by_issuer: dict[str, dict] = {}
    for lot in lots:
        lot.validate()
        listing = registry.listings.get(lot.listing_id)
        if listing is None:
            raise ValidationError(f"unknown listing id: {lot.listing_id}")
        security = registry.securities.get(listing.security_id)
        if security is None:
            raise ValidationError(f"unknown security for listing: {lot.listing_id}")
        issuer = registry.issuers.get(security.issuer_id)
        if issuer is None:
            raise ValidationError(f"unknown issuer for security: {security.security_id}")
        if lot.listing_id not in prices_local:
            raise ValidationError(f"missing local price for listing {lot.listing_id}")
        price_local = float(prices_local[lot.listing_id])
        if price_local < 0 or not math.isfinite(price_local):
            raise ValidationError("local price must be non-negative and finite")
        fx_selection = fx.select(listing.currency, reporting_currency, as_of)
        value_local = lot.units * price_local
        value_reporting = value_local * fx_selection.rate
        ordinary_units = lot.units * security.ordinary_shares_per_unit
        valued = ValuedLot(
            lot_id=lot.lot_id,
            account_id=lot.account_id,
            listing_id=lot.listing_id,
            issuer_id=issuer.issuer_id,
            security_id=security.security_id,
            mic=listing.mic,
            ticker=listing.ticker,
            units=lot.units,
            ordinary_units=ordinary_units,
            local_currency=listing.currency,
            price_local=price_local,
            value_local=value_local,
            reporting_currency=reporting_currency,
            value_reporting=value_reporting,
            fx_rate=fx_selection.rate,
            fx_rate_date=fx_selection.rate_date,
            fx_source_url=fx_selection.source_url,
            fx_inverted=fx_selection.inverted,
        )
        group = by_issuer.setdefault(
            issuer.issuer_id,
            {
                "issuer_id": issuer.issuer_id,
                "issuer_name": issuer.name,
                "ordinary_units": 0.0,
                "value_reporting": 0.0,
                "reporting_currency": reporting_currency,
                "lots": [],
                "warnings": [],
            },
        )
        group["ordinary_units"] += ordinary_units
        group["value_reporting"] += value_reporting
        group["lots"].append(valued.to_dict())
        if listing.status not in ("active", "listed"):
            warning = f"listing {listing.listing_id} status is {listing.status}"
            if warning not in group["warnings"]:
                group["warnings"].append(warning)
    exposures = []
    for issuer_id in sorted(by_issuer):
        group = by_issuer[issuer_id]
        group["lots"] = sorted(group["lots"], key=lambda item: item["lot_id"])
        exposures.append(group)
    return {
        "as_of": as_of.isoformat().replace("+00:00", "Z"),
        "reporting_currency": reporting_currency,
        "issuers": exposures,
    }
