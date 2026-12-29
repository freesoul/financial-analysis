# ruff: noqa: E501
# pylint: disable=line-too-long,duplicate-code,unsupported-assignment-operation,unsubscriptable-object
"""Tests for the unified generic research integration, financial extraction, economic validation and reporting."""

from __future__ import annotations

import unittest
from datetime import UTC, datetime
from pathlib import Path

from invest.analysis.dependencies import _deterministic_method_e_fallback
from invest.analysis.economic_validation import validate_economic_forecast
from invest.analysis.eligibility import assess_eligibility
from invest.analysis.financials import _extract_6k_row, _extract_cover_share_info, _sec_interim_ttm
from invest.analysis.orchestrator import _compute_claim_bounds
from invest.analysis.reporting import render_company_report, shared_factor_reuse_summary

ROOT = Path(__file__).resolve().parents[1] if (Path(__file__).resolve().parents[1] / "src" / "invest").is_dir() else Path(__file__).resolve().parents[2]


class _FakeSec:
    """Minimal SEC client stub returning a filing document."""

    def __init__(self, text: str):
        self.text = text

    def fetch_filing_document(self, *_args, **_kwargs):
        """Return encoded document and a response timestamp stub."""
        return self.text.encode("utf-8"), type("Response", (), {"retrieved_at": "2026-12-22T00:00:00Z"})()


class FilingCoverAndInterimTests(unittest.TestCase):
    """Tests for SEC cover share/ADS extraction and interim/TTM bridge."""

    def test_cover_share_table_and_ads_ratio_extraction(self):
        text = (
            "<html><body>As of October 29, 2026, the registrant's shares of common stock outstanding were as follows. "
            "Class Shares outstanding Class A common stock 1,724,473,215 Class B-1 common stock 2,180,148 "
            "Class B-2 common stock 486,669 Class B-3 common stock 60,589,871 Class C common stock 9,080,220 "
            "Each ADS represents one ordinary share.</body></html>"
        )
        result = _extract_cover_share_info(_FakeSec(text), "1403161", {"accession": "acc", "primary_document": "doc.htm", "form": "10-K"})
        self.assertAlmostEqual(result["shares_m"], 1796.81, places=2)
        self.assertEqual(result["ads_ratio"], 1.0)
        self.assertIn("cover", result["shares_source"])

    def test_sec_interim_ttm_annual_plus_ytd_bridge(self):
        def rec(value, start, end, filed, form="10-Q", accn="a"):
            return {"val": value, "start": start, "end": end, "filed": filed, "form": form, "unit": "USD", "accn": accn}

        facts = {
            "facts": {
                "us-gaap": {
                    "RevenueFromContractWithCustomerExcludingAssessedTax": {
                        "units": {
                            "USD": [
                                rec(100e9, "2025-01-01", "2025-12-31", "2026-02-01", form="10-K"),
                                rec(80e9, "2026-01-01", "2026-09-30", "2026-10-30", accn="cur"),
                                rec(70e9, "2025-01-01", "2025-09-30", "2025-10-30", accn="prior"),
                            ]
                        }
                    },
                    "OperatingIncomeLoss": {
                        "units": {
                            "USD": [
                                rec(20e9, "2025-01-01", "2025-12-31", "2026-02-01", form="10-K"),
                                rec(18e9, "2026-01-01", "2026-09-30", "2026-10-30", accn="cur"),
                                rec(14e9, "2025-01-01", "2025-09-30", "2025-10-30", accn="prior"),
                            ]
                        }
                    },
                }
            }
        }
        actuals = {"revenue": 100_000.0, "operating_income": 20_000.0, "net_income": 15_000.0}
        interim = _sec_interim_ttm(facts, actuals, "2025-12-31", datetime(2026, 12, 22, tzinfo=UTC), "USD")
        self.assertTrue(interim["available"])
        self.assertAlmostEqual(interim["ttm"]["revenue_m"], 110_000.0, places=1)
        self.assertAlmostEqual(interim["ttm"]["operating_income_m"], 24_000.0, places=1)
        self.assertTrue(interim["ttm_supersedes_annual"])


class BetaAndSixKTests(unittest.TestCase):
    """Tests for short-window beta shrinkage and 6-K income statement parsing."""

    def test_asml_like_6k_row_mapping(self):
        text = "Three months ended Nine months ended Sep 28, Sep 27, Sep 28, Sep 27, 2025 2026 2025 2026 Net system sales 5,553.8 8,373.2 16,890.3 21,217.3 Total net sales 7,516.0 11,662.0 22,949.2 29,755.4 Total cost of sales"
        row = _extract_6k_row(text, [r"Total net sales", r"(?<!Adjusted )(?<!Total )Net sales"])
        self.assertIsNotNone(row)
        self.assertAlmostEqual(row["current_q"], 11662.0)
        self.assertAlmostEqual(row["prior_q"], 7516.0)
        self.assertAlmostEqual(row["current_ytd"], 29755.4)
        self.assertAlmostEqual(row["prior_ytd"], 22949.2)

    def test_nvo_like_6k_row_skips_invalid_adjustment_table(self):
        text = (
            "9M 2026 PROFIT AND LOSS DKK million Reported 340B provision reversal Major impairments Adjusted Growth in DKK Growth at CER "
            "Net sales 254,506 (26,760) 227,746 0 0% 0% "
            "APPENDIX 1: CONDENSED INCOME STATEMENT DKK million Q3 2026 Q3 2025 9M 2026 9M 2025 "
            "Net sales 79,195 74,976 254,506 229,920 Cost of goods sold (18,237) (17,904) (48,935) (43,640) "
            "Operating profit 23,011 23,682 109,690 95,922"
        )
        row = _extract_6k_row(text, [r"(?<!Adjusted )(?<!Total )Net sales"])
        self.assertIsNotNone(row)
        self.assertAlmostEqual(row["current_q"], 79195.0)
        self.assertAlmostEqual(row["prior_q"], 74976.0)
        self.assertAlmostEqual(row["current_ytd"], 254506.0)
        self.assertAlmostEqual(row["prior_ytd"], 229920.0)


class DependencyFallbackTests(unittest.TestCase):
    """Tests for labelled deterministic method-E ranges from qualitative exposures."""

    def test_qualitative_expense_exposure_produces_assumption_only_operating_profit_sensitivity(self):
        nodes = [
            {"node_id": "test.operating_expense", "unit": "USD_m", "financial_line": "operating_expense", "baseline_value": 1000.0},
            {"node_id": "test.operating_profit", "unit": "USD_m", "financial_line": "operating_profit", "baseline_value": 200.0},
        ]
        payload = {
            "dependencies": [
                {
                    "dependency_id": "fuel",
                    "estimation_method": "F_qualitative_only",
                    "effect_node": "test.operating_expense",
                    "existing_factor_id": "jet_fuel_crack_spread",
                    "cause_factor_key": {"subject": "jet fuel", "metric": "price"},
                    "factor_name": "jet fuel",
                    "direction": "positive",
                    "mechanism": "Higher jet fuel prices increase fuel expense.",
                    "evidence_ids": ["E1"],
                }
            ]
        }
        result = _deterministic_method_e_fallback(payload, nodes, {"E1": {"text": "Fuel prices affect operating expenses."}}, "test")
        self.assertEqual(len(result), 1)
        edge = result[0]
        self.assertEqual(edge["effect_node"], "test.operating_profit")
        self.assertEqual(edge["direction"], -1)
        self.assertEqual(edge["direction_status"], "negative")
        self.assertEqual(edge["estimation_method"], "E_explicit_assumption_range")
        self.assertTrue(edge["inputs"][1]["assumption"])
        self.assertIn("Deterministic method-E fallback", edge["inputs"][1]["reason"])
        self.assertEqual(edge["evidence_ids"], ["E1"])


class EligibilityTests(unittest.TestCase):
    """Tests for explicit capability and portfolio eligibility gates."""

    def _inputs(self, **overrides):
        base = {
            "evidence_count": 20,
            "research": {"business_model": {"classification": "software"}, "financial_position": {"facts": {"revenue": 100.0}}},
            "financial_data_quality": {
                "annual_filing": {"form": "10-K"},
                "interim_reconciliation": {"available": True, "source": "SEC companyfacts 10-Q bridge"},
                "annual_reconciliation": {"warnings": []},
            },
            "valuation": {"base_value_per_share": 100.0, "methods": [{"template_id": "consolidated_fcff_dcf"}]},
            "claims_bounds": {"point_estimate_refused": False, "claim_bounds_material": False},
            "economic_validation": {"revisions": []},
            "adversarial": {"material_challenges": []},
            "peers": {"baskets": {"core": {"adequate": True}}},
            "confidence": {"category_assessment": {"model_uncertainty": {"label": "medium"}, "financial_data_quality": {"label": "medium"}, "company_business_risk": {"label": "medium"}}},
            "stability": {"material_instability_detected": False, "primary_comparison": {"within_observed_range": True}},
            "provenance": {
                "actuals": {
                    "revenue": 100.0,
                    "operating_income": 20.0,
                    "cash_and_equivalents": 10.0,
                    "total_debt": 5.0,
                    "diluted_shares": 10.0,
                    "claim_statuses": {"cash_and_equivalents": "verified", "total_debt": "verified", "diluted_shares": "verified"},
                },
                "claims": {"bridge_conditional": False},
                "short_window_beta": False,
                "fx_ads_low_confidence": False,
                "newer_interim_filed": False,
            },
        }
        base.update(overrides)
        return base

    def _bounded_bounds(self, *, unresolved=None, bound=0.0, material=False, **overrides):
        unresolved = list(unresolved or ["minority_interest", "preferred_stock"])
        claim_records = []
        asset_records = []
        for item in unresolved:
            record = {
                "item": item,
                "bound": float(bound),
                "basis": "peer explicit zero bound",
                "method": "peer_explicit_zero_bound",
                "role": "asset" if item in {"short_term_investments", "nonoperating_assets"} else "claim",
                "currency": "USD",
                "unit": "USD_m",
            }
            (asset_records if record["role"] == "asset" else claim_records).append(record)
        total_claim = sum(record["bound"] for record in claim_records)
        total_asset = sum(record["bound"] for record in asset_records)
        base_equity = 10000.0
        shares = 100.0
        bounds = {
            "unresolved_items": unresolved,
            "claim_bounds": claim_records,
            "asset_bounds": asset_records,
            "unbounded_items": [],
            "total_claim_bound": total_claim,
            "total_asset_bound": total_asset,
            "base_equity_value": base_equity,
            "low_equity_value": base_equity - total_claim,
            "high_equity_value": base_equity + total_asset,
            "low_value_per_share": (base_equity - total_claim) / shares,
            "high_value_per_share": (base_equity + total_asset) / shares,
            "shares": shares,
            "shares_evidence": True,
            "currency": "USD",
            "unit": "USD_m",
            "scale": "millions",
            "materiality_assessed": True,
            "materiality_threshold": 0.15,
            "materiality_basis": "total absolute claim bound vs 15% of base equity value",
            "claim_bounds_material": bool(material),
            "point_estimate_refused": False,
            "refusal_reasons": [],
            "method": "bounded_optional_claims",
        }
        bounds.update(overrides)
        return bounds

    def _bounded_valuation(self):
        return {
            "base_value_per_share": 100.0,
            "methods": [{"template_id": "consolidated_fcff_dcf"}],
            "valuation_currency": "USD",
            "unit": "USD_m",
        }

    def test_robust_company_can_be_eligible_without_external_consensus(self):
        result = assess_eligibility(**self._inputs())
        self.assertTrue(result["research_available"])
        self.assertTrue(result["financially_reconciled"])
        self.assertTrue(result["valuation_available"])
        self.assertFalse(result["conditional_valuation"])
        self.assertTrue(result["eligible_for_portfolio_risk_analysis"])
        self.assertTrue(result["eligible_for_valuation_driven_allocation"])
        self.assertFalse(result["manual_review_required"])
        self.assertFalse(result["basis"]["external_analyst_consensus_required"])

    def test_conditional_or_unstable_company_requires_manual_review(self):
        inputs = self._inputs(
            claims_bounds={"point_estimate_refused": False, "claim_bounds_material": True},
            provenance={**self._inputs()["provenance"], "claims": {"bridge_conditional": True}, "short_window_beta": True},
            stability={"material_instability_detected": True, "primary_comparison": {"within_observed_range": False}},
        )
        result = assess_eligibility(**inputs)
        self.assertTrue(result["conditional_valuation"])
        self.assertTrue(result["eligible_for_portfolio_risk_analysis"])
        self.assertFalse(result["eligible_for_valuation_driven_allocation"])
        self.assertTrue(result["manual_review_required"])
        self.assertIn("short_window_fallback_beta", result["flags"])
        self.assertIn("primary_outside_stability_range", result["flags"])

    def _bounded_inputs(self, *, bounds=None, provenance_claims=None):
        base_inputs = self._inputs()
        return self._inputs(
            valuation=self._bounded_valuation(),
            claims_bounds=bounds if bounds is not None else self._bounded_bounds(),
            provenance={**base_inputs["provenance"], "claims": provenance_claims or {"bridge_conditional": True}},
        )

    def test_bounded_immaterial_optional_claims_are_publishable_with_manual_review_flag(self):
        inputs = self._bounded_inputs()
        result = assess_eligibility(**inputs)
        self.assertFalse(result["conditional_valuation"])
        self.assertTrue(result["bounded_claim_uncertainty"])
        self.assertTrue(result["point_estimate_publishable"])
        self.assertIn("bounded_optional_claim_uncertainty", result["flags"])
        # Publication is separated from investment eligibility: bounded optional-claim uncertainty
        # still requires manual review and does not permit valuation-driven allocation.
        self.assertTrue(result["manual_review_required"])
        self.assertFalse(result["eligible_for_valuation_driven_allocation"])
        self.assertTrue(result["eligible_for_portfolio_risk_analysis"])
        details = result["bounded_claim_uncertainty_details"]
        self.assertEqual(details["unresolved_items"], ["minority_interest", "preferred_stock"])
        self.assertFalse(details["claim_bounds_material"])
        self.assertFalse(details["unbounded"])
        self.assertTrue(result["claim_bounds_validation"]["valid"])
        self.assertEqual(result["claim_bounds_validation"]["blockers"], [])

    def test_bounded_but_material_claims_remain_conditional_and_unpublishable(self):
        bounds = self._bounded_bounds(
            unresolved=["minority_interest"],
            bound=2000.0,  # 20% of base equity -> material
            material=True,
            total_claim_bound=2000.0,
            total_asset_bound=0.0,
            low_equity_value=8000.0,
            high_equity_value=10000.0,
            low_value_per_share=80.0,
            high_value_per_share=100.0,
        )
        result = assess_eligibility(**self._bounded_inputs(bounds=bounds))
        self.assertTrue(result["conditional_valuation"])
        self.assertFalse(result["bounded_claim_uncertainty"])
        self.assertFalse(result["point_estimate_publishable"])
        self.assertIn("conditional_claim_bridge", result["flags"])
        self.assertIn("material_claim_bound", result["claim_bounds_validation"]["blockers"])

    def test_unbounded_or_refused_claims_cannot_be_treated_as_bounded_immaterial(self):
        bounds = self._bounded_bounds(
            unresolved=["minority_interest"],
            claim_bounds=[],
            asset_bounds=[],
            unbounded_items=[{"item": "minority_interest", "bound": None}],
            total_claim_bound=0.0,
            point_estimate_refused=True,
        )
        result = assess_eligibility(**self._bounded_inputs(bounds=bounds))
        self.assertTrue(result["conditional_valuation"])
        self.assertFalse(result["bounded_claim_uncertainty"])
        self.assertFalse(result["point_estimate_publishable"])
        self.assertFalse(result["eligible_for_portfolio_risk_analysis"])
        self.assertIn("unbounded_claims_present", result["claim_bounds_validation"]["blockers"])

    def test_incomplete_bounds_and_missing_materiality_never_imply_publishable(self):
        incomplete = self._bounded_bounds()
        incomplete["claim_bounds"] = incomplete["claim_bounds"][:1]
        result = assess_eligibility(**self._bounded_inputs(bounds=incomplete))
        self.assertTrue(result["conditional_valuation"])
        self.assertFalse(result["point_estimate_publishable"])
        self.assertIn("applicable_bounds_incomplete", result["claim_bounds_validation"]["blockers"])
        self.assertTrue(any(blocker.startswith("missing_bounds:") for blocker in result["claim_bounds_validation"]["blockers"]))

        legacy_like = self._bounded_bounds()
        for key in ("materiality_assessed", "materiality_threshold", "materiality_basis", "claim_bounds_material", "currency", "unit", "scale", "shares"):
            legacy_like.pop(key, None)
        for record in legacy_like["claim_bounds"]:
            record.pop("currency", None)
            record.pop("unit", None)
        result = assess_eligibility(**self._bounded_inputs(bounds=legacy_like))
        self.assertTrue(result["conditional_valuation"])
        self.assertFalse(result["point_estimate_publishable"])
        self.assertIn("materiality_assessed_missing", result["claim_bounds_validation"]["blockers"])
        self.assertIn("claim_bounds_material_missing_or_non_boolean", result["claim_bounds_validation"]["blockers"])
        self.assertIn("bounds_currency_missing", result["claim_bounds_validation"]["blockers"])
        self.assertIn("bounds_unit_missing", result["claim_bounds_validation"]["blockers"])
        self.assertIn("bounds_scale_not_millions", result["claim_bounds_validation"]["blockers"])

    def test_malformed_bounds_identity_scale_and_currency_are_rejected(self):
        # invalid claim identity
        invalid_identity = self._bounded_bounds(unresolved=["made_up_claim"])
        result = assess_eligibility(**self._bounded_inputs(bounds=invalid_identity))
        self.assertFalse(result["bounded_claim_uncertainty"])
        self.assertTrue(any(b.startswith("invalid_or_required_claim_identity") for b in result["claim_bounds_validation"]["blockers"]))

        # non-finite bound
        non_finite = self._bounded_bounds()
        non_finite["claim_bounds"][0]["bound"] = float("nan")
        result = assess_eligibility(**self._bounded_inputs(bounds=non_finite))
        self.assertFalse(result["bounded_claim_uncertainty"])
        self.assertTrue(any("non_finite_or_negative_bound" in b for b in result["claim_bounds_validation"]["blockers"]))

        # negative bound
        negative = self._bounded_bounds(unresolved=["minority_interest"], bound=-1.0)
        result = assess_eligibility(**self._bounded_inputs(bounds=negative))
        self.assertFalse(result["bounded_claim_uncertainty"])

        # unordered equity/per-share range
        unordered = self._bounded_bounds(low_equity_value=12000.0, low_value_per_share=120.0)
        result = assess_eligibility(**self._bounded_inputs(bounds=unordered))
        self.assertFalse(result["bounded_claim_uncertainty"])
        self.assertTrue(any("bounds_not_correctly_ordered" in b for b in result["claim_bounds_validation"]["blockers"]))

        # currency mismatch
        currency = self._bounded_bounds(currency="EUR")
        result = assess_eligibility(**self._bounded_inputs(bounds=currency))
        self.assertFalse(result["bounded_claim_uncertainty"])
        self.assertTrue(any("bounds_currency_mismatch" in b for b in result["claim_bounds_validation"]["blockers"]))

        # unit/scale mismatch
        scale = self._bounded_bounds(unit="USD_bn", scale="billions")
        result = assess_eligibility(**self._bounded_inputs(bounds=scale))
        self.assertFalse(result["bounded_claim_uncertainty"])
        self.assertIn("bounds_scale_not_millions", result["claim_bounds_validation"]["blockers"])
        self.assertTrue(any("bounds_unit_mismatch" in b for b in result["claim_bounds_validation"]["blockers"]))

        # unresolved required claim cannot be bounded as optional
        required = self._bounded_bounds(unresolved=["total_debt"])
        result = assess_eligibility(**self._bounded_inputs(bounds=required))
        self.assertFalse(result["bounded_claim_uncertainty"])
        self.assertTrue(any("invalid_or_required_claim_identity" in b for b in result["claim_bounds_validation"]["blockers"]))

        # explicit unresolved required claim status also blocks
        inputs = self._bounded_inputs()
        inputs["provenance"]["actuals"]["claim_statuses"]["total_debt"] = "missing_unresolved"
        result = assess_eligibility(**inputs)
        self.assertFalse(result["bounded_claim_uncertainty"])
        self.assertTrue(any(b.startswith("unresolved_required_claims") for b in result["claim_bounds_validation"]["blockers"]))


class EconomicValidationTests(unittest.TestCase):
    """Tests for economic challenge and mechanism-justification behavior."""

    def _payload(self, *, with_mechanism: bool):
        history = [
            {"period_end": "2022-12-31", "metrics": {"revenue": 800.0, "operating_income": 160.0, "capex": 40.0, "depreciation_amortization": 32.0, "receivables": 80.0, "inventory": 20.0, "payables": 84.0}},
            {"period_end": "2023-12-31", "metrics": {"revenue": 900.0, "operating_income": 180.0, "capex": 45.0, "depreciation_amortization": 36.0, "receivables": 90.0, "inventory": 20.0, "payables": 92.0}},
            {"period_end": "2024-12-31", "metrics": {"revenue": 1000.0, "operating_income": 200.0, "capex": 50.0, "depreciation_amortization": 40.0, "receivables": 100.0, "inventory": 22.0, "payables": 102.0}},
        ]
        profile = {
            "actuals": {
                "revenue": 1000.0,
                "operating_income": 200.0,
                "cash_tax_rate": 0.21,
                "depreciation_amortization": 40.0,
                "capex": 50.0,
                "stockholders_equity": 500.0,
                "total_debt": 100.0,
                "cash_and_equivalents": 50.0,
            }
        }
        mechanism = "Capacity expansion and disclosed backlog support share gains with pricing offsetting input inflation." if with_mechanism else ""
        assumptions = [
            {
                "assumption_id": "g",
                "metric": "revenue_growth",
                "values": [0.45] * 5,
                "provenance": "independent_forecast",
                "rationale": "Strong demand outlook based on backlog and capacity additions described in management commentary.",
                "mechanism": mechanism,
                "evidence_ids": ["E1"],
            },
            {
                "assumption_id": "m",
                "metric": "ebit_margin",
                "values": [0.45] * 5,
                "provenance": "independent_forecast",
                "rationale": "Margin expansion from operating leverage and product mix shift toward higher-value offerings.",
                "mechanism": mechanism,
                "evidence_ids": ["E1"],
            },
            {"assumption_id": "t", "metric": "cash_tax_rate", "values": [0.21] * 5, "provenance": "derived_calculation", "rationale": "tax", "mechanism": "tax", "evidence_ids": []},
            {"assumption_id": "d", "metric": "dep_amort_pct_revenue", "values": [0.04] * 5, "provenance": "derived_calculation", "rationale": "da", "mechanism": "da", "evidence_ids": []},
            {"assumption_id": "c", "metric": "capex_pct_revenue", "values": [0.05] * 5, "provenance": "derived_calculation", "rationale": "capex", "mechanism": "capex", "evidence_ids": []},
            {"assumption_id": "n", "metric": "nwc_pct_incremental_revenue", "values": [0.02] * 5, "provenance": "independent_forecast", "rationale": "nwc", "mechanism": "nwc", "evidence_ids": []},
        ]
        evidence = [{"evidence_id": "E1", "kind": "filing_excerpt", "text": "Backlog grew and capacity utilization remained high; management discussed pricing and market share."}]
        return profile, history, assumptions, evidence

    def test_unexplained_material_departure_is_replaced_by_historical_anchor(self):
        profile, history, assumptions, evidence = self._payload(with_mechanism=False)
        result = validate_economic_forecast(
            profile=profile, assumptions=assumptions, ai_validation={}, history=history, peers={"peer_metrics": {}}, evidence=evidence, conditions={}, dependencies={}, horizon=5
        )
        revisions = {row["metric"]: row for row in result["revisions"]}
        self.assertIn("revenue_growth", revisions)
        self.assertIn("ebit_margin", revisions)
        self.assertEqual(revisions["revenue_growth"]["action"], "replaced_with_historical_anchor")
        accepted = {row["metric"]: row for row in result["accepted_assumptions"]}
        self.assertAlmostEqual(accepted["revenue_growth"]["values"][0], 0.118, places=2)  # ~11.8% historical CAGR
        self.assertAlmostEqual(accepted["ebit_margin"]["values"][0], 0.20, places=2)

    def test_mechanism_supported_material_departure_is_retained_and_flagged(self):
        profile, history, assumptions, evidence = self._payload(with_mechanism=True)
        result = validate_economic_forecast(
            profile=profile, assumptions=assumptions, ai_validation={}, history=history, peers={"peer_metrics": {}}, evidence=evidence, conditions={}, dependencies={}, horizon=5
        )
        self.assertEqual(result["revisions"], [])
        accepted = {row["metric"]: row for row in result["accepted_assumptions"]}
        self.assertEqual(accepted["revenue_growth"]["economic_validation_flag"], "justified_with_mechanism")
        self.assertEqual(accepted["ebit_margin"]["economic_validation_flag"], "justified_with_mechanism")
        self.assertGreaterEqual(len(result["material_departures"]), 2)
        # The rebuild must run against the full evidence registry (no spurious unknown-evidence failure).
        rebuild = [c for c in result.get("forecast_checks", []) if c.get("name") == "forecast_rebuild"]
        self.assertEqual(rebuild, [], f"forecast rebuild should validate against supplied evidence, got {rebuild}")
        roic = [c for c in result.get("forecast_checks", []) if c.get("name") == "implied_incremental_roic"]
        self.assertEqual(len(roic), 1, "implied incremental ROIC check should run after a successful rebuild")


class ClaimBoundsAndReportingTests(unittest.TestCase):
    """Tests for bounded claim ranges and complete report rendering."""

    def test_claim_bounds_use_peer_evidence_or_refuse_when_unbounded(self):
        profile = {"claims": {"unresolved_claims": ["preferred_stock", "lease_claim"]}, "actuals": {"revenue": 1000.0}, "shares": 100.0, "reporting_to_valuation_rate": 1.0}
        peers = {
            "peer_metrics": {"P1": {"included": True, "revenue_m": 1000.0, "preferred_m": 10.0, "leases_m": 20.0}, "P2": {"included": True, "revenue_m": 2000.0, "preferred_m": 40.0, "leases_m": 60.0}}
        }
        valuation = {"base_equity_value": 10000.0, "base_value_per_share": 100.0}
        result = _compute_claim_bounds(profile, peers, {}, valuation)
        # Peer-derived percentiles are statistical estimates only: they never establish publishable bounds.
        self.assertTrue(result["point_estimate_refused"])
        self.assertEqual(result["total_claim_bound"], 0.0)
        self.assertIn("unbounded_claim:preferred_stock", result["refusal_reasons"])
        sensitivity = result["peer_estimate_sensitivity"]
        self.assertFalse(sensitivity["publishable_bound"])
        self.assertEqual(sensitivity["status"], "conditional_sensitivity_only")
        # preferred max 2% * 1000 * 1.25 = 25; leases max 3% * 1000 * 1.25 = 37.5
        self.assertAlmostEqual(sensitivity["total_claim_estimate"], 62.5, places=4)
        self.assertAlmostEqual(sensitivity["low_value_per_share"], 99.375, places=3)
        # Independent issuer-specific corroboration can establish a bound.
        corroborated = {
            **profile,
            "claims": {
                **profile["claims"],
                "claim_evidence": {
                    "preferred_stock": {"status": "explicitly_zero", "basis": "issuer balance sheet discloses no preferred stock"},
                    "lease_claim": {"evidence_class": "evidence_grounded_contractual_bound", "upper_bound_m": 12.0, "basis": "lease contract schedule"},
                },
            },
        }
        bounded = _compute_claim_bounds(corroborated, peers, {}, valuation)
        self.assertFalse(bounded["point_estimate_refused"])
        self.assertAlmostEqual(bounded["total_claim_bound"], 12.0, places=4)
        methods = {row["item"]: row["method"] for row in bounded["claim_bounds"]}
        self.assertEqual(methods["preferred_stock"], "issuer_explicit_zero_bound")
        self.assertEqual(methods["lease_claim"], "issuer_contractual_bound")
        unbounded = _compute_claim_bounds(profile, {"peer_metrics": {}}, {}, valuation)
        self.assertTrue(unbounded["point_estimate_refused"])
        self.assertIn("unbounded_claim:preferred_stock", unbounded["refusal_reasons"])


class StabilityAndReuseTests(unittest.TestCase):
    """Tests for dispersion statistics and explicit cross-company shared-factor reuse verification."""

    def test_shared_factor_reuse_summary_flags_common_factors(self):
        results = [
            {
                "ticker": "AAA",
                "dependencies": {
                    "coverage": {"factor_reuse_ids": ["f1", "f2"], "quantitative_factor_reuse_ids": ["f1"]},
                    "shared_factor_keys": [{"factor_id": "f1"}, {"factor_id": "f2"}],
                    "scenario_results": {"baseline": {"factor_paths": [{"factor_id": "f1"}]}},
                },
            },
            {
                "ticker": "BBB",
                "dependencies": {
                    "coverage": {"factor_reuse_ids": ["f1"], "quantitative_factor_reuse_ids": ["f1"]},
                    "shared_factor_keys": [{"factor_id": "f1"}, {"factor_id": "f2"}],
                    "scenario_results": {"baseline": {"factor_paths": [{"factor_id": "f1"}]}},
                },
            },
        ]
        summary = shared_factor_reuse_summary(results)
        self.assertEqual(summary["companies_analyzed"], ["AAA", "BBB"])
        self.assertEqual(summary["common_shared_registry_factor_count"], 2)
        self.assertEqual(summary["common_scenario_factor_ids"], ["f1"])
        self.assertEqual(summary["quantitative_edges_reused_across_multiple_companies"], {"f1": ["AAA", "BBB"]})


class GenericAnalysisSourceTests(unittest.TestCase):
    """Tests guaranteeing production analysis modules are ticker-agnostic."""

    def test_production_pipeline_modules_have_no_ticker_specific_business_logic(self):
        for path in sorted((ROOT / "src" / "invest" / "analysis").glob("*.py")):
            source = path.read_text(encoding="utf-8").lower()
            for ticker in ("nvda", "nflx", "asml", "nvo", "adbe", "ko", "ferrari", "microsoft", "tsmc", "jpmorgan", "vici", "caterpillar", "xom", "delta"):
                self.assertNotIn(f'"{ticker}"', source, f"{path.name} contains ticker literal {ticker}")
                self.assertNotIn(f"'{ticker}'", source, f"{path.name} contains ticker literal {ticker}")
        # The REIT/valuation path must also carry no single-name FFO assumption.
        engine = (ROOT / "src" / "invest" / "valuation" / "engine.py").read_text(encoding="utf-8")
        self.assertNotIn("VICI", engine)
        self.assertNotIn("1.238", engine)


if __name__ == "__main__":
    unittest.main()


class ValuationRangeSensitivityTests(unittest.TestCase):
    """The reported valuation range must reconcile with WACC/terminal sensitivity outcomes (7.2G #16)."""

    def test_sensitivity_grid_values_extracted(self):
        from invest.analysis.orchestrator import _sensitivity_grid_values

        sensitivity = {
            "wacc_terminal_growth": {
                "cells": [
                    {"row_value": 0.11, "cells": [{"value": 45.6, "error": None}, {"value": None, "error": "x"}]},
                    {"row_value": 0.12, "cells": [{"value": 36.7, "error": None}, {"value": 41.3, "error": None}]},
                ]
            }
        }
        values = _sensitivity_grid_values(sensitivity)
        self.assertEqual(sorted(values), [36.7, 41.3, 45.6])  # errored/None cells excluded
        self.assertEqual(_sensitivity_grid_values(None), [])
        self.assertEqual(_sensitivity_grid_values({"x": {}}), [])


class BusinessRiskCoverageTests(unittest.TestCase):
    """Insufficient red-flag coverage must never read as low business risk (7.2G #15)."""

    def _args(self, assessed_fraction, coverage_label_overall="partially_assessed"):
        from invest.analysis.reliability import _confidence_and_uncertainty

        return _confidence_and_uncertainty(
            profile={"actuals": {}},
            financial_package={"financial_data_quality": {}},
            research={"financial_position": {"metrics": {}}},
            peers={"baskets": {"a": {"adequate": True}}},
            dependencies={"coverage": {"quantitative_edges": 2}},
            valuation={},
            economic_validation={},
            adversarial={},
            claims_bounds={},
            stability=None,
            market={"sector": "Communication Services"},
            redflag_consequences={
                "coverage": {"assessed_fraction": assessed_fraction, "overall": coverage_label_overall},
                "reduced_confidence_causes": [],
                "critical_causes": [],
            },
        )

    def test_low_coverage_caps_business_risk_and_blocks_low_label(self):
        result = self._args(0.31)
        br = result["category_assessment"]["company_business_risk"]
        self.assertLessEqual(br["score"], 60.0)
        self.assertNotEqual(br["label"], "low")
        self.assertEqual(br["risk_coverage"], "insufficient_evidence")
        # Contrast: full coverage allows the low label again.
        full = self._args(0.9, "fully_assessed")["category_assessment"]["company_business_risk"]
        self.assertEqual(full["label"], "low")
        self.assertEqual(full["risk_coverage"], "assessed")


class ClaimBoundsMissingNotZeroTests(unittest.TestCase):
    """A peer that does not report a claim must not produce a zero bound (7.2G #14)."""

    def test_missing_peer_field_is_unbounded_not_zero(self):
        from invest.analysis.reliability import _compute_claim_bounds

        profile = {"claims": {"unresolved_claims": ["minority_interest"]}, "actuals": {"revenue": 1000.0}, "reporting_to_valuation_rate": 1.0}
        peers = {"peer_metrics": {"P1": {"included": True, "revenue_m": 500.0}, "P2": {"included": True, "revenue_m": 700.0}}}
        result = _compute_claim_bounds(profile, peers, {}, {})
        unbounded = {row["item"]: row for row in result["unbounded_items"]}
        self.assertIn("minority_interest", unbounded)
        self.assertIsNone(unbounded["minority_interest"]["bound"])
        self.assertTrue(result["point_estimate_refused"])

    def test_explicit_peer_zero_is_not_subject_zero_bound(self):
        from invest.analysis.reliability import _compute_claim_bounds

        profile = {"claims": {"unresolved_claims": ["minority_interest"]}, "actuals": {"revenue": 1000.0}, "reporting_to_valuation_rate": 1.0}
        peers = {"peer_metrics": {"P1": {"included": True, "revenue_m": 500.0, "minority_m": 0.0}, "P2": {"included": True, "revenue_m": 700.0, "minority_m": 0.0}}}
        result = _compute_claim_bounds(profile, peers, {}, {})
        # Peer explicit zeros do not establish a zero bound for the subject company.
        self.assertTrue(result["point_estimate_refused"])
        unbounded = {row["item"]: row for row in result["unbounded_items"]}
        self.assertIsNone(unbounded["minority_interest"]["bound"])
        estimate = result["peer_estimate_sensitivity"]["estimates"][0]
        self.assertTrue(estimate["all_reporting_peers_explicit_zero"])
        self.assertEqual(estimate["explicit_zero_peers"], ["P1", "P2"])
        self.assertEqual(estimate["evidence_class"], "statistical_peer_estimate")
        self.assertFalse(result["peer_estimate_sensitivity"]["publishable_bound"])
        # Only issuer-specific corroboration can produce a zero bound.
        corroborated = {
            **profile,
            "claims": {"unresolved_claims": ["minority_interest"], "claim_evidence": {"minority_interest": {"status": "explicitly_zero", "basis": "issuer statements: no non-controlling interests"}}},
        }
        bounded = _compute_claim_bounds(corroborated, peers, {}, {})
        record = {row["item"]: row for row in bounded["claim_bounds"]}["minority_interest"]
        self.assertEqual(record["bound"], 0.0)
        self.assertEqual(record["method"], "issuer_explicit_zero_bound")
        self.assertEqual(record["evidence_class"], "explicit_issuer_disclosed_zero")

    def test_zero_p75_with_positive_peer_observation_is_not_all_zero(self):
        from invest.analysis.reliability import _compute_claim_bounds

        profile = {"claims": {"unresolved_claims": ["minority_interest"]}, "actuals": {"revenue": 1000.0}, "reporting_to_valuation_rate": 1.0}
        peers = {
            "peer_metrics": {
                "P1": {"included": True, "revenue_m": 1000.0, "minority_m": 0.0},
                "P2": {"included": True, "revenue_m": 1000.0, "minority_m": 0.0},
                "P3": {"included": True, "revenue_m": 1000.0, "minority_m": 0.0},
                "P4": {"included": True, "revenue_m": 1000.0, "minority_m": 0.0},
                "P5": {"included": True, "revenue_m": 1000.0, "minority_m": 0.0},
                "P6": {"included": True, "revenue_m": 1000.0, "minority_m": 80.0},
            }
        }
        result = _compute_claim_bounds(profile, peers, {}, {})
        estimate = result["peer_estimate_sensitivity"]["estimates"][0]
        self.assertEqual(estimate["percentile_75_ratio"], 0.0)
        self.assertFalse(estimate["all_reporting_peers_explicit_zero"])
        self.assertEqual(estimate["nonzero_peers"], ["P6"])
        self.assertIn("zero percentile does not establish", estimate["note"])
        # Missing peer values remain distinct from explicit zeros.
        peers_missing = {
            "peer_metrics": {
                "P1": {"included": True, "revenue_m": 1000.0, "minority_m": 0.0},
                "P2": {"included": True, "revenue_m": 1000.0},
            }
        }
        missing_result = _compute_claim_bounds(profile, peers_missing, {}, {})
        missing_estimate = missing_result["peer_estimate_sensitivity"]["estimates"][0]
        self.assertEqual(missing_estimate["peer_count"], 1)
        self.assertEqual(missing_estimate["missing_peers"], ["P2"])
        self.assertTrue(missing_estimate["all_reporting_peers_explicit_zero"])
        self.assertIn("missing is not zero", missing_estimate["note"])


class FinancialFreshnessTests(unittest.TestCase):
    """A newer earnings release than the numeric anchor must be detected and disclosed (7.2G #6)."""

    def test_newer_earnings_release_flags_stale_anchor(self):
        from invest.analysis.financials import _financial_freshness

        subs = [
            {"form": "8-K", "filing_date": "2026-12-09", "items": "2.02,9.01", "accession": "a", "document": "d"},
            {"form": "10-Q", "filing_date": "2026-09-22", "items": "", "accession": "b", "document": "e"},
        ]
        result = _financial_freshness("ttm_income_from_sec_10q_bridge", "2025-11-28", {"ttm": {"period_end": "2026-08-28"}}, subs, None)
        self.assertEqual(result["status"], "newer_earnings_release_not_fully_incorporated")
        self.assertTrue(result["anchor_may_understate_most_recent_period"])
        self.assertEqual(result["latest_earnings_release"]["filing_date"], "2026-12-09")
        # Contrast: a structured interim filed after the release is current.
        subs2 = [
            {"form": "8-K", "filing_date": "2026-09-10", "items": "2.02", "accession": "a", "document": "d"},
            {"form": "10-Q", "filing_date": "2026-09-22", "items": "", "accession": "b", "document": "e"},
        ]
        current = _financial_freshness("ttm_income_from_sec_10q_bridge", "2025-11-28", {"ttm": {"period_end": "2026-08-28"}}, subs2, None)
        self.assertEqual(current["status"], "current_within_anchor")
        self.assertFalse(current["anchor_may_understate_most_recent_period"])


class ReportPresentationTests(unittest.TestCase):
    """Report must present readable prose, not raw dicts/tuples, and show status (7.2G #18)."""

    def _minimal_result(self):
        return {
            "ticker": "TEST",
            "as_of": "2026-01-01T00:00:00Z",
            "research_depth": "standard",
            "horizon_years": 5,
            "analysis_status": {"status": "complete", "label": "Complete", "reason": "price and bounded valuation"},
            "financial_data_quality": {"reporting_currency": "USD", "financial_freshness": {"status": "current_within_anchor", "anchor_period_end": "2025-12-31"}},
            "redflag_consequences": {"coverage": {"assessed_fraction": 0.62}},
            "identity": {"name": "Test Co", "ticker": "TEST"},
            "profile": {"valuation_currency": "USD"},
            "market": {"price": 100.0},
            "research": {
                "business_model": {"classification": "media and content business", "tags": ["media"]},
                "sector_and_cycle": {"sector": "Communication Services", "summary": "Steady sector growth", "shared_conditions": {"region": "united states"}},
                "financial_position": {"facts": {"revenue": 1000.0}, "metrics": {"operating_margin": 0.2}},
            },
            "peers": {"baskets": {}, "peer_metrics": {}},
            "dependencies": {"coverage": {}, "dependencies": []},
            "valuation_model": {"valuation_range": {"low": 90.0, "high": 120.0}, "cost_of_capital": {}, "valuation_reliability": {}},
            "valuation": {"base_upside_downside_pct": 10.0},
            "base_value_per_share_published": 110.0,
            "adversarial_review": {},
            "claims_bounds": {},
            "confidence": {},
            "eligibility": {},
            "isolated_factor_valuations": {},
            "dependency_value_impacts": {},
            "dependency_summary": {},
        }

    def test_report_has_status_and_no_raw_dict_dumps(self):

        md = render_company_report(self._minimal_result())
        self.assertIn("Analysis status:", md)
        self.assertIn("Complete", md)
        # No raw python dict/tuple literals of internal structures in prose.
        self.assertNotIn("shared_conditions", md)
        self.assertNotIn("edge contributions", md)
        # Real analysis content present.
        self.assertIn("media and content business", md)


class GuidanceRoutingTests(unittest.TestCase):
    """Material guidance evidence must reach the roles even in a large corpus (7.2G #4/#5)."""

    def test_guidance_survives_first_n_cutoff(self):
        from invest.analysis.research import _select_role_evidence

        # 40 high-priority long filing excerpts crowd out everything under a naive first-N cutoff.
        filler = [{"evidence_id": f"F{i}", "kind": "filing_excerpt", "text": "risk factor disclosure " * 200} for i in range(40)]
        guidance = {"evidence_id": "GUIDE1", "kind": "filing_excerpt", "text": "For FY2027 we target approximately $11 billion in operating cash flow and expect record revenue."}
        selected = _select_role_evidence([*filler, guidance])
        self.assertIn("GUIDE1", {r["evidence_id"] for r in selected})
