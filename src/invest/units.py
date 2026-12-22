"""Unit-aware quantities and deterministic unit conversion."""

from dataclasses import dataclass

from .errors import UnitMismatchError

_UNIT_SCALE = {
    "fraction": ("ratio", 1.0),
    "percent": ("ratio", 0.01),
    "percentage_point": ("ratio", 0.01),
    "bps": ("ratio", 0.0001),
    "EUR_m": ("EUR_m", 1.0),
    "EUR_bn": ("EUR_m", 1000.0),
    "EUR": ("EUR", 1.0),
    "USD_m": ("USD_m", 1.0),
    "USD_bn": ("USD_m", 1000.0),
    "USD": ("USD", 1.0),
    "shares_m": ("shares_m", 1.0),
    "shares": ("shares", 1.0),
    "USD_per_EUR": ("EURUSD", 1.0),
    "USDEUR": ("EURUSD", 1.0),
    "years": ("time", 1.0),
    "year": ("time", 1.0),
    "barrel": ("volume", 1.0),
    "barrels": ("volume", 1.0),
    "litre": ("volume", 1.0),
    "liter": ("volume", 1.0),
    "million_barrels": ("volume", 1e6),
    "USD_per_bbl": ("USD_per_volume", 1.0),
    "USD_per_barrel": ("USD_per_volume", 1.0),
    "USD_per_litre": ("USD_per_volume", 158.987),
    "USD_per_liter": ("USD_per_volume", 158.987),
    "EUR_per_bbl": ("EUR_per_volume", 1.0),
    "EUR_per_barrel": ("EUR_per_volume", 1.0),
    "EUR_per_litre": ("EUR_per_volume", 158.987),
    "USD_per_wafer": ("USD_per_wafer", 1.0),
    "TWD_m": ("TWD_m", 1.0),
    "NTD_m": ("TWD_m", 1.0),
    "TWD": ("TWD", 1.0),
    "TWD_per_USD": ("TWD_per_USD", 1.0),
    "USD_per_TWD": ("USD_per_TWD", 1.0),
    "USD_per_gallon": ("USD_per_volume", 42.0),
    "USD_per_gal": ("USD_per_volume", 42.0),
    "cent_per_gallon": ("USD_per_volume", 0.42),
    "TWD_m_per_percent": ("TWD_m_per_percent", 1.0),
    "USD_per_mmbtu": ("USD_per_energy", 1.0),
    "EUR_per_mwh": ("EUR_per_energy", 1.0),
    "USD_per_tonne": ("USD_per_mass", 1.0),
    "tonne": ("mass", 1.0),
    "kg": ("mass", 0.001),
    "index": ("index", 1.0),
    "count": ("count", 1.0),
    "multiple": ("multiple", 1.0),
}


def _normalize_unit(unit: str) -> tuple[str, float]:
    try:
        return _UNIT_SCALE[unit]
    except KeyError as exc:
        raise UnitMismatchError(f"unknown unit: {unit!r}") from exc


@dataclass(frozen=True)
class Quantity:
    """Numeric value paired with an explicit unit."""

    value: float
    unit: str

    def to(self, expected_unit: str) -> float:
        """Return the value converted to the expected unit."""
        source_dim, source_scale = _normalize_unit(self.unit)
        target_dim, target_scale = _normalize_unit(expected_unit)
        if source_dim != target_dim:
            raise UnitMismatchError(f"inconsistent units: expected {expected_unit!r}, got {self.unit!r}")
        return self.value * source_scale / target_scale

    def converted(self, expected_unit: str) -> "Quantity":
        """Return a quantity converted to the expected unit."""
        return Quantity(self.to(expected_unit), expected_unit)


def require_unit(value: float, actual_unit: str, expected_unit: str) -> float:
    """Convert a value to the expected unit or raise a unit mismatch."""
    return Quantity(value, actual_unit).to(expected_unit)
