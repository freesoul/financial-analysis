"""Milestone 7.3.6.1 regression tests for financial correctness repairs.

These tests are deterministic and offline. They encode the generic behaviours repaired after the
7.3.6 independent review: named-input REIT refusals, primary-activity classification, segment
identity reconciliation, guidance semantics, forecast baseline/horizon alignment, geography/domicile
handling, stale-claim direction evidence, financial release annual bridging, inline-XBRR debt
composition, and separated publication/eligibility states.
"""

from __future__ import annotations

import unittest
from datetime import date

from invest.analysis.classification import classify_company
from invest.analysis.eligibility import assess_eligibility
from invest.analysis.financials import _apply_inline_xbrl_summary, _extract_6k_row
from invest.analysis.geopolitical import _canonical_geography_loose
from invest.analysis.guidance import _fiscal_year_end_month_from_analysis
from invest.analysis.operating_drivers import propose_driver_forecast
from invest.analysis.orchestrator import _issuer_domicile_from_evidence
from invest.analysis.reliability import _compute_claim_bounds
from invest.cases.stock_valuation import _country_exposure
from invest.errors import ValidationError
from invest.redflags.promise_ledger import extract_commitments
from invest.valuation.engine import _methodology_audit, run_reit_valuation
from invest.valuation.segments import normalize_segment_identity, reconcile_segment_identities


def _ev(text: str, *, kind: str = "filing_excerpt", eid: str = "EV1") -> dict:
    return {"kind": kind, "text": text, "evidence_id": eid, "metadata": {"form": "10-K"}, "available_at": "2026-02-01"}


class ClassificationCorrectnessTests(unittest.TestCase):
    """Primary economic activity classification repairs."""

    def _classify(self, text: str, *, industry: str = "", description: str = "", sic: str = ""):
        market = {"name": "Test Co", "industry": industry, "provider_description": description, "sic_description": sic, "sector": "Test"}
        return classify_company(None, [_ev(text)], market)

    def test_health_insurer_not_bank_from_risk_boilerplate(self):
        text = (
            "Fluctuations in interest rates could impair the value of our investment and loan portfolio. "
            "Revenue growth was driven by an increase in people served through Medicare Advantage and Medicaid health plans. "
            "Medical loss ratio was 84%."
        )
        result = self._classify(text, industry="Healthcare Plans")
        self.assertEqual(result.archetype, "managed care")
        self.assertEqual(result.canonical_archetype, "managed_care")

    def test_airline_primary_activity_beats_secondary_refinery_mention(self):
        text = (
            "Our Airline segment provides scheduled air transportation for passengers across a global network. "
            "We operate an aircraft fleet and report available seat miles. "
            "Our refinery produces jet fuel and refined products."
        )
        result = self._classify(text, industry="Airlines")
        self.assertEqual(result.archetype, "airline")
        self.assertEqual(result.canonical_archetype, "airline")

    def test_integrated_energy_producer_is_commodity_producer(self):
        text = "We explore for and produce crude oil and natural gas and operate integrated upstream and downstream facilities."
        result = self._classify(text, industry="Oil & Gas Integrated", sic="1311")
        self.assertEqual(result.archetype, "commodity producer")
        self.assertEqual(result.canonical_archetype, "commodity_producer")

    def test_semiconductor_foundry_vs_equipment_supplier(self):
        foundry = self._classify(
            "The company operates semiconductor wafer fabrication and process technologies for customers worldwide.",
            industry="Semiconductors & Related Devices",
        )
        self.assertEqual(foundry.archetype, "semiconductor foundry")
        self.assertEqual(foundry.canonical_archetype, "semiconductor_foundry")

        equipment = self._classify(
            "We design and manufacture semiconductor manufacturing equipment and lithography systems for chipmakers.",
            industry="Semiconductor Equipment & Materials",
        )
        self.assertNotEqual(equipment.archetype, "semiconductor foundry")
        self.assertNotEqual(equipment.canonical_archetype, "semiconductor_foundry")

    def test_bank_holding_company_phrase_is_bank(self):
        result = self._classify("The company operates as a bank and financial holding company with lending and deposit-taking activities.", industry="Banks - Diversified")
        self.assertEqual(result.archetype, "bank")
        self.assertEqual(result.canonical_archetype, "bank")


class SegmentIdentityTests(unittest.TestCase):
    """Segment identity reconciliation repairs."""

    def test_compact_and_abbreviation_reconciliation(self):
        hints = ["UnitedHealthcare", "Optum Health", "Optum Insight", "Optum Rx", "Small Ag & Turf", "Production & Precision Agriculture"]
        sources = [
            "Unitedhealthcare",
            "Optumhealth",
            "Optuminsight",
            "Optumrx",
            "Small Agriculture And Turf Segment",
            "Production And Precision Agriculture Segment",
        ]
        result = reconcile_segment_identities(hints, sources)
        for hint in hints:
            self.assertIn(hint, result["matches"], f"expected {hint} to match a source member")
        self.assertFalse(result["conflicts"])
        self.assertEqual(normalize_segment_identity("Optum Health"), normalize_segment_identity("Optumhealth"))

    def test_ambiguous_mapping_does_not_create_unsupported_duplicate_merge(self):
        result = reconcile_segment_identities(["Finance Division", "Financial Services"], ["Financial Services Segment"])
        self.assertLessEqual(len(result["matches"]), 1)
        self.assertFalse(any(len(set(row["source"] for row in result["matches"].values())) != len(result["matches"]) for _ in [0]))


class GuidanceSemanticsTests(unittest.TestCase):
    """Guidance range, actual-vs-forecast and metric repairs."""

    def _disclosures(self, text: str, published: str = "2026-02-01") -> list[dict]:
        return [{"published": published, "text": text, "source_url": "https://sec.gov/x", "evidence_id": "G1", "kind": "earnings_release_excerpt"}]

    def test_shared_currency_range_parses_both_endpoints(self):
        commitments = extract_commitments(
            self._disclosures("ASML expects total net sales of €44 billion to €45 billion for the fiscal year 2026."),
            as_of="2026-12-20",
            currency="EUR",
        )
        revenue = [row for row in commitments if row["metric"] == "revenue" and row["period"] == "FY2026"]
        self.assertTrue(revenue)
        self.assertAlmostEqual(revenue[0]["original"]["low"], 44_000.0)
        self.assertAlmostEqual(revenue[0]["original"]["high"], 45_000.0)

    def test_net_income_guidance_is_not_missed(self):
        commitments = extract_commitments(
            self._disclosures("Deere expects net income of $4.50 billion to $5.25 billion for fiscal 2027."),
            as_of="2026-12-20",
            currency="USD",
        )
        net = [row for row in commitments if row["metric"] == "net_income" and row["period"] == "FY2027"]
        self.assertTrue(net)
        self.assertAlmostEqual(net[0]["original"]["low"], 4_500.0)
        self.assertAlmostEqual(net[0]["original"]["high"], 5_250.0)

    def test_reported_actual_in_earnings_release_is_not_future_guidance(self):
        text = (
            "Full-year 2027 guidance was also provided. "
            "Worldwide net sales and revenues decreased 2%, to $12.115 billion, for the fourth quarter of 2026, "
            "compared with $12.363 billion for the fourth quarter of 2025."
        )
        commitments = extract_commitments(self._disclosures(text), as_of="2026-12-20", currency="USD")
        for row in commitments:
            if row["metric"] in {"revenue", "revenue_growth"}:
                original = row.get("original") or {}
                for endpoint in ("midpoint", "low", "high"):
                    value = original.get(endpoint)
                    if value is not None:
                        self.assertNotAlmostEqual(value, 12_115.0, places=1)


class ForecastAlignmentTests(unittest.TestCase):
    """Forecast baseline and horizon alignment repairs."""

    def _drivers(self):
        return {
            "drivers": [],
            "refusals": [],
            "currency": "USD",
            "unit": "USD_m",
            "available": False,
            "sources": {},
            "limitations": [],
            "method": "revenue_growth_forecast",
            "revenue_basis": {"status": "validated", "source": "reported history", "value": 10_000.0, "currency": "USD"},
        }

    def _history(self):
        return [{"period_end": "2025-12-31", "metrics": {"revenue": 10_000.0}, "currency": "USD"}]

    def test_guidance_applies_to_corrected_ttm_baseline_and_not_broadcast(self):
        guidance = {
            "by_metric": {"revenue": {"period": "FY2026", "midpoint": 12_000.0, "unit": "m", "currency": "USD", "evidence_ids": ["R1"]}},
            "commitments": [{"metric": "revenue", "period": "FY2026", "midpoint": 12_000.0, "unit": "m", "currency": "USD", "source_evidence_ids": ["R1"]}],
        }
        forecast = propose_driver_forecast(
            drivers=self._drivers(),
            history=self._history(),
            horizon=4,
            forward_guidance=guidance,
            base_revenue_override=11_200.0,
            subsequent_growth=[0.10, 0.08, 0.06, 0.04],
        )
        self.assertTrue(forecast["available"])
        rates = forecast["revenue_growth"]
        self.assertEqual(len(rates), 4)
        self.assertAlmostEqual(rates[0], 12_000.0 / 11_200.0 - 1.0, places=6)
        self.assertEqual(rates[1:], [0.08, 0.06, 0.04])
        self.assertNotEqual(len(set(rates)), 1)
        self.assertTrue(any("baseline reconciled" in item for item in forecast["limitations"]))

    def test_single_growth_guidance_uses_independent_path_for_later_years(self):
        guidance = {"management_guidance": {"forward_guidance": {"revenue_growth": {"period": "FY2026", "low": 0.10, "high": 0.14, "unit": "pct", "currency": "USD", "source_evidence_ids": ["G1"]}}}}
        forecast = propose_driver_forecast(drivers=self._drivers(), history=self._history(), horizon=3, management_guidance=guidance, subsequent_growth=[0.10, 0.06, 0.04])
        self.assertTrue(forecast["available"])
        self.assertAlmostEqual(forecast["revenue_growth"][0], 0.12)
        self.assertEqual(forecast["revenue_growth"][1:], [0.06, 0.04])


class GeographyAndDomicileTests(unittest.TestCase):
    """Geography, currency and domicile repairs."""

    def _cap(self):
        return {"damodaran": {"ctryprem": {"country_table": {"Taiwan": {}, "United States": {}, "Netherlands": {}}}}}

    def test_iso_and_regional_geography_labels(self):
        self.assertEqual(_canonical_geography_loose("JP"), "Japan")
        self.assertEqual(_canonical_geography_loose("TW"), "Taiwan")
        self.assertEqual(_canonical_geography_loose("Western Europe"), "Europe")
        self.assertEqual(_canonical_geography_loose("Asia Africa Oceania And Middle East"), "Rest of world")

    def test_domicile_extraction_from_filing_text(self):
        evidence = [_ev("TSMC is headquartered in Hsinchu, Taiwan and operates wafer fabrication facilities.", eid="D1")]
        domicile = _issuer_domicile_from_evidence(evidence)
        self.assertEqual(domicile["country"], "Taiwan")

    def test_country_exposure_prefers_domicile_and_reporting_currency_fallback(self):
        exposures, basis, warning = _country_exposure({"country": "United States"}, self._cap(), domicile_country="Taiwan", reporting_currency="TWD")
        self.assertEqual(exposures, {"Taiwan": 1.0})
        self.assertIn("domicile", basis)
        self.assertIsNone(warning)

        exposures2, basis2, warning2 = _country_exposure({"country": "United States"}, self._cap(), reporting_currency="TWD")
        self.assertEqual(exposures2, {"Taiwan": 1.0})
        self.assertIn("reporting-currency", basis2)
        self.assertIsNotNone(warning2)


class ClaimAndEligibilityTests(unittest.TestCase):
    """Stale claim bound and publication/eligibility separation repairs."""

    def test_stale_observation_not_treated_as_conservative_bound(self):
        profile = {
            "claims": {"unresolved_claims": ["total_debt"], "total_debt": None},
            "actuals": {"revenue": 50_000.0},
            "reporting_to_valuation_rate": 1.0,
            "shares": 100.0,
        }
        stale = {"total_debt": {"value_m": 32_888.0, "period_end": "2021-10-31"}}
        bounds = _compute_claim_bounds(profile, {"peer_metrics": {}}, stale, {"base_equity_value": 100_000.0})
        self.assertEqual(bounds["claim_bounds"], [])
        self.assertTrue(any(item["item"] == "total_debt" for item in bounds["unbounded_items"]))
        self.assertTrue(bounds["point_estimate_refused"])
        record = next(item for item in bounds["unbounded_items"] if item["item"] == "total_debt")
        self.assertEqual(record["stale_observation"]["value"], 32_888.0)
        self.assertIn("direction_evidence", record)

    def test_material_economic_failure_blocks_defensibility_and_risk_eligibility(self):
        result = assess_eligibility(
            evidence_count=8,
            research={"business_model": {"name": "x"}, "financial_position": {"facts": {"revenue": 1}}},
            financial_data_quality={"annual_filing": {"form": "10-K"}},
            valuation={"base_value_per_share": 1, "methods": [1]},
            claims_bounds={},
            economic_validation={"material_validation_failures": ["unsubstantiated_capex_pct_revenue_departure"]},
            adversarial={},
            peers={"baskets": {"x": {"adequate": True}}},
            confidence={},
            stability=None,
            provenance={"actuals": {key: 1 for key in ("revenue", "operating_income", "cash_and_equivalents", "total_debt", "diluted_shares")}},
        )
        self.assertTrue(result["valuation_mathematically_computed"])
        self.assertFalse(result["valuation_financially_defensible"])
        self.assertFalse(result["point_estimate_publishable"])
        self.assertFalse(result["eligible_for_portfolio_risk_analysis"])
        self.assertFalse(result["eligible_for_valuation_driven_allocation"])
        self.assertTrue(result["diagnostic_value_available"])
        self.assertIn("economic_validation:unsubstantiated_capex_pct_revenue_departure", result["analytical_blockers"])


class FinancialIntegrityTests(unittest.TestCase):
    """Earnings release annual bridging and inline debt composition repairs."""

    def test_full_year_release_row_is_recognised(self):
        text = (
            "Three Months Ended\nNovember 27, 2026\nNovember 28, 2025\n"
            "Twelve Months Ended\nNovember 27, 2026\nNovember 28, 2025\n"
            "Total revenue 6,866 6,194 26,642 23,769\n"
            "Operating income 1,800 1,700 9,428 8,700\n"
        )
        row = _extract_6k_row(text, [r"Total revenue"], annual_end=date(2025, 11, 28), filing_date=date(2026, 12, 9))
        self.assertIsNotNone(row)
        self.assertTrue(row["is_annual_full_year"])
        self.assertTrue(row["has_ytd"])
        self.assertAlmostEqual(row["current_ytd"], 26_642.0)
        self.assertAlmostEqual(row["prior_ytd"], 23_769.0)

    def test_inline_debt_components_synthesize_current_total_debt(self):
        actuals = {"claim_statuses": {"total_debt": "missing_unresolved"}}
        summary = {
            "accounting": {
                "short_term_borrowings": 15_102.0,
                "short_term_securitization_borrowings": 5_503.0,
                "long_term_debt_noncurrent": 40_612.0,
            }
        }
        issues = _apply_inline_xbrl_summary(actuals, summary, {"form": "10-K", "filing_date": "2026-12-17"})
        self.assertEqual(issues, [])
        self.assertAlmostEqual(actuals["total_debt"], 61_217.0)
        self.assertEqual(actuals["claim_statuses"]["total_debt"], "verified")
        self.assertEqual(actuals["total_debt_components"]["basis"], "sum_of_mutually_exclusive_balance_sheet_debt_components_from_inline_xbrl")

    def test_fiscal_year_end_month_inferred_from_annual_filing(self):
        analysis = {
            "financial_package": {
                "financial_data_quality": {"annual_report_date": "2025-11-28"},
                "company_inputs": {"annual_filing": {"report_date": "2025-11-28"}},
            }
        }
        self.assertEqual(_fiscal_year_end_month_from_analysis(analysis), 11)


class ReitAndMethodologyTests(unittest.TestCase):
    """REIT named-input refusal and methodology audit repairs."""

    def _profile(self):
        return {
            "company_id": "REIT1",
            "archetype": "equity REIT",
            "actuals": {"revenue": 100.0, "net_income": 50.0, "operating_income": 40.0, "depreciation_amortization": 20.0},
            "reit_inputs": {"net_income_common": 50.0, "depreciation_amortization": 20.0, "adjusted_ebitda": 60.0},
        }

    def test_missing_reit_assumptions_named_refusal(self):
        for fixture in ({"assumptions": {}}, {"assumptions": {"affo_multiple": [12.0]}}):
            with self.assertRaises(ValidationError) as ctx:
                run_reit_valuation(self._profile(), fixture, {"scenarios": {"base": {}}}, {})
            self.assertIn("is missing/unresolved named assumptions", str(ctx.exception))

    def test_missing_reit_financial_input_named_refusal(self):
        with self.assertRaises(ValidationError) as ctx:
            run_reit_valuation(self._profile(), {"assumptions": {"affo_multiple": [12.0], "noi_cap_rate": [0.07]}}, {"scenarios": {"base": {}}}, {})
        self.assertIn("requires sourced recurring/maintenance capex", str(ctx.exception))

    def test_methodology_audit_exposes_selected_and_executed(self):
        result = {"template_id": "reit_nav_affo", "methods": [{"template_id": "reit_nav_affo"}], "refused": False, "warnings": []}
        audit = _methodology_audit(result, family="reit", profile=self._profile(), selected_template="reit_nav_affo")
        self.assertEqual(audit["selected_methodology"], "reit_nav_affo")
        self.assertEqual(audit["executed_methodology"], "reit_nav_affo")
        self.assertTrue(audit["selected_equals_executed"])
        self.assertEqual(audit["calculation_status"], "computed")


class ReviewFollowupTests(unittest.TestCase):
    """Regression tests for independent-review findings resolved after the first pass."""

    def test_decimal_comma_guidance_amounts_and_percentages(self):
        disclosures = [
            {
                "published": "2026-02-01",
                "text": "We expect revenue of $4,5 billion and growth of 12,5% for fiscal 2027.",
                "source_url": "https://sec.gov/x",
                "evidence_id": "G2",
                "kind": "earnings_release_excerpt",
            }
        ]
        commitments = extract_commitments(disclosures, as_of="2026-12-20", currency="USD")
        revenue = [row for row in commitments if row["metric"] == "revenue"]
        growth = [row for row in commitments if row["metric"] == "revenue_growth"]
        self.assertTrue(revenue)
        self.assertAlmostEqual(revenue[0]["original"]["low"], 4_500.0)
        self.assertTrue(growth)
        self.assertAlmostEqual(growth[0]["original"]["low"], 0.125)

    def test_forward_to_exceed_is_guidance_not_actual(self):
        disclosures = [
            {"published": "2026-02-01", "text": "We expect revenue to exceed $5 billion in fiscal 2027.", "source_url": "https://sec.gov/x", "evidence_id": "G3", "kind": "earnings_release_excerpt"}
        ]
        commitments = extract_commitments(disclosures, as_of="2026-12-20", currency="USD")
        revenue = [row for row in commitments if row["metric"] == "revenue"]
        self.assertTrue(revenue)
        self.assertAlmostEqual(revenue[0]["original"]["low"], 5_000.0)

    def test_stale_total_debt_not_marked_verified_by_unrelated_inline_key(self):
        actuals = {"total_debt": 32_888.0, "claim_statuses": {"total_debt": "stale_unverified"}}
        summary = {"accounting": {"content_production": 500.0}}
        _apply_inline_xbrl_summary(actuals, summary, {"form": "10-K", "filing_date": "2026-12-17"})
        self.assertAlmostEqual(actuals["total_debt"], 32_888.0)
        self.assertNotEqual(actuals.get("claim_statuses", {}).get("total_debt"), "verified")

    def test_inline_debt_uses_total_when_only_current_plus_total_are_present(self):
        actuals = {"claim_statuses": {}}
        summary = {"accounting": {"long_term_debt_current": 10.0, "long_term_debt_total": 100.0}}
        _apply_inline_xbrl_summary(actuals, summary, {"form": "10-K", "filing_date": "2026-12-17"})
        self.assertAlmostEqual(actuals["total_debt"], 100.0)

    def test_equal_best_segment_sources_are_ambiguous_not_greedy(self):
        result = reconcile_segment_identities(["Business"], ["Large Business", "Small Business"])
        self.assertFalse(result["matches"])
        self.assertTrue(any(conflict.get("reason") == "ambiguous_source_for_hint" for conflict in result["conflicts"]))

    def test_domicile_ignores_subsidiary_context(self):
        evidence = [_ev("Our subsidiary is incorporated in Ireland and operates there. The parent company is headquartered in the United States.", eid="D2")]
        domicile = _issuer_domicile_from_evidence(evidence)
        self.assertEqual(domicile["country"], "United States")

    def test_eur_reporting_currency_does_not_guess_a_single_country(self):
        cap = {"damodaran": {"ctryprem": {"country_table": {"United States": {}, "Netherlands": {}}}}}
        exposures, basis, warning = _country_exposure({"country": "United States"}, cap, reporting_currency="EUR")
        self.assertEqual(exposures, {"United States": 1.0})
        self.assertIn("does not determine a single jurisdiction", basis)
        self.assertIn("multi_country_currency_domicile_unresolved", warning)

    def test_hospital_reimbursed_by_medicaid_is_not_managed_care(self):
        market = {"name": "Hospital Co", "industry": "Hospitals", "sector": "Healthcare", "sic_description": "General Medical and Surgical Hospitals"}
        result = classify_company(None, [_ev("We operate hospitals reimbursed by Medicaid for patient care.")], market)
        self.assertNotEqual(result.archetype, "managed care")
        self.assertNotEqual(result.canonical_archetype, "managed_care")

    def test_sub_terminal_and_negative_guidance_fade_to_terminal_not_flat(self):
        drivers = {
            "drivers": [],
            "refusals": [],
            "currency": "USD",
            "unit": "USD_m",
            "available": False,
            "sources": {},
            "limitations": [],
            "method": "revenue_growth_forecast",
            "revenue_basis": {"status": "validated", "source": "reported history", "value": 10_000.0, "currency": "USD"},
        }
        history = [{"period_end": "2025-12-31", "metrics": {"revenue": 10_000.0}, "currency": "USD"}]
        guidance = {"management_guidance": {"forward_guidance": {"revenue_growth": {"period": "FY2026", "low": 0.01, "high": 0.03, "unit": "pct", "currency": "USD", "source_evidence_ids": ["G1"]}}}}
        forecast = propose_driver_forecast(drivers=drivers, history=history, horizon=3, management_guidance=guidance)
        self.assertTrue(forecast["available"])
        self.assertAlmostEqual(forecast["revenue_growth"][0], 0.02)
        self.assertGreater(forecast["revenue_growth"][1], forecast["revenue_growth"][0])
        self.assertEqual(forecast["basis"][1]["growth_kind"], "damped_fade_to_terminal_growth")

    def test_publication_gate_withholds_authoritative_value(self):
        from invest.analysis.orchestrator import _apply_publication_gate

        result = {
            "base_value_per_share_published": 100.0,
            "base_value_per_share_conditional": 100.0,
            "point_estimate_justified": True,
            "point_estimate_refusal_reasons": [],
            "analysis_status": {"status": "complete", "label": "Complete", "reason": "published"},
            "eligibility": {"point_estimate_publishable": False, "conditional_valuation": True, "valuation_financially_defensible": True, "analytical_blockers": []},
        }
        gated = _apply_publication_gate(result)
        self.assertIsNone(gated["base_value_per_share_published"])
        self.assertFalse(gated["point_estimate_justified"])
        self.assertEqual(gated["analysis_status"]["status"], "conditional_valuation")
        self.assertIn("conditional_valuation_not_publishable_as_point_estimate", gated["point_estimate_refusal_reasons"])

    def test_news_exceptional_categories_are_specific(self):
        from invest.analysis.news import _EVENT_CATEGORIES

        category_map = {row[0]: row[1] for row in _EVENT_CATEGORIES}
        self.assertIsNone(category_map["termination_fee"].search("termination of the merger agreement"))
        self.assertIsNotNone(category_map["termination_fee"].search("a termination fee of $500 million"))
        self.assertIsNone(category_map["asset_disposal"].search("waste disposal services"))
        self.assertIsNotNone(category_map["asset_disposal"].search("sale of a business segment"))
        self.assertIsNotNone(category_map["export_restriction"].search("new export controls on chips"))
        self.assertIsNone(category_map["tariff_trade"].search("new export controls on chips"))

    def test_reit_invalid_assumptions_are_named_refusals(self):
        profile = {
            "company_id": "REIT2",
            "archetype": "equity REIT",
            "actuals": {"revenue": 100.0, "net_income": 50.0, "operating_income": 40.0, "depreciation_amortization": 20.0},
            "reit_inputs": {"net_income_common": 50.0, "depreciation_amortization": 20.0, "adjusted_ebitda": 60.0},
        }
        for fixture in (
            {"assumptions": {"affo_multiple": [-1.0], "noi_cap_rate": [0.07]}},
            {"assumptions": {"affo_multiple": [12.0], "noi_cap_rate": [0.9]}},
        ):
            with self.assertRaises(ValidationError) as ctx:
                run_reit_valuation(profile, fixture, {"scenarios": {"base": {}}}, {})
            self.assertIn("is missing/unresolved named assumptions", str(ctx.exception))

    def test_methodology_audit_on_specialized_refusal_is_boolean(self):
        audit = _methodology_audit(
            {"template_id": "insurer_specialized", "refused": True, "methods": [], "missing_inputs": ["book_value"]},
            family="insurer",
            profile={"company_id": "X", "archetype": "insurer"},
            selected_template="insurer_valuation",
        )
        self.assertIs(audit["selected_equals_executed"], True)
        self.assertEqual(audit["calculation_status"], "refused_missing_inputs")


if __name__ == "__main__":
    unittest.main()
