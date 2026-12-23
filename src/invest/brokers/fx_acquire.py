# pylint: disable=too-many-branches,too-many-locals
"""Automatic FX rate acquisition for portfolio valuation.

Rates are stored in the project's canonical ``fx_rates`` convention: the value
for a currency is the amount of the portfolio base currency per 1 unit of that
currency (e.g. ``USD: 0.92`` means 1 USD = 0.92 EUR). The ECB reference series
publish units of a currency per EUR, so they are inverted for a EUR base and
triangulated for a non-EUR base.

Fetched (market) rates are kept separate from broker-reported FX used for
reconciliation via distinct source labels; broker rates are never overwritten by
market rates.
"""

from __future__ import annotations

import csv
import io
from datetime import date

ECB_SERIES = "https://data-api.ecb.europa.eu/service/data/EXR/D.{currency}.EUR.SP00.A?lastNObservations={n}&format=csvdata"
DEFAULT_BASE = "EUR"
_RATE_LOOKBACK_OBS = 10


def _normalize_currency(value) -> str | None:
    text = str(value or "").strip().upper()
    return text if len(text) == 3 and text.isalpha() else None


def required_currencies(portfolio: dict) -> list[str]:
    """Determine the foreign currencies present in lots, cash, totals and base."""
    currencies = set()
    base = _normalize_currency(portfolio.get("base_currency")) or DEFAULT_BASE
    for lot in portfolio.get("lots", []):
        for key in ("market_value_currency", "cost_currency", "currency"):
            cur = _normalize_currency(lot.get(key))
            if cur:
                currencies.add(cur)
    for cash in portfolio.get("cash_positions", []):
        cur = _normalize_currency(cash.get("currency"))
        if cur:
            currencies.add(cur)
    for total in portfolio.get("broker_totals", []):
        cur = _normalize_currency(total.get("currency"))
        if cur:
            currencies.add(cur)
    currencies.discard(base)
    return sorted(currencies)


def parse_ecb_csv(text: str, currency: str) -> list[dict]:
    """Return dated observations of units-of-``currency``-per-EUR from ECB CSV."""
    rows = list(csv.DictReader(io.StringIO(text)))
    series = []
    for row in rows:
        if row.get("CURRENCY") != currency or row.get("CURRENCY_DENOM") != "EUR":
            continue
        try:
            value = float(row["OBS_VALUE"])
        except (KeyError, TypeError, ValueError):
            continue
        if value <= 0:
            continue
        series.append({"date": row.get("TIME_PERIOD"), "per_eur": value})
    return sorted(series, key=lambda item: item["date"] or "")


def latest_on_or_before(series: list[dict], as_of: date) -> dict | None:
    """Select the most recent observation on or before ``as_of`` (skips future/stale-out-by-date)."""
    eligible = [item for item in series if item.get("date") and str(item["date"])[:10] <= as_of.isoformat()]
    return eligible[-1] if eligible else None


def compute_rates(per_eur: dict[str, list[dict]], base: str, as_of: date) -> dict:
    """Compute base-per-unit rates with inverse handling and EUR triangulation.

    ``per_eur`` maps currency -> ECB series (units of currency per EUR). Returns
    ``{currency: {"rate": base_per_unit, "as_of": date, "stale": bool, "method": str}}``
    and the inverse EUR rate for the base itself when the base is not EUR.
    """
    base = base.upper()
    result = {}
    # Base observation: EUR per unit of base = 1 / (base per EUR).
    base_obs = latest_on_or_before(per_eur.get(base, []), as_of) if base != "EUR" else None
    if base != "EUR":
        if base_obs is None:
            return {}
        # r_EUR(base): units of base per 1 EUR
        r_eur_base = base_obs["per_eur"]
    else:
        r_eur_base = 1.0
    for currency, series in per_eur.items():
        currency = currency.upper()
        if currency == base:
            continue
        obs = latest_on_or_before(series, as_of)
        if obs is None:
            continue
        # rate(base per 1 unit of currency) = r_EUR(base) / r_EUR(currency)
        rate = r_eur_base / obs["per_eur"]
        stale = (as_of - date.fromisoformat(str(obs["date"])[:10])).days > 3
        method = "inverse_ecb" if base == "EUR" else "triangulated_via_eur"
        result[currency] = {"rate": rate, "as_of": str(obs["date"])[:10], "stale": stale, "method": method, "source": "ECB_reference"}
    # Also expose the base's own ECB observation for completeness (rate vs EUR).
    if base != "EUR" and base_obs is not None:
        # EUR in base units: r_EUR(base) EUR-units per EUR -> 1 EUR = r_EUR(base) units of base
        result.setdefault("EUR", {"rate": r_eur_base, "as_of": str(base_obs["date"])[:10], "stale": False, "method": "triangulated_via_eur", "source": "ECB_reference"})
    return result


def fetch_ecb_series(http_get, currencies: list[str]) -> dict[str, list[dict]]:
    """Fetch ECB daily series per currency using a provided ``http_get(url)->text`` callable."""
    series = {}
    for currency in currencies:
        url = ECB_SERIES.format(currency=currency, n=_RATE_LOOKBACK_OBS)
        try:
            text = http_get(url)
        except Exception:  # pylint: disable=broad-exception-caught
            continue
        if text:
            series[currency] = parse_ecb_csv(text, currency)
    return series


def to_portfolio_payload(rates: dict) -> dict:
    """Convert computed rates into the ``merge_fx_rates`` list payload (market-labelled)."""
    rows = []
    for currency, entry in rates.items():
        rows.append({"currency": currency, "rate": entry["rate"], "as_of": entry["as_of"], "source": "market_ecb"})
    return rows


def acquire_rates(portfolio: dict, http_get, as_of: date) -> dict:
    """Determine required currencies, fetch ECB series and compute base rates."""
    base = _normalize_currency(portfolio.get("base_currency")) or DEFAULT_BASE
    currencies = required_currencies(portfolio)
    # Base observation is needed for triangulation when base != EUR.
    fetch_currencies = currencies + ([base] if base != "EUR" else [])
    series = fetch_ecb_series(http_get, fetch_currencies)
    return compute_rates(series, base, as_of)
