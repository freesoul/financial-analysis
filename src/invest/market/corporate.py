"""Dated FX rates, corporate actions and split adjustments."""

import math
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from ..errors import FxError, ValidationError


def _parse_date(value: str) -> date:
    return date.fromisoformat(value)


def _parse_datetime(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValidationError("timestamp requires an explicit timezone")
    return parsed.astimezone(UTC)


@dataclass(frozen=True)
class FxRate:
    """Dated FX rate record with source provenance."""

    base: str
    quote: str
    rate: float
    rate_date: date
    available_at: datetime
    source_url: str
    digest: str = ""
    verification: str = "verified"

    def to_dict(self) -> dict:
        """Return a JSON-serializable dictionary representation."""
        return {
            "base": self.base,
            "quote": self.quote,
            "rate": self.rate,
            "rate_date": self.rate_date.isoformat(),
            "available_at": self.available_at.astimezone(UTC).isoformat().replace("+00:00", "Z"),
            "source_url": self.source_url,
            "digest": self.digest,
            "verification": self.verification,
        }


@dataclass(frozen=True)
class FxSelection:
    """Selected FX rate for a conversion direction and date."""

    base: str
    quote: str
    rate: float
    rate_date: date
    available_at: datetime
    source_url: str
    inverted: bool
    direct: bool

    def to_dict(self) -> dict:
        """Return a JSON-serializable dictionary representation."""
        return {
            "base": self.base,
            "quote": self.quote,
            "rate": self.rate,
            "rate_date": self.rate_date.isoformat(),
            "available_at": self.available_at.astimezone(UTC).isoformat().replace("+00:00", "Z"),
            "source_url": self.source_url,
            "inverted": self.inverted,
            "direct": self.direct,
        }


class FxTable:
    """Point-in-time FX rate table."""

    def __init__(self, rates: list[FxRate]) -> None:
        for rate in rates:
            if rate.rate <= 0 or not math.isfinite(rate.rate):
                raise ValidationError("FX rate must be positive and finite")
        self.rates = list(rates)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "FxTable":
        """Build an instance from a dictionary."""
        rates = []
        for item in payload.get("fx_rates", []):
            rates.append(
                FxRate(
                    base=item["base"].upper(),
                    quote=item["quote"].upper(),
                    rate=float(item["rate"]),
                    rate_date=_parse_date(item["rate_date"]),
                    available_at=_parse_datetime(item["available_at"]),
                    source_url=item.get("source_url", ""),
                    digest=item.get("digest", ""),
                    verification=item.get("verification", "verified"),
                )
            )
        return cls(rates)

    def select(
        self,
        base: str,
        quote: str,
        as_of: datetime,
    ) -> FxSelection:
        """Select an available rate, fact or evidence record at a cutoff."""
        if as_of.tzinfo is None:
            raise ValidationError("as_of requires an explicit timezone")
        as_of = as_of.astimezone(UTC)
        base = base.upper()
        quote = quote.upper()
        if base == quote:
            return FxSelection(
                base=base,
                quote=quote,
                rate=1.0,
                rate_date=as_of.date(),
                available_at=as_of,
                source_url="identity",
                inverted=False,
                direct=True,
            )
        available = [rate for rate in self.rates if rate.available_at <= as_of and rate.rate_date <= as_of.date()]
        direct = [rate for rate in available if rate.base == base and rate.quote == quote]
        inverse = [rate for rate in available if rate.base == quote and rate.quote == base]
        candidates: list[tuple[FxRate, bool]] = [(rate, False) for rate in direct]
        candidates.extend((rate, True) for rate in inverse)
        if not candidates:
            raise FxError(f"no FX rate for {base}/{quote} available at {as_of.isoformat().replace('+00:00', 'Z')}")
        record, inverted = max(candidates, key=lambda item: (item[0].rate_date, item[0].available_at))
        factor = 1.0 / record.rate if inverted else record.rate
        return FxSelection(
            base=base,
            quote=quote,
            rate=factor,
            rate_date=record.rate_date,
            available_at=record.available_at,
            source_url=record.source_url,
            inverted=inverted,
            direct=base == record.base and quote == record.quote,
        )

    def convert(self, amount: float, base: str, quote: str, as_of: datetime) -> float:
        """Convert an amount between currencies at a point in time."""
        return amount * self.select(base, quote, as_of).rate


@dataclass(frozen=True)
class CorporateAction:
    """Dated corporate action such as a split, ticker change or delisting."""

    action_id: str
    issuer_id: str
    security_id: str
    action_type: str
    effective_date: date
    announced_at: datetime
    ratio: float | None = None
    old_ticker: str | None = None
    new_ticker: str | None = None
    source_url: str = ""
    locator: str = ""
    verification: str = "verified"
    notes: str = ""

    def validate(self) -> None:
        """Validate fields and raise a validation error on invalid input."""
        if self.action_type not in (
            "split",
            "ticker_change",
            "delisting",
            "dividend",
            "merger",
        ):
            raise ValidationError(f"unsupported corporate action: {self.action_type!r}")
        if self.announced_at.tzinfo is None:
            raise ValidationError("announced_at requires an explicit timezone")
        if self.ratio is not None and (self.ratio <= 0 or not math.isfinite(self.ratio)):
            raise ValidationError("corporate action ratio must be positive and finite")
        if self.action_type == "split" and self.ratio is None:
            raise ValidationError("split action requires a ratio")
        if self.action_type == "ticker_change" and (not self.old_ticker or not self.new_ticker):
            raise ValidationError("ticker change requires old_ticker and new_ticker")

    def to_dict(self) -> dict:
        """Return a JSON-serializable dictionary representation."""
        return {
            "action_id": self.action_id,
            "issuer_id": self.issuer_id,
            "security_id": self.security_id,
            "action_type": self.action_type,
            "effective_date": self.effective_date.isoformat(),
            "announced_at": self.announced_at.astimezone(UTC).isoformat().replace("+00:00", "Z"),
            "ratio": self.ratio,
            "old_ticker": self.old_ticker,
            "new_ticker": self.new_ticker,
            "source_url": self.source_url,
            "locator": self.locator,
            "verification": self.verification,
            "notes": self.notes,
        }


def load_corporate_actions(payload: dict[str, Any]) -> list[CorporateAction]:
    """Load corporate actions from a payload."""
    actions = []
    for item in payload.get("corporate_actions", []):
        action = CorporateAction(
            action_id=item["action_id"],
            issuer_id=item["issuer_id"],
            security_id=item["security_id"],
            action_type=item["action_type"],
            effective_date=_parse_date(item["effective_date"]),
            announced_at=_parse_datetime(item["announced_at"]),
            ratio=float(item["ratio"]) if item.get("ratio") is not None else None,
            old_ticker=item.get("old_ticker"),
            new_ticker=item.get("new_ticker"),
            source_url=item.get("source_url", ""),
            locator=item.get("locator", ""),
            verification=item.get("verification", "verified"),
            notes=item.get("notes", ""),
        )
        action.validate()
        actions.append(action)
    return actions


def apply_split(quantity: float, price_per_unit: float, ratio: float) -> tuple[float, float]:
    """Adjust quantity and per-unit price for a stock split ratio."""
    if quantity < 0:
        raise ValidationError("quantity cannot be negative")
    if ratio <= 0 or not math.isfinite(ratio):
        raise ValidationError("split ratio must be positive and finite")
    return quantity * ratio, price_per_unit / ratio
