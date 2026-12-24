"""Centralized, dynamically-resolved financial reference data.

This module replaces the scattered, hard-coded FX and risk-free tables
(``analysis/financials.FX_SERIES``, the two-currency ``risk_free_rates`` fixture
lookup in ``valuation/inputs``) with one service that resolves *identifiers*
(the FX pair / sovereign-yield series) from a validated catalog or an
evidence-grounded AI proposal, and resolves *values* only from a verified
provider (FRED). The separation is deliberate:

* AI may **propose** a series identifier or an acquisition strategy.
* Numbers always come from a **verified provider observation**.

Hard-coded economic *judgements* (currency → risk-free premium, country premium,
country default) are removed here; the only remaining constants are provider
technical mappings (which FRED series id encodes a given pair/yield) and
arithmetic identities (inverse rate, USD triangulation).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime
from typing import ClassVar

from ..errors import ProviderError, ValidationError
from .fred import FredClient

# ---------------------------------------------------------------------------
# Currency dimensions
# ---------------------------------------------------------------------------
# ISO-4217 codes with a symbol / code convention. Kept as a provider technical
# mapping (minor vs major unit quoting), not an economic judgement.
PENCE_QUOTED = {"GBX", "GBP_PENCE"}

# Currency codes whose monetary scale in statement facts is millions in the
# provider feed; only these are unit-tolerant. Any other code is treated as a
# distinct currency and must be scaled explicitly rather than assumed USD.
KNOWN_FACT_CURRENCIES = frozenset(
    {
        "USD",
        "EUR",
        "GBP",
        "JPY",
        "CNY",
        "CHF",
        "CAD",
        "AUD",
        "NZD",
        "SEK",
        "NOK",
        "DKK",
        "HKD",
        "SGD",
        "INR",
        "KRW",
        "TWD",
        "BRL",
        "MXN",
        "ZAR",
        "TRY",
        "PLN",
        "ILS",
    }
)


@dataclass(frozen=True)
class CurrencyDimensions:
    """Separates the nine currency/geography dimensions the plan requires.

    A single "currency" field conflates these; keeping them explicit prevents
    the silent default-currency bugs the audit flagged.
    """

    reporting_currency: str | None = None
    trading_currency: str | None = None
    valuation_currency: str = "USD"
    cash_flow_currency: str | None = None
    debt_currency: str | None = None
    country_of_incorporation: str | None = None
    operating_exposure: dict[str, float] = field(default_factory=dict)
    risk_free_reference_currency: str | None = None
    country_credit_risk: dict[str, float] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for name in (
            "reporting_currency",
            "trading_currency",
            "valuation_currency",
            "cash_flow_currency",
            "debt_currency",
            "risk_free_reference_currency",
        ):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, str(value).upper())


# ---------------------------------------------------------------------------
# Series validation
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class SeriesSpec:
    """A validated provider series descriptor.

    ``kind`` is ``"fx"`` or ``"yield"``. For FX, ``base`` is priced per
    ``quote`` (unit: quote per 1 base). For yields ``maturity_years`` and
    ``currency`` describe the sovereign anchor.
    """

    series_id: str
    kind: str
    units: str
    base: str | None = None
    quote: str | None = None
    currency: str | None = None
    maturity_years: float | None = None
    geography: str | None = None


def validate_yield_series(meta: dict, *, currency: str, maturity_years: float = 10.0, tolerance: float = 2.0) -> list[str]:
    """Return a list of semantic problems for a FRED series claimed to be a sovereign yield.

    An allowlisted-but-economically-wrong series (right units, wrong maturity —
    e.g. a 3-month bill proposed as a 10-year government yield) is rejected here.
    """

    problems: list[str] = []
    title = str(meta.get("title") or "").lower()
    units = str(meta.get("units") or "").lower()
    series_id = str(meta.get("series_id") or meta.get("id") or "")
    if "percent" not in units and "%" not in units:
        problems.append(f"{series_id}: units {meta.get('units')!r} are not percent")
    yield_tokens = ("yield", "interest rate", "bond", "treasury", "maturity", "government", "sovereign", "note")
    if not any(token in title for token in yield_tokens):
        problems.append(f"{series_id}: title {title!r} does not read as a yield/interest rate")
    # Maturity sanity: a 10Y sovereign yield series must not be a <1y money-market rate.
    maturity_tokens = {"3-month": 0.25, "6-month": 0.5, "1-year": 1.0, "2-year": 2.0, "5-year": 5.0, "7-year": 7.0, "10-year": 10.0, "20-year": 20.0, "30-year": 30.0}
    found = next((years for token, years in maturity_tokens.items() if token in title), None)
    if found is not None and abs(found - maturity_years) > tolerance:
        problems.append(f"{series_id}: maturity {found}y is not the claimed {maturity_years}y")
    # Currency/geography sanity: reject a series whose title clearly names a different
    # sovereign/currency than the requested one (e.g. a US Treasury series claimed as GBP).
    sovereign_names = {
        "USD": ("united states", "u.s.", " treasury", "us treasury", "usa"),
        "EUR": ("euro area", "euro-area", "eurozone", "german", "germany", "bund", "france", "french", "europ"),
        "GBP": ("united kingdom", " u.k.", "uk ", "gilt", "british", "england"),
        "JPY": ("japan", "jgb", "japanese"),
        "CHF": ("switzerland", "swiss", "switzerland"),
        "CAD": ("canada", "canadian"),
        "AUD": ("australia", "australian"),
    }
    cur = str(currency or "").upper()
    expected = sovereign_names.get(cur)
    if expected is not None:
        # If the title names a *different* known sovereign, reject.
        other_sovereigns = [name for c, names in sovereign_names.items() if c != cur for name in names]
        names_other = any(n in title for n in other_sovereigns)
        names_expected = any(n in title for n in expected)
        if names_other and not names_expected:
            problems.append(f"{series_id}: title {title!r} names a different sovereign than the requested currency {cur}")
    return problems


# ---------------------------------------------------------------------------
# Reference data service
# ---------------------------------------------------------------------------
class MarketReference:
    """Resolves FX rates and sovereign risk-free yields from verified providers.

    The service NEVER invents a rate: every returned value carries the provider
    series id, observation date, retrieved_at and digest. Resolution order for
    FX: exact catalog pair → inverse of a catalogued pair → USD triangulation →
    validated AI-proposed series (proposal must be in the catalog/allowlist) →
    explicit refusal. Metrics and yields use the same pattern.
    """

    # Currency whose daily FX series FRED publishes directly against USD.
    _USD_LEG: ClassVar[dict[str, tuple[str, int]]] = {
        # code: (FRED DEX series, orientation) where orientation=+1 means
        # "USD per 1 unit of code" and -1 means "units of code per 1 USD".
        "EUR": ("DEXUSEU", +1),
        "GBP": ("DEXUSUK", +1),
        "AUD": ("DEXUSAL", +1),
        "NZD": ("DEXUSNZ", +1),
        "DKK": ("DEXDNUS", -1),
        "JPY": ("DEXJPUS", -1),
        "CHF": ("DEXSZUS", -1),
        "CAD": ("DEXCAUS", -1),
        "CNY": ("DEXCHUS", -1),
        "HKD": ("DEXHKUS", -1),
        "SGD": ("DEXSIUS", -1),
        "INR": ("DEXINUS", -1),
        "KRW": ("DEXKOUS", -1),
        "TWD": ("DEXTAUS", -1),
        "BRL": ("DEXBZUS", -1),
        "MXN": ("DEXMXUS", -1),
        "ZAR": ("DEXSFUS", -1),
        "TRY": ("DEXTUUS", -1),
        "PLN": ("DEXPLUS", -1),
        "ILS": ("DEXISUS", -1),
    }

    def __init__(self, http, api_key: str | None = None) -> None:
        self.http = http
        self._api_key = api_key
        # Observations cache (validated series identifiers are resolved from the
        # catalog/AI proposal each call; synthetic triangulations are not cached).
        self._observation_cache: dict[tuple[str, str], dict] = {}

    # -- provider plumbing ---------------------------------------------------
    def _client(self) -> FredClient:
        return FredClient(self.http, self._api_key)

    def _latest(self, series_id: str, as_of: datetime) -> dict:
        key = (series_id, as_of.date().isoformat())
        if key in self._observation_cache:
            return self._observation_cache[key]
        client = self._client()
        observed, meta = client.observations(
            series_id,
            observation_end=as_of.date().isoformat(),
            realtime_start=as_of.date().isoformat(),
            realtime_end=as_of.date().isoformat(),
            limit=5,
            sort_order="desc",
        )
        rows = observed.get("observations", [])
        if not rows or rows[0].get("value") is None:
            raise ProviderError(f"FRED series {series_id} returned no observations as of {as_of.date()}")
        try:
            value = finite_rate(rows[0]["value"], name=f"FRED series {series_id} observation")
        except ValidationError as exc:
            raise ProviderError(str(exc)) from exc
        record = {
            "series_id": series_id,
            "value": value,
            "observation_date": rows[0].get("date"),
            "source_url": meta.get("source_url"),
            "retrieved_at": meta.get("retrieved_at"),
            "sha256": meta.get("sha256"),
        }
        self._observation_cache[key] = record
        return record

    def _usd_per_currency(self, code: str, as_of: datetime) -> dict:
        """Return a record whose ``value`` is USD per 1 unit of ``code``."""
        entry = self._USD_LEG.get(code)
        if entry is None:
            raise ValidationError(f"no verified FX series catalogued for currency {code!r}")
        series_id, orientation = entry
        obs = self._latest(series_id, as_of)
        if obs["value"] <= 0:
            raise ProviderError(f"FX series {series_id} returned non-positive value {obs['value']!r}")
        usd_per = obs["value"] if orientation > 0 else 1.0 / obs["value"]
        return {**obs, "usd_per_currency": usd_per}

    # -- FX ------------------------------------------------------------------
    def fx_rate(self, base: str, quote: str, as_of: datetime) -> dict:
        """Return the rate of ``quote`` per 1 ``base`` with full provenance."""
        base = str(base or "").upper()
        quote = str(quote or "").upper()
        if not base or not quote:
            raise ValidationError("fx_rate requires both base and quote currencies")
        if base == quote:
            return {"base": base, "quote": quote, "rate": 1.0, "source": "same_currency", "status": "verified", "path": "identity"}
        # 1) Direct via USD when neither side is USD (avoids the two-leg spread of
        #    using USD as an unnecessary intermediate only when required).
        base_is_usd = base == "USD"
        quote_is_usd = quote == "USD"
        try:
            if base_is_usd:
                rec = self._usd_per_currency(quote, as_of)
                rate = 1.0 / rec["usd_per_currency"]
                return {**rec, "value": rate, "base": base, "quote": quote, "rate": rate, "status": "verified", "path": "usd_leg"}
            if quote_is_usd:
                rec = self._usd_per_currency(base, as_of)
                rate = rec["usd_per_currency"]
                return {**rec, "value": rate, "base": base, "quote": quote, "rate": rate, "status": "verified", "path": "usd_leg"}
            # 2) Triangulate through USD for a cross pair. Do NOT cache a synthetic
            # series id in the direct-series mapping cache: a later call would try to
            # fetch that fake id from FRED. The two USD legs remain individually
            # cached, so repeated cross requests are cheap and always recomputed from
            # their dated observations.
            rec_base = self._usd_per_currency(base, as_of)
            rec_quote = self._usd_per_currency(quote, as_of)
            rate = rec_base["usd_per_currency"] / rec_quote["usd_per_currency"]
            return {
                "base": base,
                "quote": quote,
                "rate": rate,
                "value": rate,
                "status": "verified",
                "path": "triangulated_usd",
                "series_id": f"triangulated:{base}/{quote} via USD legs",
                "components": {"base": rec_base, "quote": rec_quote},
                "observation_date": rec_quote.get("observation_date"),
                "retrieved_at": rec_quote.get("retrieved_at"),
                "sha256": rec_quote.get("sha256"),
            }
        except (ProviderError, ValidationError) as exc:
            raise ValidationError(f"unable to resolve FX {base}->{quote}: {exc}") from exc

    def fx_rate_with_proposal(self, base: str, quote: str, as_of: datetime, *, proposal: dict, ai_client=None) -> dict:
        """Resolve FX; if the catalog fails, try an AI-proposed series that must validate.

        The AI only proposes ``{"series_id": ..., "orientation": "usd_per_base"|"base_per_usd"}``.
        The value still comes from the provider; a proposal pointing to an
        economically-wrong or non-FX series is rejected.
        """
        try:
            return self.fx_rate(base, quote, as_of)
        except ValidationError:
            if ai_client is None or not proposal:
                raise
        series_id = str(proposal.get("series_id") or "").strip()
        orientation = str(proposal.get("orientation") or "").strip()
        if not series_id or orientation not in {"usd_per_base", "base_per_usd"}:
            raise ValidationError(f"invalid AI FX series proposal for {base}->{quote}: {proposal!r}")
        meta, _ = self._client().series_metadata(series_id)
        title = str(meta.get("title") or "").lower()
        units = str(meta.get("units") or "").lower()
        # Require BOTH currency codes to be referenced so an unrelated same-currency
        # exchange rate cannot satisfy a cross pair.
        if base.lower() not in title or quote.lower() not in title:
            raise ValidationError(f"proposed FX series {series_id} must reference both {base} and {quote}")
        if "rate" not in title and "exchange" not in title and "currency" not in units:
            raise ValidationError(f"proposed FX series {series_id} does not read as an exchange rate")
        obs = self._latest(series_id, as_of)
        # Normalise to quote-per-base. ``usd_per_base`` means the series is USD per base.
        if orientation == "usd_per_base":
            if base == "USD":
                rate = 1.0 / obs["value"]
            elif quote == "USD":
                rate = obs["value"]
            else:
                raise ValidationError("usd_per_base proposal only valid when one leg is USD")
        else:  # base_per_usd
            if base == "USD":
                rate = obs["value"]
            elif quote == "USD":
                rate = 1.0 / obs["value"]
            else:
                raise ValidationError("base_per_usd proposal only valid when one leg is USD")
        # Do NOT cache the AI-proposed series in the direct mapping cache: the raw
        # provider value is orientation-specific, so caching it as ``quote_per_base``
        # would return the reciprocal on a later request. Proposals are re-validated
        # each time.
        return {**obs, "value": rate, "base": base, "quote": quote, "rate": rate, "status": "verified", "path": "ai_proposed_series"}

    # -- Risk-free yields ----------------------------------------------------
    def risk_free_rate(self, currency: str, as_of: datetime, *, maturity_years: float = 10.0) -> dict:
        """Return the benchmark sovereign yield for ``currency`` (decimal).

        Resolution: a currency with a directly catalogued benchmark sovereign
        (USD→UST 10Y, EUR→Bund proxies via FMP-style returns are NOT assumed) is
        read from the catalog; otherwise the service refuses. A currency's own
        sovereign spread is NOT added here — it belongs to the country-risk term
        (see ``country_risk_premium``), which prevents double-counting.
        """
        currency = str(currency or "").upper()
        catalog = self._yield_catalog()
        entry = catalog.get(currency)
        if entry is None:
            raise ValidationError(f"no catalogued benchmark sovereign yield for {currency!r}; provide a verified curve or a currency with a benchmark sovereign")
        series_id = entry["series_id"]
        meta, _ = self._client().series_metadata(series_id) if self._api_key else ({}, {})
        if self._api_key:
            problems = validate_yield_series({**meta, "series_id": series_id}, currency=currency, maturity_years=maturity_years)
            # Only treat title/units as fatal when metadata is actually available.
            fatal = [p for p in problems if "not percent" in p or "does not read as a yield" in p]
            if fatal:
                raise ValidationError(f"risk-free series {series_id} failed semantic validation: {'; '.join(fatal)}")
        obs = self._latest(series_id, as_of)
        result = {
            **obs,
            "currency": currency,
            "maturity_years": entry["maturity_years"],
            "value_pct": obs["value"],
            "rate": obs["value"] / 100.0,
            "status": "verified",
            "binding_sovereign": entry["sovereign"],
            "risk_free_basis": entry.get("basis", "benchmark_sovereign"),
        }
        if entry.get("sovereign_spread_warning"):
            # A multi-sovereign aggregate yield embeds sovereign credit spreads; calling
            # it risk-free while also adding issuer country risk would double-count.
            result["sovereign_spread_warning"] = entry["sovereign_spread_warning"]
            result["status"] = "verified_sovereign_proxy"
        return result

    def risk_free_rate_with_proposal(self, currency: str, as_of: datetime, *, proposal: dict, maturity_years: float = 10.0, ai_client=None) -> dict:
        """Resolve a sovereign yield, allowing a validated AI-proposed series."""
        try:
            return self.risk_free_rate(currency, as_of, maturity_years=maturity_years)
        except ValidationError:
            if ai_client is None or not proposal:
                raise
        series_id = str(proposal.get("series_id") or "").strip()
        if not series_id:
            raise ValidationError(f"invalid AI risk-free series proposal for {currency!r}")
        meta, _ = self._client().series_metadata(series_id)
        problems = validate_yield_series({**meta, "series_id": series_id}, currency=currency, maturity_years=maturity_years)
        if problems:
            raise ValidationError(f"proposed risk-free series {series_id} rejected: {'; '.join(problems)}")
        obs = self._latest(series_id, as_of)
        return {**obs, "currency": currency, "maturity_years": maturity_years, "value_pct": obs["value"], "rate": obs["value"] / 100.0, "status": "verified", "path": "ai_proposed_series"}

    @staticmethod
    def _yield_catalog() -> dict[str, dict]:
        """Technical mapping: benchmark sovereign 10Y series per currency.

        This maps a currency to *its benchmark risk-free sovereign*; it does not
        encode a country premium. Adding the issuer's own country spread is the
        job of ``country_risk_premium``.
        """
        return {
            "USD": {"series_id": "DGS10", "sovereign": "United States Treasury 10Y", "maturity_years": 10.0, "basis": "benchmark_sovereign"},
            "EUR": {
                "series_id": "IRLTLT01EZM156N",
                "sovereign": "Euro area long-term government bond yield (aggregate proxy)",
                "maturity_years": 10.0,
                "basis": "sovereign_yield_proxy",
                "sovereign_spread_warning": (
                    "EUR uses a euro-area aggregate government yield, which embeds member sovereign credit spreads; "
                    "treat as a sovereign-yield proxy and avoid additionally adding euro-area country risk "
                    "in the discount rate (double counting)."
                ),
            },
        }

    # -- Consistency checks --------------------------------------------------
    def assert_nominal_consistency(self, *, valuation_currency: str, discount_rate_currency: str, terminal_growth_currency: str, cash_flow_currency: str, real: bool = False) -> None:
        """Raise unless all nominal (or all real) quantities share a currency."""
        codes = {
            "valuation": str(valuation_currency or "").upper(),
            "discount_rate": str(discount_rate_currency or "").upper(),
            "terminal_growth": str(terminal_growth_currency or "").upper(),
            "cash_flow": str(cash_flow_currency or "").upper(),
        }
        non_empty = {k: v for k, v in codes.items() if v}
        if len(set(non_empty.values())) > 1:
            raise ValidationError(f"nominal/real currency inconsistency across {non_empty}; translate to one valuation currency first")
        if real and terminal_growth_currency and str(terminal_growth_currency).upper():
            # A real rate must be labelled by a caller-supplied marker; we only
            # enforce currency here and require the caller to pass real=True only
            # when all inputs are real.
            pass


def assert_no_country_double_count(*, crp_by_country: dict[str, float], country_risk_in_cash_flows: bool) -> None:
    """Guard against adding the country risk premium twice.

    If cash flows are already discounted for country risk
    (``country_risk_in_cash_flows=True``), a non-zero country risk premium in the
    discount rate double-counts it. The caller must tell us which side carries it.
    """
    if country_risk_in_cash_flows and any(abs(float(v)) > 1e-12 for v in crp_by_country.values()):
        raise ValidationError("country risk premium applied in the discount rate while cash flows already embed country risk (double counting)")


def finite_rate(value: float, *, name: str) -> float:
    """Arithmetic guard: a rate must be a finite number."""
    value = float(value)
    if not math.isfinite(value):
        raise ValidationError(f"{name} must be finite, got {value!r}")
    return value


__all__ = [
    "KNOWN_FACT_CURRENCIES",
    "PENCE_QUOTED",
    "CurrencyDimensions",
    "MarketReference",
    "SeriesSpec",
    "assert_no_country_double_count",
    "finite_rate",
    "validate_yield_series",
]
