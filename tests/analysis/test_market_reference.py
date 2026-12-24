"""Tests for the centralized market-reference service (§2 dynamic reference data)."""

from __future__ import annotations

import json
import unittest
from datetime import UTC, datetime

from invest.data.market_reference import (
    CurrencyDimensions,
    MarketReference,
    assert_no_country_double_count,
    validate_yield_series,
)
from invest.errors import ValidationError

AS_OF = datetime(2026, 12, 22, tzinfo=UTC)


class _Resp:
    def __init__(self, url: str, payload: dict) -> None:
        self.url = url
        self.status = 200
        self.retrieved_at = AS_OF
        self.sha256 = "deadbeef"
        self._text = json.dumps(payload)

    def json(self) -> dict:
        return json.loads(self._text)

    def text(self) -> str:
        return self._text


class FakeFred:
    """Serves canned FRED series/observations keyed by series id in the URL."""

    def __init__(self, observations: dict[str, float], meta: dict[str, dict] | None = None) -> None:
        self.observations = observations
        self.meta = meta or {}
        self.calls: list[str] = []

    def get(self, url: str, **kwargs) -> _Resp:
        # url contains series_id=... and either /series or /series/observations
        series_id = _extract(url, "series_id")
        self.calls.append(f"{'obs' if 'observations' in url else 'meta'}:{series_id}")
        if "/observations" in url:
            if series_id not in self.observations:
                return _Resp(url, {"observations": []})
            return _Resp(url, {"series_id": series_id, "observations": [{"date": "2026-12-20", "value": str(self.observations[series_id])}]})
        base = {"series_id": series_id, "title": f"Series {series_id}", "units": "U.S. Dollars"}
        base.update(self.meta.get(series_id, {}))
        return _Resp(url, {"seriess": [base]})

    def raise_for_status(self, response) -> None:  # pragma: no cover - not triggered
        raise AssertionError(response)


def _extract(url: str, key: str) -> str:
    from urllib.parse import parse_qs, urlsplit

    return parse_qs(urlsplit(url).query).get(key, [""])[0]


def _reference(observations, meta=None) -> MarketReference:
    ref = MarketReference(FakeFred(observations, meta), api_key="test")
    return ref


class MarketReferenceTests(unittest.TestCase):
    def test_identity_rate(self):
        ref = _reference({})
        result = ref.fx_rate("USD", "USD", AS_OF)
        self.assertEqual(result["rate"], 1.0)
        self.assertEqual(result["path"], "identity")
        self.assertEqual(ref.http.calls, [])

    def test_usd_leg_with_inverse_orientation(self):
        # JPY: orientation -1 -> series is JPY per USD. 150 -> USD per JPY = 1/150.
        ref = _reference({"DEXJPUS": 150.0})
        result = ref.fx_rate("JPY", "USD", AS_OF)
        self.assertAlmostEqual(result["rate"], 1.0 / 150.0, places=12)
        self.assertEqual(result["path"], "usd_leg")

    def test_cross_currency_triangulation_via_usd(self):
        # EURUSD=1.10, JPY per USD=150 => EUR->JPY = (USD per EUR)/(USD per JPY) = 1.10*150 = 165
        ref = _reference({"DEXUSEU": 1.10, "DEXJPUS": 150.0})
        result = ref.fx_rate("EUR", "JPY", AS_OF)
        self.assertAlmostEqual(result["rate"], 165.0, places=9)
        self.assertEqual(result["path"], "triangulated_usd")

    def test_unknown_currency_refuses(self):
        ref = _reference({})
        with self.assertRaises(ValidationError):
            ref.fx_rate("XYZ", "USD", AS_OF)

    def test_ai_proposal_rejects_non_fx_series(self):
        # Proposal points at a series whose title does not read as an FX rate.
        meta = {"BADFX": {"title": "Industrial production index", "units": "Index 2017=100"}}
        ref = _reference({"BADFX": 101.0}, meta)
        with self.assertRaises(ValidationError):
            ref.fx_rate_with_proposal("EUR", "USD", AS_OF, proposal={"series_id": "BADFX", "orientation": "usd_per_base"}, ai_client=object())

    def test_risk_free_usd_resolves(self):
        ref = _reference({"DGS10": 4.25}, {"DGS10": {"title": "10-Year Treasury Constant Maturity Rate", "units": "Percent"}})
        result = ref.risk_free_rate("USD", AS_OF)
        self.assertAlmostEqual(result["rate"], 0.0425, places=9)
        self.assertEqual(result["currency"], "USD")

    def test_risk_free_unsupported_currency_refuses(self):
        ref = _reference({})
        with self.assertRaises(ValidationError):
            ref.risk_free_rate("XYZ", AS_OF)

    def test_bill_rejected_as_10y_yield(self):
        meta = {"DGS10": {"title": "3-Month Treasury Bill Secondary Market Rate", "units": "Percent"}}
        problems = validate_yield_series({"series_id": "DGS10", **meta["DGS10"]}, currency="USD", maturity_years=10.0)
        self.assertTrue(any("maturity" in p for p in problems))

    def test_nominal_currency_inconsistency_rejected(self):
        ref = _reference({})
        with self.assertRaises(ValidationError):
            ref.assert_nominal_consistency(valuation_currency="EUR", discount_rate_currency="USD", terminal_growth_currency="EUR", cash_flow_currency="EUR")

    def test_country_double_count_guard(self):
        with self.assertRaises(ValidationError):
            assert_no_country_double_count(crp_by_country={"Brazil": 0.03}, country_risk_in_cash_flows=True)
        # Fine when cash flows are country-risk free.
        assert_no_country_double_count(crp_by_country={"Brazil": 0.03}, country_risk_in_cash_flows=False)

    def test_currency_dimensions_normalise_case(self):
        dims = CurrencyDimensions(reporting_currency="dkk", valuation_currency="eur", country_of_incorporation="Denmark")
        self.assertEqual(dims.reporting_currency, "DKK")
        self.assertEqual(dims.valuation_currency, "EUR")

    def test_mapping_and_observation_caches_are_separate(self):
        ref = _reference({"DEXJPUS": 150.0})
        ref.fx_rate("JPY", "USD", AS_OF)
        obs_calls_before = len(ref.http.calls)
        ref.fx_rate("JPY", "USD", AS_OF)  # served from observation cache
        self.assertEqual(len(ref.http.calls), obs_calls_before)


if __name__ == "__main__":
    unittest.main()


class CostOfCapitalReferenceIntegrationTests(unittest.TestCase):
    """build_cost_of_capital must resolve an uncached currency via the service, not refuse."""

    def _profile(self, currency: str) -> dict:
        return {
            "company_id": "test",
            "valuation_currency": currency,
            "actuals": {"cash_tax_rate": 0.22},
            "market_cap": 1000.0,
            "claims": {"total_debt": 100.0, "leases": 0.0},
            "archetype": "operating company",
        }

    def _cap_data(self) -> dict:
        return {
            "damodaran": {
                "ctryprem": {
                    "source": "test",
                    "mature_market_erp": 0.045,
                    "country_table": {"Denmark": {"country_risk_premium": 0.0}},
                }
            },
            "risk_free_rates": {"USD": {"value_pct": 4.0}, "EUR": {"value_pct": 2.5}},
        }

    def test_cached_currency_uses_snapshot(self):
        from invest.valuation.inputs import build_cost_of_capital

        result = build_cost_of_capital(self._profile("USD"), self._cap_data(), exposures={"Denmark": 1.0}, beta_data={"company_beta": {"beta": 1.0}, "peers": []})
        self.assertAlmostEqual(result["risk_free_rate"], 0.04, places=6)

    def test_uncached_currency_resolves_via_reference(self):
        from invest.valuation.inputs import build_cost_of_capital

        ref = _reference({"IRLTLT01DKM156N": 2.65}, {"IRLTLT01DKM156N": {"title": "Long-Term Government Bond Yields: 10-year: Denmark", "units": "Percent"}})
        # Extend the yield catalog for the test currency.
        ref._yield_catalog = lambda: {"DKK": {"series_id": "IRLTLT01DKM156N", "sovereign": "Denmark 10Y", "maturity_years": 10.0}}
        result = build_cost_of_capital(self._profile("DKK"), self._cap_data(), exposures={"Denmark": 1.0}, beta_data={"company_beta": {"beta": 1.0}, "peers": []}, reference=ref, as_of=AS_OF)
        self.assertIsNotNone(result)

    def test_uncached_currency_without_reference_refuses(self):
        from invest.errors import ValidationError as _VE
        from invest.valuation.inputs import build_cost_of_capital

        with self.assertRaises(_VE):
            build_cost_of_capital(self._profile("SEK"), self._cap_data(), exposures={"Sweden": 1.0}, beta_data={"company_beta": {"beta": 1.0}, "peers": []})


class ReviewRegressionTests(unittest.TestCase):
    def test_reporting_per_valuation_is_inverse_of_service_rate(self):
        # Without an FX fixture/reference, we test the direction at the service level:
        # EUR->USD service rate is USD per EUR; reporting_per_valuation must be its reciprocal.
        from invest.analysis.financials import _resolve_fx

        ref = _reference({"DEXUSEU": 1.25})  # 1.25 USD per EUR
        out = _resolve_fx("EUR", "USD", FakeFred({"DEXUSEU": 1.25}), AS_OF, reference=ref)
        self.assertAlmostEqual(out["rate"], 1.25, places=9)  # USD per EUR
        self.assertAlmostEqual(out["reporting_per_valuation"], 1.0 / 1.25, places=9)  # EUR per USD

    def test_triangulation_is_stable_on_repeat(self):
        ref = _reference({"DEXUSEU": 1.10, "DEXJPUS": 150.0})
        first = ref.fx_rate("EUR", "JPY", AS_OF)
        second = ref.fx_rate("EUR", "JPY", AS_OF)
        self.assertAlmostEqual(first["rate"], second["rate"], places=12)
        self.assertAlmostEqual(second["rate"], 165.0, places=9)


class ReviewValidationTests(unittest.TestCase):
    def test_yield_series_rejects_wrong_currency(self):
        from invest.data.market_reference import validate_yield_series

        # A US Treasury series claimed as GBP must be rejected.
        problems = validate_yield_series({"series_id": "DGS10", "title": "10-Year United States Treasury", "units": "Percent"}, currency="GBP", maturity_years=10.0)
        self.assertTrue(any("different sovereign" in p for p in problems))

    def test_non_finite_fx_rejected(self):
        ref = _reference({"DEXJPUS": float("nan")})
        with self.assertRaises(ValidationError):
            ref.fx_rate("JPY", "USD", AS_OF)

    def test_eur_sovereign_proxy_zeroes_country_risk(self):
        from invest.valuation.inputs import build_cost_of_capital

        profile = {
            "company_id": "E",
            "valuation_currency": "EUR",
            "actuals": {"cash_tax_rate": 0.25},
            "market_cap": 1000.0,
            "claims": {"total_debt": 100.0, "leases": 0.0},
            "archetype": "operating company",
        }
        ref = _reference({"IRLTLT01EZM156N": 2.6}, {"IRLTLT01EZM156N": {"title": "Long-Term Government Bond Yields: Euro area", "units": "Percent"}})
        cap = {"damodaran": {"ctryprem": {"source": "t", "mature_market_erp": 0.05, "country_table": {"Italy": {"country_risk_premium": 0.03}}}}}
        result = build_cost_of_capital(profile, cap, exposures={"Italy": 1.0}, beta_data={"company_beta": {"beta": 1.0}, "peers": []}, reference=ref, as_of=AS_OF)
        self.assertTrue(any("country_risk_zeroed" in w for w in result["warnings"]))
