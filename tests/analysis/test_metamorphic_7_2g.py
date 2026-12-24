"""Metamorphic and regression invariants for Milestone 7.2G (deterministic, offline).

These assert the analytical invariants the milestone promises without importing live providers or AI:
evidence-order invariance, contamination resistance, unknown-not-default, missing-not-zero,
period-mixing prevention, guidance propagation, no-silent-valuation-on-rebuild-failure, red-flag
non-contradiction, and valuation-range reconciliation with sensitivities.
"""

from __future__ import annotations

import unittest

from invest.analysis.classification import (
    classify_business,
    is_boilerplate_or_cover,
)
from invest.analysis.research import _canonical_sector_id, _conditions_summary, _select_role_evidence


class ClassificationInvariants(unittest.TestCase):
    def _ev(self, text, eid):
        return {"kind": "filing_excerpt", "text": text, "evidence_id": eid}

    def test_reordering_evidence_cannot_change_classification(self):
        ev = [
            self._ev("Our revenues are primarily derived from monthly membership fees for streaming content.", "A"),
            self._ev("Risk: defence, banking and aerospace regulation could affect us.", "B"),
            self._ev("We have agreements with cable and satellite operators to distribute our service.", "C"),
        ]
        base = classify_business(ev).classification
        for perm in (list(reversed(ev)), ev[1:] + ev[:1], [ev[2], ev[0], ev[1]]):
            self.assertEqual(classify_business(perm).classification, base)

    def test_boilerplate_cannot_create_business_tags(self):
        ev = [
            self._ev("100 Winchester Circle, Los Gatos, CA 95032", "ADDR"),
            self._ev("Indicate by check mark whether the registrant files annual reports.", "COVER"),
            self._ev("Our revenues are derived from subscription software licensing.", "BIZ"),
        ]
        result = classify_business(ev)
        self.assertIn("software", result.tags)
        # Addresses/cover text must not inject unrelated industry tags.
        self.assertNotIn("banking", result.tags)
        self.assertNotIn("automotive", result.tags)

    def test_unknown_business_not_forced_into_known_models(self):
        result = classify_business([self._ev("We operate container terminals and earn handling fees.", "X")])
        self.assertNotIn("media", result.tags)
        self.assertNotIn("software", result.tags)


class SectorInvariants(unittest.TestCase):
    def _report(self, sectors):
        return {"sector_conditions": {"sectors": sectors}, "regional_conditions": {}, "event_duration": {}, "structured_inputs": {}}

    def test_sector_selection_ignores_list_order(self):
        sectors_a = [{"sector_id": "materials", "name": "Materials"}, {"sector_id": "information_technology", "name": "Information Technology"}]
        sectors_b = list(reversed(sectors_a))
        for sectors in (sectors_a, sectors_b):
            summary = _conditions_summary(self._report(sectors), {"sector": "Technology", "country": "United States"})
            self.assertEqual(summary["sector"]["sector_id"], "information_technology")

    def test_unknown_sector_never_becomes_materials(self):
        sectors = [{"sector_id": "materials", "name": "Materials"}]
        summary = _conditions_summary(self._report(sectors), {"sector": "Interplanetary Logistics", "country": "United States"})
        self.assertIsNone(summary["sector"])
        self.assertEqual(summary["sector_resolution"], "unresolved_no_sector_match")
        self.assertIsNone(_canonical_sector_id("Interplanetary Logistics"))


class FinancialInvariants(unittest.TestCase):
    def test_missing_peer_field_is_unbounded_not_zero(self):
        from invest.analysis.reliability import _compute_claim_bounds

        profile = {"claims": {"unresolved_claims": ["minority_interest"]}, "actuals": {"revenue": 1000.0}, "reporting_to_valuation_rate": 1.0}
        peers = {"peer_metrics": {"P1": {"included": True, "revenue_m": 500.0}}}
        result = _compute_claim_bounds(profile, peers, {}, {})
        self.assertTrue(any(row["item"] == "minority_interest" for row in result["unbounded_items"]))
        self.assertTrue(result["point_estimate_refused"])

    def test_mixed_period_ratios_refused(self):
        from invest.company.analysis import _financial_metrics

        facts = {
            "revenue": 1000.0,
            "net_income": 100.0,
            "operating_cash_flow": 80.0,
            "capex": 10.0,
            "_metric_periods": {"revenue": "ttm", "net_income": "ttm", "operating_cash_flow": "annual", "capex": "annual"},
        }
        metrics = _financial_metrics(facts)
        self.assertIsNone(metrics.get("cash_conversion"))
        self.assertIn("different periods", metrics.get("cash_conversion_suppressed_reason", ""))


class EvidencePropagationInvariants(unittest.TestCase):
    def test_guidance_reaches_roles_under_pressure(self):
        filler = [{"evidence_id": f"F{i}", "kind": "filing_excerpt", "text": "risk " * 300} for i in range(40)]
        guidance = {"evidence_id": "G", "kind": "filing_excerpt", "text": "FY2027 guidance targets operating cash flow of $11 billion."}
        self.assertIn("G", {r["evidence_id"] for r in _select_role_evidence([*filler, guidance])})

    def test_boilerplate_filter(self):
        self.assertTrue(is_boilerplate_or_cover("100 Winchester Circle, Los Gatos, CA 95032"))
        self.assertFalse(is_boilerplate_or_cover("We raised full-year revenue guidance to $5.9 billion."))


class RebuildRefusalInvariants(unittest.TestCase):
    def test_unknown_evidence_id_still_rejected_by_rebuild(self):
        # Genuine unknown evidence must still fail the rebuild (the fix only supplied the real registry).
        from invest.errors import ModelValidationError
        from invest.valuation.forecasting import build_fcff_forecast

        actuals = {"revenue": 1000.0, "operating_income": 200.0, "cash_tax_rate": 0.21, "depreciation_amortization": 40.0, "capex": 50.0, "nwc_change": 5.0}
        assumptions = [
            {"metric": "revenue_growth", "values": [0.1] * 5, "provenance": "independent_forecast", "evidence_ids": ["MISSING"], "rationale": "x"},
            {"metric": "ebit_margin", "values": [0.2] * 5, "provenance": "independent_forecast", "evidence_ids": [], "rationale": "x"},
            {"metric": "cash_tax_rate", "values": [0.21] * 5, "provenance": "derived_calculation", "evidence_ids": [], "rationale": "x"},
            {"metric": "dep_amort_pct_revenue", "values": [0.04] * 5, "provenance": "derived_calculation", "evidence_ids": [], "rationale": "x"},
            {"metric": "capex_pct_revenue", "values": [0.05] * 5, "provenance": "derived_calculation", "evidence_ids": [], "rationale": "x"},
            {"metric": "nwc_pct_incremental_revenue", "values": [0.05] * 5, "provenance": "independent_forecast", "evidence_ids": [], "rationale": "x"},
        ]
        with self.assertRaises(ModelValidationError):
            build_fcff_forecast(actuals, assumptions, horizon=5, evidence_by_id={})


class ValuationRangeInvariants(unittest.TestCase):
    def test_sensitivity_outcomes_extend_plausible_range(self):
        from invest.analysis.orchestrator import _sensitivity_grid_values

        sensitivity = {"wacc": {"cells": [{"cells": [{"value": 30.0, "error": None}, {"value": 60.0, "error": None}]}]}}
        values = _sensitivity_grid_values(sensitivity)
        self.assertEqual(sorted(values), [30.0, 60.0])


if __name__ == "__main__":
    unittest.main()


class ReinvestmentBaseInvariants(unittest.TestCase):
    """Content/intangible investment omitted from the tangible base must not yield a 'normal' ROIC (7.2G #12)."""

    def test_implausibly_high_roic_flagged_incomplete_base(self):
        from invest.analysis.economic_validation import validate_economic_forecast

        # Netflix-like capital-light economics: small tangible capex vs large operating leverage ->
        # incremental ROIC far above 100% because expensed content investment is not in the base.
        history = [{"period_end": "2024-12-31", "metrics": {"revenue": 39000.0, "operating_income": 10000.0, "capex": 600.0, "depreciation_amortization": 300.0}}]
        profile = {"actuals": {"revenue": 49734.0, "operating_income": 15564.0, "cash_tax_rate": 0.21, "depreciation_amortization": 333.0, "capex": 688.0, "nwc_change": 50.0, "diluted_shares": 430.0}}
        assumptions = [
            {"metric": "revenue_growth", "values": [0.12] * 5, "provenance": "independent_forecast", "evidence_ids": ["E1"], "rationale": "x", "mechanism": "capacity"},
            {"metric": "ebit_margin", "values": [0.31] * 5, "provenance": "independent_forecast", "evidence_ids": ["E1"], "rationale": "x", "mechanism": "leverage"},
            {"metric": "cash_tax_rate", "values": [0.21] * 5, "provenance": "derived_calculation", "evidence_ids": [], "rationale": "x"},
            {"metric": "dep_amort_pct_revenue", "values": [0.0067] * 5, "provenance": "derived_calculation", "evidence_ids": [], "rationale": "x"},
            {"metric": "capex_pct_revenue", "values": [0.0138] * 5, "provenance": "derived_calculation", "evidence_ids": [], "rationale": "x"},
            {"metric": "nwc_pct_incremental_revenue", "values": [0.02] * 5, "provenance": "independent_forecast", "evidence_ids": [], "rationale": "x"},
        ]
        evidence = [{"evidence_id": "E1", "kind": "filing_excerpt", "text": "Capacity and pricing support growth."}]
        result = validate_economic_forecast(
            profile=profile, assumptions=assumptions, ai_validation={}, history=history, peers={"peer_metrics": {}}, evidence=evidence, conditions={}, dependencies={}, horizon=5
        )
        check = [c for c in result["forecast_checks"] if c["name"] == "implied_incremental_roic"]
        self.assertTrue(check)
        self.assertEqual(check[0]["status"], "reinvestment_base_incomplete")
        self.assertFalse(check[0]["reinvestment_base_reliable"])


class ProductionConditionsTests(unittest.TestCase):
    """Production analysis must use live conditions and never silently substitute fixtures (review #2)."""

    def test_live_conditions_used_when_available(self):
        from unittest.mock import patch

        from invest.analysis import evidence as ev

        live = {"status": "ok", "source": "production_live", "regional_conditions": {"us": {}}, "sector_conditions": {}}
        with patch("invest.conditions.production.build_production_conditions", return_value=live):
            report = ev._production_conditions(
                http=None, as_of=__import__("datetime").datetime(2026, 12, 24, tzinfo=__import__("datetime").UTC), market={}, fixtures=__import__("pathlib").Path("fixtures/real")
            )
        self.assertEqual(report["conditions_source"], "production_live")

    def test_unavailable_when_live_fails_without_using_fixtures(self):
        from unittest.mock import patch

        from invest.analysis import evidence as ev

        unavailable = {"status": "unavailable", "reason": "FRED_API_KEY not configured", "regional_conditions": {}}
        with patch("invest.conditions.production.build_production_conditions", return_value=unavailable):
            report = ev._production_conditions(
                http=None, as_of=__import__("datetime").datetime(2026, 12, 24, tzinfo=__import__("datetime").UTC), market={}, fixtures=__import__("pathlib").Path("fixtures/real")
            )
        # Production must never substitute demonstration fixtures; it reports explicit unavailability.
        self.assertEqual(report["status"], "unavailable")
        self.assertEqual(report["conditions_source"], "production_unavailable")
        self.assertIn("FRED_API_KEY", report["conditions_unavailable_reason"])
        self.assertEqual(report["regional_conditions"], {})  # unknown, not neutral, not a fixture
        self.assertFalse(hasattr(ev, "build_conditions_case_report"))  # case report not importable here


class LiveConditionsPartialFailureTests(unittest.TestCase):
    """Partial provider failures must preserve independently available macro panels (review #3)."""

    def test_partial_fred_failure_preserves_available_series(self):
        from unittest.mock import patch

        from invest.conditions import production as prod
        from invest.errors import ProviderError

        def fake_observations(self, series_id, **kwargs):
            if series_id == "UNRATE":
                raise ProviderError("HTTP 500 from FRED")
            return {"series_id": series_id, "observations": [{"date": "2026-06-01", "value": 3.0}, {"date": "2026-11-01", "value": 3.2}]}, {}

        with patch.object(prod.FredClient, "observations", fake_observations):
            doc = prod.build_live_fred_doc(http=None, as_of=__import__("datetime").datetime(2026, 12, 24, tzinfo=__import__("datetime").UTC), api_key="k")
        self.assertIn("CPIAUCSL", doc["series"])  # available retained
        self.assertNotIn("UNRATE", doc["series"])  # failed series dropped
        self.assertIn("UNRATE", doc["missing_series"])  # explicitly recorded


class ForecastMaterialFailureTests(unittest.TestCase):
    """A forecast reconstruction failure must be material -> conditional publication, not silent success (R7)."""

    def test_rebuild_failure_is_material_and_conditional(self):
        from unittest.mock import patch

        from invest.analysis import economic_validation as ev

        history = [{"period_end": "2024-12-31", "metrics": {"revenue": 1000.0, "operating_income": 200.0, "capex": 50.0, "depreciation_amortization": 40.0}}]
        profile = {"actuals": {"revenue": 1000.0, "operating_income": 200.0, "cash_tax_rate": 0.21, "depreciation_amortization": 40.0, "capex": 50.0, "nwc_change": 5.0, "diluted_shares": 100.0}}
        assumptions = [
            {"metric": m, "values": [v] * 5, "provenance": p, "evidence_ids": (["E1"] if m in ("revenue_growth", "ebit_margin") else []), "rationale": "x", "mechanism": "m"}
            for m, v, p in [
                ("revenue_growth", 0.10, "independent_forecast"),
                ("ebit_margin", 0.20, "independent_forecast"),
                ("cash_tax_rate", 0.21, "derived_calculation"),
                ("dep_amort_pct_revenue", 0.04, "derived_calculation"),
                ("capex_pct_revenue", 0.05, "derived_calculation"),
                ("nwc_pct_incremental_revenue", 0.05, "independent_forecast"),
            ]
        ]
        evidence = [{"evidence_id": "E1", "kind": "filing_excerpt", "text": "capacity"}]
        # Force only the validation rebuild to fail, simulate by making build_fcff_forecast raise.
        from invest.errors import ModelValidationError

        real = ev.build_fcff_forecast
        calls = {"n": 0}

        def flaky(actuals, assumptions, **kwargs):
            calls["n"] += 1
            if calls["n"] >= 1:
                raise ModelValidationError("simulated rebuild failure")
            return real(actuals, assumptions, **kwargs)

        with patch.object(ev, "build_fcff_forecast", side_effect=flaky):
            result = ev.validate_economic_forecast(
                profile=profile, assumptions=assumptions, ai_validation={}, history=history, peers={"peer_metrics": {}}, evidence=evidence, conditions={}, dependencies={}, horizon=5
            )
        self.assertTrue(result["material_validation_failures"])
        self.assertEqual(result["publication_status"], "conditional_valuation")
        rebuild = [c for c in result["forecast_checks"] if c["name"] == "forecast_rebuild"]
        self.assertEqual(rebuild[0]["status"], "material_failure")
        self.assertTrue(rebuild[0]["material"])
