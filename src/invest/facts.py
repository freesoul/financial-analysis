"""Shared fact fields and serialization helpers."""

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class FactPeriodUnit:
    """Shared unit and period fields for normalized facts."""

    standard_unit: str
    currency: str
    period_start: date | None
    period_end: date
    instant: date | None
    fiscal_period: str | None

    def period_to_dict(self) -> dict:
        """Return serialized unit and period fields."""
        return {
            "standard_unit": self.standard_unit,
            "currency": self.currency,
            "period_start": self.period_start.isoformat() if self.period_start else None,
            "period_end": self.period_end.isoformat(),
            "instant": self.instant.isoformat() if self.instant else None,
            "fiscal_period": self.fiscal_period,
        }
