"""WP2/WP4 focused tests: comparable incremental NWC, metric-specific evidence,
incremental-ROIC denominator diagnosis, post-bridge revalidation, and single
deterministic adversarial validation shared by scoring and eligibility."""

import unittest
from typing import ClassVar
from unittest.mock import patch

from invest.analysis import orchestrator as orch
from invest.analysis.economic_validation import validate_adversarial_review, validate_economic_forecast
from invest.analysis.eligibility import assess_eligibility
from invest.analysis.reliability import _confidence_and_uncertainty
from invest.cases.stock_valuation import _fallback_assumptions
from invest.valuation.forecasting import historical_incremental_nwc


def _row(mid, metric, values, *, mechanism="x" * 30, evidence_ids=None, rationale="r" * 30):
    provenance = "derived_calculation" if metric in {"cash_tax_rate", "dep_amort_pct_revenue", "capex_pct_revenue"} else "independent_forecast"
    return {
        "assumption_id": mid,
        "metric": metric,
        "values": list(values),
        "provenance": provenance,
        "rationale": rationale,
        "mechanism": mechanism,
        "evidence_ids": list(evidence_ids or []),
    }


def _base_assumptions(
    *,
    growth=0.20,
    margin=0.20,
    capex=0.05,
    da=0.04,
    nwc=0.02,
    growth_mechanism="x" * 30,
    growth_evidence=None,
    capex_mechanism="x" * 30,
    capex_evidence=None,
    nwc_mechanism="x" * 30,
    nwc_evidence=None,
):
    return [
        _row("g", "revenue_growth", [growth] * 5 if not isinstance(growth, list) else growth, mechanism=growth_mechanism, evidence_ids=growth_evidence),
        _row("m", "ebit_margin", [margin] * 5),
        _row("t", "cash_tax_rate", [0.21] * 5),
        _row("d", "dep_amort_pct_revenue", [da] * 5),
        _row("c", "capex_pct_revenue", [capex] * 5, mechanism=capex_mechanism, evidence_ids=capex_evidence),
        _row("n", "nwc_pct_incremental_revenue", [nwc] * 5, mechanism=nwc_mechanism, evidence_ids=nwc_evidence),
    ]


def _validate(profile, history, assumptions, evidence=None):
    return validate_economic_forecast(
        profile=profile,
        assumptions=assumptions,
        ai_validation={},
        history=history,
        peers={"peer_metrics": {}},
        evidence=evidence or [],
        conditions={},
        dependencies={},
        horizon=5,
    )


def _hist(period_end, revenue, operating, capex, da, **wc):
    return {"period_end": period_end, "metrics": {"revenue": revenue, "operating_income": operating, "capex": capex, "depreciation_amortization": da, **wc}}


# Balance/revenue levels are 7%/10%/10% (median 10%) while matched ΔNWC/Δrevenue pairs are
# +50/+200=25% and +30/+300=10% (median 17.5%): the two quantities are not interchangeable.
NWC_HISTORY = [
    _hist("2022-12-31", 1000.0, 200.0, 50.0, 40.0, receivables=100.0, inventory=50.0, payables=80.0),
    _hist("2023-12-31", 1200.0, 240.0, 60.0, 48.0, receivables=150.0, inventory=60.0, payables=90.0),
    _hist("2024-12-31", 1500.0, 300.0, 75.0, 60.0, receivables=180.0, inventory=75.0, payables=105.0),
]
NWC_PROFILE = {"actuals": {"revenue": 1500.0, "operating_income": 300.0, "cash_tax_rate": 0.21, "stockholders_equity": 500.0, "total_debt": 100.0, "cash_and_equivalents": 50.0}}


class ComparableIncrementalNwcTests(unittest.TestCase):
    def test_helper_uses_matched_delta_delta_not_balance_level(self):
        result = historical_incremental_nwc(NWC_HISTORY)
        self.assertEqual(result["pair_count"], 2)
        self.assertAlmostEqual(result["estimate"], 0.175)
        self.assertAlmostEqual(result["pooled_estimate"], 80.0 / 500.0)
        self.assertEqual(result["components_included"], ["inventory", "payables", "receivables"])
        self.assertIn("contract_liabilities", result["undisclosed_components"])

    def test_contract_liabilities_included_and_scope_mismatch_excluded(self):
        wc = {"receivables": 100.0, "inventory": 50.0, "payables": 80.0}
        history = [
            _hist("2023-12-31", 1000.0, 200.0, 50.0, 40.0, **wc, deferred_revenue_current=20.0, deferred_revenue_noncurrent=10.0),
            _hist("2024-12-31", 2000.0, 400.0, 100.0, 80.0, **{**wc, "receivables": 200.0}, deferred_revenue_current=60.0, deferred_revenue_noncurrent=40.0),
        ]
        result = historical_incremental_nwc(history)
        # NWC 40 -> 70; delta 30 / delta revenue 1000 = 3%.
        self.assertAlmostEqual(result["estimate"], 0.03)
        self.assertIn("contract_liabilities", result["components_included"])

        # Second period drops contract liabilities: scope mismatch vs first period.
        mismatched = [history[0], _hist("2024-12-31", 2000.0, 400.0, 100.0, 80.0, **{**wc, "receivables": 200.0})]
        scoped = historical_incremental_nwc(mismatched)
        self.assertIsNone(scoped["estimate"])
        self.assertEqual(scoped["excluded_pairs"][0]["reason"], "component_scope_mismatch")

    def test_forecast_at_incremental_median_passes_but_balance_proxy_level_is_flagged(self):
        ok = _validate(NWC_PROFILE, NWC_HISTORY, _base_assumptions(nwc=0.175))
        self.assertAlmostEqual(ok["history_anchors"]["nwc_pct_incremental_revenue_median"], 0.175)
        self.assertAlmostEqual(ok["history_anchors"]["nwc_balance_pct_revenue_median"], 0.10)
        self.assertFalse(any(row["metric"] == "nwc_pct_incremental_revenue" for row in ok["material_departures"]))

        flagged = _validate(NWC_PROFILE, NWC_HISTORY, _base_assumptions(nwc=0.05))
        reasons = [reason for row in flagged["material_departures"] if row["metric"] == "nwc_pct_incremental_revenue" for reason in row["material_reasons"]]
        self.assertTrue(any("vs_historical_incremental" in reason for reason in reasons), reasons)
        self.assertIn("unsubstantiated_nwc_pct_incremental_revenue_departure", flagged["material_validation_failures"])
        revision = next(row for row in flagged["revisions"] if row["metric"] == "nwc_pct_incremental_revenue")
        sensitivity = revision["anchor_replacement_sensitivity"]
        self.assertFalse(sensitivity["consumed_in_valuation"])
        self.assertAlmostEqual(sensitivity["values"][0], 0.175)

    def test_fallback_assumptions_use_incremental_estimate(self):
        actuals = {**NWC_PROFILE["actuals"], "depreciation_amortization": 60.0, "capex": 75.0, "receivables": 180.0, "inventory": 75.0, "payables": 105.0, "sbc": 0.0}
        fallback = _fallback_assumptions(NWC_HISTORY, actuals, horizon=5)
        self.assertAlmostEqual(fallback["assumptions"]["nwc_pct_incremental_revenue"][0], 0.175)
        self.assertTrue(any("matched historical delta NWC/delta revenue" in note for note in fallback["fallback_notes"]))


class MetricSpecificEvidenceTests(unittest.TestCase):
    HISTORY: ClassVar[list] = [
        _hist("2024-12-31", 900.0, 180.0, 45.0, 36.0, receivables=90.0, inventory=45.0, payables=90.0),
        _hist("2025-12-31", 1000.0, 200.0, 50.0, 40.0, receivables=100.0, inventory=50.0, payables=100.0),
    ]
    PROFILE: ClassVar[dict] = {
        "actuals": {
            "revenue": 1000.0,
            "operating_income": 200.0,
            "cash_tax_rate": 0.21,
            "stockholders_equity": 500.0,
            "total_debt": 100.0,
            "cash_and_equivalents": 50.0,
        }
    }

    def _run(self, evidence):
        assumptions = _base_assumptions(growth=0.10, capex=0.30, capex_evidence=["E1"])
        return _validate(self.PROFILE, self.HISTORY, assumptions, evidence)

    def test_generic_citation_does_not_pass_for_capex(self):
        result = self._run([{"evidence_id": "E1", "kind": "filing_excerpt", "text": "Revenue growth reflected pricing and market share gains."}])
        departure = next(row for row in result["material_departures"] if row["metric"] == "capex_pct_revenue")
        self.assertTrue(departure["generic_evidence_ids_only"])
        self.assertEqual(departure["metric_specific_evidence_ids"], [])
        self.assertIn("unsubstantiated_capex_pct_revenue_departure", result["material_validation_failures"])

    def test_metric_specific_citation_passes(self):
        result = self._run(
            [{"evidence_id": "E1", "kind": "filing_excerpt", "text": "Capital expenditure is expected at 18% of revenue, including purchases of property and equipment for capacity additions."}]
        )
        self.assertNotIn("unsubstantiated_capex_pct_revenue_departure", result["material_validation_failures"])
        accepted = {row["metric"]: row for row in result["accepted_assumptions"]}
        self.assertEqual(accepted["capex_pct_revenue"]["economic_validation_flag"], "justified_with_mechanism")

    def test_unknown_citation_does_not_pass(self):
        assumptions = _base_assumptions(growth=0.10, capex=0.30, capex_evidence=["E404"])
        result = _validate(self.PROFILE, self.HISTORY, assumptions, [])
        self.assertIn("unsubstantiated_capex_pct_revenue_departure", result["material_validation_failures"])


class IncrementalRoicDenominatorTests(unittest.TestCase):
    def test_immaterial_positive_reinvestment_is_diagnosed_not_extreme_or_pass(self):
        history = [
            _hist("2024-12-31", 8000.0, 800.0, 400.0, 390.0, receivables=400.0, inventory=100.0, payables=200.0),
            _hist("2025-12-31", 8200.0, 820.0, 410.0, 400.0, receivables=410.0, inventory=102.0, payables=205.0),
        ]
        profile = {"actuals": {"revenue": 8400.0, "operating_income": 840.0, "cash_tax_rate": 0.21, "stockholders_equity": 5000.0, "total_debt": 100.0, "cash_and_equivalents": 100.0}}
        assumptions = _base_assumptions(growth=0.02, margin=0.11, capex=0.0502, da=0.05, nwc=0.0)
        result = _validate(profile, history, assumptions)
        roic = next(c for c in result["forecast_checks"] if c["name"] == "implied_incremental_roic")
        self.assertEqual(roic["status"], "denominator_immaterial_not_comparable")
        self.assertIsNone(roic["value"])
        self.assertFalse(roic["reinvestment_base_reliable"])
        self.assertEqual(roic["eligible_years"], 0)
        self.assertTrue(roic["excluded_years"])
        self.assertTrue(all(y["exclusion_reason"] == "immaterial_positive_net_reinvestment" for y in roic["excluded_years"]))
        self.assertTrue(all(y["net_reinvestment"] > 0 for y in roic["excluded_years"]))
        self.assertNotIn("implied_incremental_roic_extreme", result["material_validation_failures"])
        consistency = next(c for c in result["forecast_checks"] if c["name"] == "reinvestment_growth_consistency")
        self.assertNotEqual(consistency["status"], "implied_incremental_roic_extreme")
        # Direct economics are still reported alongside the diagnosed denominator.
        self.assertIn("forecast_nwc_change_total", roic)
        self.assertIn("average_forecast_ebit_margin", roic)

    def test_materially_positive_denominator_extreme_is_preserved(self):
        history = [
            _hist("2023-12-31", 500.0, 140.0, 30.0, 25.0, receivables=120.0, inventory=30.0, payables=100.0),
            _hist("2024-12-31", 650.0, 182.0, 39.0, 32.5, receivables=156.0, inventory=39.0, payables=130.0),
            _hist("2025-12-31", 850.0, 238.0, 51.0, 42.5, receivables=204.0, inventory=51.0, payables=170.0),
        ]
        profile = {"actuals": {"revenue": 1000.0, "operating_income": 280.0, "cash_tax_rate": 0.21, "stockholders_equity": 500.0, "total_debt": 100.0, "cash_and_equivalents": 50.0}}
        assumptions = _base_assumptions(
            growth=[0.30, 0.28, 0.26, 0.24, 0.22],
            margin=0.45,
            capex=0.06,
            da=0.05,
            nwc=0.02,
            growth_mechanism="x",
            growth_evidence=["E1"],
            capex_evidence=["E1"],
        )
        evidence = [
            {"evidence_id": "E1", "kind": "filing_excerpt", "text": "General market commentary."},
            {"evidence_id": "E2", "kind": "filing_excerpt", "text": "Pricing and mix lifted margin with operating leverage."},
        ]
        # Margin row cites E2 via mechanism path; keep it simple by citing E1 on margin too is
        # unnecessary (margin justification needs mechanism length only).
        result = _validate(profile, history, assumptions, evidence)
        roic = next(c for c in result["forecast_checks"] if c["name"] == "implied_incremental_roic")
        self.assertEqual(roic["eligible_years"], 5)
        self.assertEqual(roic["status"], "reinvestment_base_incomplete")
        self.assertGreater(roic["value"], 1.0)
        self.assertIn("implied_incremental_roic_extreme", result["material_validation_failures"])


class FailClosedComparatorTests(unittest.TestCase):
    # History with revenue/margin/capex/D&A but no working-capital components: zero matched pairs.
    NO_WC_HISTORY: ClassVar[list] = [
        _hist("2024-12-31", 900.0, 180.0, 45.0, 36.0),
        _hist("2025-12-31", 1000.0, 200.0, 50.0, 40.0),
    ]
    PROFILE: ClassVar[dict] = {
        "actuals": {
            "revenue": 1000.0,
            "operating_income": 200.0,
            "cash_tax_rate": 0.21,
            "stockholders_equity": 500.0,
            "total_debt": 100.0,
            "cash_and_equivalents": 50.0,
        }
    }

    def test_material_nwc_with_zero_matched_pairs_fails_closed(self):
        result = _validate(self.PROFILE, self.NO_WC_HISTORY, _base_assumptions(growth=0.10, nwc=0.277))
        departure = next(row for row in result["material_departures"] if row["metric"] == "nwc_pct_incremental_revenue")
        self.assertIn("nwc_incremental_no_matched_historical_pairs", departure["material_reasons"])
        self.assertTrue(departure["comparator_missing"])
        self.assertIn("unsubstantiated_nwc_pct_incremental_revenue_departure", result["material_validation_failures"])
        self.assertEqual(result["publication_status"], "conditional_valuation")
        accepted = {row["metric"]: row for row in result["accepted_assumptions"]}
        self.assertEqual(accepted["nwc_pct_incremental_revenue"]["economic_validation_flag"], "unsubstantiated_material_departure")

    def test_material_nwc_without_comparator_preserved_when_quantitatively_supported(self):
        evidence = [
            {
                "evidence_id": "E1",
                "kind": "filing_excerpt",
                "text": "Working capital is expected to absorb 28% of incremental revenue, led by receivables growth of 12%.",
            }
        ]
        result = _validate(self.PROFILE, self.NO_WC_HISTORY, _base_assumptions(growth=0.10, nwc=0.277, nwc_evidence=["E1"]), evidence)
        self.assertNotIn("unsubstantiated_nwc_pct_incremental_revenue_departure", result["material_validation_failures"])
        accepted = {row["metric"]: row for row in result["accepted_assumptions"]}
        self.assertEqual(accepted["nwc_pct_incremental_revenue"]["economic_validation_flag"], "justified_with_mechanism")

    def test_negated_disclosure_and_keyword_only_mentions_are_not_support(self):
        for text in (
            "We do not disclose forward capex.",
            "Capital expenditure plans were discussed for capacity additions.",
            "No capital expenditure guidance was provided for the coming year.",
        ):
            with self.subTest(text=text):
                result = _validate(
                    self.PROFILE,
                    self.NO_WC_HISTORY,
                    _base_assumptions(growth=0.10, capex=0.30, capex_evidence=["E1"], nwc=0.02),
                    [{"evidence_id": "E1", "kind": "filing_excerpt", "text": text}],
                )
                self.assertIn("unsubstantiated_capex_pct_revenue_departure", result["material_validation_failures"])

    def test_missing_capex_comparator_fails_closed_unless_supported(self):
        history = [
            {"period_end": "2024-12-31", "metrics": {"revenue": 900.0, "operating_income": 180.0, "depreciation_amortization": 36.0, "receivables": 90.0, "inventory": 45.0, "payables": 90.0}},
            {"period_end": "2025-12-31", "metrics": {"revenue": 1000.0, "operating_income": 200.0, "depreciation_amortization": 40.0, "receivables": 100.0, "inventory": 50.0, "payables": 100.0}},
        ]
        unsupported = _validate(self.PROFILE, history, _base_assumptions(growth=0.10, capex=0.18))
        departure = next(row for row in unsupported["material_departures"] if row["metric"] == "capex_pct_revenue")
        self.assertIn("capex_no_historical_comparator", departure["material_reasons"])
        self.assertIn("unsubstantiated_capex_pct_revenue_departure", unsupported["material_validation_failures"])

        supported = _validate(
            self.PROFILE,
            history,
            _base_assumptions(growth=0.10, capex=0.18, capex_evidence=["E1"]),
            [{"evidence_id": "E1", "kind": "filing_excerpt", "text": "Capital expenditure is expected at 18% of revenue over the plan period."}],
        )
        self.assertNotIn("unsubstantiated_capex_pct_revenue_departure", supported["material_validation_failures"])

    def test_out_of_bounds_anchor_replacement_fails_closed(self):
        history = [
            _hist("2022-12-31", 1000.0, 200.0, 50.0, 40.0, receivables=60.0, inventory=20.0, payables=60.0),
            _hist("2024-12-31", 2000.0, 400.0, 100.0, 80.0, receivables=120.0, inventory=40.0, payables=120.0),
        ]
        result = _validate(self.PROFILE, history, _base_assumptions(growth=0.45, growth_mechanism="x"))
        self.assertIn("unsubstantiated_revenue_growth_departure", result["material_validation_failures"])
        self.assertFalse(any(row["metric"] == "revenue_growth" and row["action"] == "replaced_with_historical_anchor" for row in result["revisions"]))

    def test_fallback_balance_proxy_is_diagnostic_only_not_consumed(self):
        actuals = {**self.PROFILE["actuals"], "depreciation_amortization": 40.0, "capex": 50.0, "receivables": 180.0, "inventory": 75.0, "payables": 105.0, "sbc": 0.0}
        fallback = _fallback_assumptions(self.NO_WC_HISTORY, actuals, horizon=5)
        self.assertEqual(fallback["assumptions"]["nwc_pct_incremental_revenue"][0], 0.0)
        notes = " ".join(fallback["fallback_notes"])
        self.assertIn("diagnostic only and not consumed", notes)
        self.assertIn("15.0%", notes)


class PostBridgeRevalidationTests(unittest.TestCase):
    BASE: ClassVar[list] = [{"metric": "revenue_growth", "values": [0.10] * 5}]
    CHANGED: ClassVar[list] = [{"metric": "revenue_growth", "values": [0.08] * 5}]

    def _helper(self, verify_side, validate_side):
        with patch.object(orch, "_verify_or_revert_accounting_bridge", side_effect=verify_side) as verify, patch.object(orch, "validate_economic_forecast", side_effect=validate_side) as validate:
            outcome = orch._revalidate_final_forecast_after_bridge(
                {"actuals": {"revenue": 100.0}},
                list(self.BASE),
                {"revisions": [], "material_validation_failures": [], "publication_status": "validated"},
                history=[],
                peers={},
                evidence=[],
                conditions={},
                dependencies={},
                horizon=5,
                accounting_bridge={"applies_to_forecast": True},
                unadjusted_actuals={"revenue": 100.0},
                interventions=[],
            )
        return outcome, verify, validate

    def test_changed_path_reverified_and_revalidated_once_bounded(self):
        def fake_validate(**kwargs):
            revisions = [{"metric": "revenue_growth", "action": "replaced_with_historical_anchor"}] if kwargs["assumptions"] == self.BASE else []
            return {"accepted_assumptions": list(self.CHANGED), "revisions": revisions, "material_validation_failures": [], "warnings": []}

        (_bridge, _verif, final, merged), verify, validate = self._helper(lambda *a, **k: ({"applies_to_forecast": True}, {"status": "verified"}), fake_validate)
        self.assertEqual(final, self.CHANGED)
        self.assertEqual(validate.call_count, 2)
        self.assertEqual(verify.call_count, 2)
        self.assertEqual(verify.call_args_list[1].kwargs["assumptions"], self.CHANGED)
        self.assertEqual(len(merged["post_bridge_revalidations"]), 2)
        self.assertTrue(merged["post_bridge_revalidations"][0]["assumptions_changed"])
        self.assertFalse(merged["post_bridge_revalidations"][1]["assumptions_changed"])

    def test_late_bridge_revert_settles_on_restored_actuals(self):
        applies = iter([True, False])

        def fake_verify(*args, **kwargs):
            return {"applies_to_forecast": next(applies)}, {"status": "verified" if args else "reverted"}

        def fake_validate(**kwargs):
            accepted = list(self.CHANGED) if kwargs["assumptions"] == self.BASE else kwargs["assumptions"]
            return {"accepted_assumptions": accepted, "revisions": [], "material_validation_failures": [], "warnings": []}

        (bridge, _verif, _final, merged), _verify, validate = self._helper(fake_verify, fake_validate)
        self.assertFalse(bridge["applies_to_forecast"])
        self.assertEqual(validate.call_count, 2)
        self.assertEqual(merged["post_bridge_revalidations"][-1]["attempt"], "terminal_on_restored_actuals")


class SingleAdversarialValidationTests(unittest.TestCase):
    LEGACY: ClassVar[dict] = {
        "verdict": "challenged",
        "material_challenges": [
            {
                "assumption_metric": "revenue_growth",
                "severity": "high",
                "challenge": "Growth may be optimistic.",
                "mechanism_flaw": "demand risk",
                "evidence_ids": [],
                "suggested_review": "review growth evidence",
            }
        ],
    }

    def _confidence(self, adversarial):
        return _confidence_and_uncertainty(
            profile={},
            financial_package={"financial_data_quality": {"interim_reconciliation": {"available": True}}},
            research={},
            peers={"baskets": {"direct": {"adequate": True}}},
            dependencies={"coverage": {"quantitative_edges": 1}},
            valuation={},
            economic_validation={},
            adversarial=adversarial,
            claims_bounds={},
            stability=None,
            market={},
            redflag_consequences={"coverage": {"assessed_fraction": 1.0}},
            translation_treatment={},
        )

    def _eligibility(self, adversarial, validation=None):
        return assess_eligibility(
            evidence_count=8,
            research={"business_model": {"name": "x"}, "financial_position": {"facts": {"revenue": 1}}},
            financial_data_quality={"annual_filing": {"form": "10-K"}, "interim_reconciliation": {"available": True}},
            valuation={"base_value_per_share": 1, "methods": [1]},
            claims_bounds={},
            economic_validation={},
            adversarial=adversarial,
            peers={"baskets": {"x": {"adequate": True}}},
            confidence={},
            stability=None,
            provenance={"actuals": {key: 1 for key in ("revenue", "operating_income", "cash_and_equivalents", "total_debt", "diluted_shares")}},
            adversarial_validation=validation,
        )

    def test_legacy_review_is_validated_for_scoring_instead_of_raw_penalty(self):
        with_validation = self._confidence(dict(self.LEGACY))
        without = self._confidence({"verdict": "mostly_supported", "material_challenges": []})
        self.assertEqual(with_validation["adversarial_validation_source"], "computed_in_confidence_scoring")
        self.assertEqual(with_validation["adversarial_validation"]["blocking_high_count"], 0)
        score_with = with_validation["category_assessment"]["model_uncertainty"]["score"]
        score_without = without["category_assessment"]["model_uncertainty"]["score"]
        self.assertEqual(score_with, score_without)

    def test_one_validation_object_feeds_both_scoring_and_eligibility(self):
        validation = orch._deterministic_adversarial_validation(dict(self.LEGACY), evidence_by_id={}, assumptions=None, actuals=None, economic_validation={})
        self.assertEqual(validation["schema"], "adversarial_review_validation_v1")
        embedded = {"validation": validation}
        confidence = self._confidence({**self.LEGACY, **embedded})
        self.assertIs(confidence["adversarial_validation"], validation)
        eligibility = self._eligibility(dict(self.LEGACY), validation=validation)
        self.assertIs(eligibility["adversarial_validation"], validation)
        self.assertEqual(eligibility["basis"]["adversarial_validation_source"], "provided")
        self.assertEqual(eligibility["basis"]["blocking_high_adversarial_challenges"], validation["blocking_high_count"])
        self.assertFalse(any(flag.startswith("adversarial_high_challenges") for flag in eligibility["flags"]))

    def test_eligibility_computes_same_blocking_count_without_precomputed_validation(self):
        direct = validate_adversarial_review(dict(self.LEGACY))
        eligibility = self._eligibility(dict(self.LEGACY))
        self.assertEqual(eligibility["basis"]["blocking_high_adversarial_challenges"], direct["blocking_high_count"])
        self.assertEqual(direct["blocking_high_count"], 0)


if __name__ == "__main__":
    unittest.main()
