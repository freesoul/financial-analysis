# pylint: disable=line-too-long,too-many-lines
"""Milestone 7.4 WP6/WP2 tests: coverage funnel, root causes, capability separation,
portfolio identity contract and analysis/cache compatibility contract.

All fixtures are synthetic deterministic dicts; no absolute real balances are used.
"""

from __future__ import annotations

import copy
import unittest

from invest.portfolio.contracts import (
    CORE_ANALYSIS_BLOCKS,
    analyze_cache_compatibility,
    build_portfolio_identity_contract,
    validate_analysis_contract,
)
from invest.portfolio.coverage import (
    DENOMINATOR_KEYS,
    FUNNEL_STAGES,
    ROOT_CAUSE_CATEGORIES,
    coverage_report,
    expected_return_distribution,
)
from invest.portfolio.security_assessment import market_baseline_assessment


def make_full(issuer_id="FULL", value=600.0, *, price=100.0):
    return {
        "issuer_id": issuer_id,
        "ticker": issuer_id,
        "issuer_name": f"{issuer_id} Co",
        "sector": "Technology",
        "asset_class": "equity",
        "research_eligible": True,
        "economic_classification": {"sector": "Technology", "asset_class": "equity"},
        "historical_market_data_coverage": {"state": "available"},
        "peer_availability": ["PEER1"],
        "components": {
            "financial_performance": {"state": "available", "metrics": {"roic": 0.2}},
            "management_integrity": {"state": "available"},
            "guidance_credibility": {"state": "available"},
            "competitive_position": {"state": "available", "classification": "Tech"},
            "economic_exposure": {"state": "available", "quantitative_edges": 3, "qualitative_edges": 1},
            "capital_allocation": {"state": "available"},
            "red_flags": {"state": "available", "coverage_overall": "fully_assessed", "purchase_eligibility": "eligible", "highest_severity": "none"},
            "intrinsic_valuation": {"state": "available", "base_value_per_share": 120.0},
            "listing_price": {"state": "available", "price": price},
        },
        "eligibility": {
            "valuation_available": True,
            "point_estimate_publishable": True,
            "eligible_for_valuation_driven_allocation": True,
            "manual_review_required": False,
        },
        "expected_return_bounded": {"available": True, "company_specific": True, "expected_return": 0.08, "basis": "dcf_roll_forward_company_valuation"},
        "listings": [
            {
                "listing_id": f"listing_{issuer_id.lower()}",
                "symbol": issuer_id,
                "exchange": "NASDAQ",
                "currency": "USD",
                "market_price": price,
                "market_value_base": value,
            }
        ],
    }


def make_baseline(issuer_id="BASE", value=400.0):
    return market_baseline_assessment(
        {"issuer_id": issuer_id, "ticker": issuer_id},
        [{"symbol": issuer_id, "market_value_base": value, "market_price": 50.0}],
        baseline_return=0.05,
        base_currency="EUR",
        reason="no current company analysis",
    )


def make_base(*, nav=1000.0, holdings=None, investable_value=None):
    holdings = holdings or {}
    return {
        "nav": nav,
        "holdings": holdings,
        "investable_value": investable_value if investable_value is not None else nav,
        "investable_asset_ids": sorted(holdings),
        "positions": [],
    }


FULL_PERMS = {
    "actions": {
        "valuation_driven_optimization": {"permission": "permitted"},
        "increase_existing_position": {"permission": "permitted"},
    }
}


def row_for(report, issuer_id):
    return next(row for row in report["per_issuer_funnel"] if row["issuer_id"] == issuer_id)


def primary_for(report, category):
    return next(row for row in report["root_causes"] if row["category"] == category)


DENOMS = {
    "total_accounting_nav": 2000.0,
    "investable_nav": 1500.0,
    "research_eligible_nav": 1000.0,
    "operating_company_equity_nav": 1000.0,
    "security_optimization_universe": 1000.0,
    "relevant_asset_class_nav": {"equity": 1000.0},
}


def withhold(a, *, claims=None):
    a = copy.deepcopy(a)
    intrinsic = {"state": "unavailable", "reason": "diagnostic_valuation_only_not_publishable", "diagnostic_value_per_share": 110.0, "publication_status": "withheld_authoritative_point_estimate"}
    if claims is not None:
        intrinsic["unresolved_claims"] = claims
    a["components"]["intrinsic_valuation"] = intrinsic
    a["eligibility"] = {"valuation_available": False, "point_estimate_publishable": False, "eligible_for_valuation_driven_allocation": False, "manual_review_required": True}
    a["expected_return_bounded"] = {"available": False, "company_specific": False, "expected_return": None, "reason": "no_credible_valuation", "basis": "refused"}
    return a


class CoverageFunnelTests(unittest.TestCase):
    def test_legacy_keys_preserved_and_funnel_added(self):
        report = coverage_report([make_full(), make_baseline()], base=make_base(), permissions_by_issuer={"FULL": FULL_PERMS})
        for key in (
            "issuers_assessed",
            "total_nav",
            "eligible_nav",
            "capabilities",
            "company_specific_expected_return",
            "baseline_or_missing_expected_return",
            "note",
        ):
            self.assertIn(key, report)
        self.assertEqual(report["issuers_assessed"], 2)
        self.assertEqual(report["capabilities"]["independent_valuation"]["issuers"], 1)
        self.assertEqual(report["company_specific_expected_return"]["issuers"], 1)
        self.assertEqual(report["baseline_or_missing_expected_return"]["issuers"], 1)
        # New WP6 keys coexist without disturbing the legacy table.
        self.assertIn("coverage_funnel", report)
        self.assertIn("per_issuer_funnel", report)
        self.assertIn("per_instrument_funnel", report)
        self.assertIn("root_causes", report)
        self.assertIn("capability_readiness", report)
        self.assertEqual(set(report["coverage_funnel"]["stages"]), set(FUNNEL_STAGES))

    def test_full_issuer_funnel_all_covered(self):
        report = coverage_report([make_full()], base=make_base(), permissions_by_issuer={"FULL": FULL_PERMS}, denominators=DENOMS)
        row = row_for(report, "FULL")
        for stage in FUNNEL_STAGES:
            if stage == "remaining_limitations":
                continue
            self.assertEqual(row["stages"][stage], "available", stage)
        self.assertFalse(row["unresolved"])
        self.assertIsNone(row["primary_root_cause"])
        self.assertTrue(row["company_specific_expected_return"])
        self.assertFalse(row["baseline_only_expected_return"])
        self.assertTrue(row["publishable_valuation"])

    def test_baseline_is_not_company_research_and_not_100pct(self):
        report = coverage_report(
            [make_full(), make_baseline()],
            base=make_base(nav=1000.0),
            permissions_by_issuer={"FULL": FULL_PERMS},
            denominators=DENOMS,
        )
        base_row = row_for(report, "BASE")
        self.assertEqual(base_row["stages"]["research_availability"], "unavailable")
        self.assertEqual(base_row["stages"]["expected_return_availability"], "baseline_only")
        self.assertEqual(base_row["stages"]["publishable_valuation"], "unavailable")
        self.assertFalse(base_row["company_specific_research"])
        self.assertFalse(base_row["company_specific_expected_return"])
        self.assertTrue(base_row["baseline_only_expected_return"])
        # Research coverage is the company-researched NAV only (600/1000 research-eligible), not 100%.
        research_stage = report["coverage_funnel"]["stages"]["research_availability"]
        self.assertEqual(research_stage["issuers"], 1)
        self.assertAlmostEqual(research_stage["by_denominator"]["research_eligible_nav"]["nav_fraction"], 0.6)
        self.assertAlmostEqual(research_stage["by_denominator"]["total_accounting_nav"]["nav_fraction"], 0.3)

    def test_financial_coverage_is_not_valuation_coverage(self):
        report = coverage_report([withhold(make_full("FINV"))], base=make_base())
        row = row_for(report, "FINV")
        self.assertEqual(row["stages"]["financial_statement_availability"], "available")
        self.assertEqual(row["stages"]["publishable_valuation"], "unavailable")
        self.assertTrue(row["diagnostic_only_valuation"])
        self.assertFalse(row["publishable_valuation"])

    def test_valuation_coverage_is_not_allocation_eligibility(self):
        a = make_full("VALLOC")
        perms = {
            "VALLOC": {
                "actions": {
                    "valuation_driven_optimization": {"permission": "blocked", "reason": "manual review required"},
                    "increase_existing_position": {"permission": "requires_manual_review", "reason": "manual review required"},
                }
            }
        }
        report = coverage_report([a], base=make_base(), permissions_by_issuer=perms)
        row = row_for(report, "VALLOC")
        self.assertEqual(row["stages"]["publishable_valuation"], "available")
        self.assertEqual(row["stages"]["expected_return_availability"], "available")
        self.assertEqual(row["stages"]["allocation_eligibility"], "unavailable")
        self.assertEqual(row["stages"]["purchase_eligibility"], "unavailable")
        self.assertTrue(row["unresolved"])

    def test_allocation_and_purchase_gated_when_valuation_withheld(self):
        # Even a surfaced eligible purchase/allocation flag cannot count when not publishable.
        a = withhold(make_full("GATED"))
        a["components"]["red_flags"] = {"state": "available", "coverage_overall": "fully_assessed", "purchase_eligibility": "eligible", "highest_severity": "none"}
        report = coverage_report([a], base=make_base())
        row = row_for(report, "GATED")
        self.assertEqual(row["stages"]["allocation_eligibility"], "unavailable")
        self.assertEqual(row["stages"]["purchase_eligibility"], "unavailable")

    def test_unknown_stages_are_explicit_not_covered(self):
        sparse = {"issuer_id": "SPARSE", "ticker": "SPARSE", "components": {}, "listings": [{"symbol": "SPARSE", "market_value_base": 100.0}]}
        report = coverage_report([sparse], base=make_base())
        row = row_for(report, "SPARSE")
        for stage in ("historical_market_data_coverage", "peer_availability", "red_flag_evidence_coverage", "guidance_availability", "management_evidence", "dependency_coverage"):
            self.assertEqual(row["stages"][stage], "unknown", stage)
            self.assertEqual(row["stage_details"][stage]["evidence"], "not_surfaced", stage)
        stage = report["coverage_funnel"]["stages"]["historical_market_data_coverage"]
        self.assertEqual(stage["issuers"], 0)
        self.assertIsNone(stage["by_denominator"]["research_eligible_nav"]["nav_fraction"])

    def test_quantified_dependencies_distinct_from_dependency_coverage(self):
        a = make_full("QUAL")
        a["components"]["economic_exposure"] = {"state": "available", "quantitative_edges": 0, "qualitative_edges": 4}
        report = coverage_report([a], base=make_base(), permissions_by_issuer={"QUAL": FULL_PERMS})
        row = row_for(report, "QUAL")
        self.assertEqual(row["stages"]["dependency_coverage"], "available")
        self.assertEqual(row["stages"]["quantified_dependencies"], "unavailable")

    def test_denominators_distinct_and_preserved(self):
        report = coverage_report(
            [make_full(), make_baseline()],
            base=make_base(nav=2000.0),
            permissions_by_issuer={"FULL": FULL_PERMS},
            denominators=DENOMS,
        )
        self.assertEqual(set(report["denominator_navs"]), set(DENOMINATOR_KEYS))
        self.assertEqual(report["denominator_navs"]["total_accounting_nav"], 2000.0)
        self.assertEqual(report["denominator_navs"]["research_eligible_nav"], 1000.0)
        self.assertEqual(report["denominators"]["relevant_asset_class_nav"]["by_asset_class"], {"equity": 1000.0})
        publishable = report["coverage_funnel"]["stages"]["publishable_valuation"]
        self.assertAlmostEqual(publishable["by_denominator"]["total_accounting_nav"]["nav_fraction"], 0.3, places=4)
        self.assertAlmostEqual(publishable["by_denominator"]["research_eligible_nav"]["nav_fraction"], 0.6, places=4)
        self.assertAlmostEqual(publishable["by_denominator"]["operating_company_equity_nav"]["nav_fraction"], 0.6, places=4)
        self.assertAlmostEqual(publishable["by_denominator"]["security_optimization_universe"]["nav_fraction"], 0.6, places=4)

    def test_denominator_not_surfaced_is_none_not_zero_or_one(self):
        report = coverage_report([make_full()], base=make_base())
        # No explicit research-eligible denominator supplied and no per-issuer flag source beyond the
        # assessment flag itself is not used as a base-derived total here: base has no holdings.
        self.assertIsNone(report["denominator_navs"]["relevant_asset_class_nav"])
        self.assertIsNone(report["coverage_funnel"]["stages"]["research_availability"]["by_denominator"]["relevant_asset_class_nav"]["nav_fraction"])

    def test_per_instrument_listings_preserved_price_listing_specific(self):
        a = make_full("MULTI", value=0.0)
        a["listings"] = [
            {"listing_id": "xetra_multi_eur", "symbol": "MULTI", "exchange": "XETRA", "currency": "EUR", "market_price": 100.0, "market_value_base": 300.0},
            {"listing_id": "nasdaq_multi_usd", "symbol": "MULTI", "exchange": "NASDAQ", "currency": "USD", "market_price": None, "market_value_base": 200.0},
        ]
        report = coverage_report([a], base=make_base(), permissions_by_issuer={"MULTI": FULL_PERMS})
        instruments = report["per_instrument_funnel"]
        self.assertEqual(len(instruments), 2)
        self.assertEqual({row["listing_id"] for row in instruments}, {"xetra_multi_eur", "nasdaq_multi_usd"})
        unpriced = next(row for row in instruments if row["listing_id"] == "nasdaq_multi_usd")
        self.assertEqual(unpriced["stages"]["market_price_availability"], "unavailable")
        self.assertEqual(unpriced["price_scope"], "listing_specific_never_transferred_between_listings")
        priced = next(row for row in instruments if row["listing_id"] == "xetra_multi_eur")
        self.assertEqual(priced["stages"]["market_price_availability"], "available")

    def test_expected_return_distribution_unchanged_shape(self):
        dist = expected_return_distribution([make_full(), make_baseline()])
        self.assertEqual(dist["company_specific_total"]["count"], 1)
        self.assertEqual(dist["market_baseline_assumption"]["count"], 1)


class RootCauseTests(unittest.TestCase):
    def _report(self, assessments, perms=None, denoms=None):
        return coverage_report(
            assessments,
            base=make_base(nav=1000.0),
            permissions_by_issuer=perms or {},
            denominators=denoms or {"total_accounting_nav": 1000.0, "research_eligible_nav": 1000.0, "operating_company_equity_nav": 1000.0},
        )

    def test_primary_root_cause_no_double_counting(self):
        filing = make_full("FILE", value=250.0)
        filing["components"]["financial_performance"] = {"state": "unavailable", "reason": "missing filing: no financial statements acquired"}
        filing = withhold(filing)
        filing["components"]["financial_performance"] = {"state": "unavailable", "reason": "missing filing: no financial statements acquired"}
        base_a = make_baseline("BASE", value=250.0)
        report = self._report([filing, base_a, make_full("OK", value=500.0)], perms={"OK": FULL_PERMS})
        unresolved = report["unresolved_holdings"]
        self.assertEqual(len(unresolved), 2)
        primary_total = sum(row["issuers"] for row in report["root_causes"])
        self.assertEqual(primary_total, len(unresolved))
        self.assertEqual(row_for(report, "FILE")["primary_root_cause"], "missing_filing")
        self.assertIn("missing_financial_observation", row_for(report, "FILE")["root_cause_candidates"])
        # A baseline-only holding has no company research: the surfaced reason maps to the
        # explicit missing_company_research category, not to a fabricated filing/observation cause.
        self.assertEqual(row_for(report, "BASE")["primary_root_cause"], "missing_company_research")
        filing_row = primary_for(report, "missing_filing")
        self.assertAlmostEqual(filing_row["nav_fraction"], 0.25, places=4)
        self.assertEqual(filing_row["impact"]["publishable_valuation"]["issuers"], 1)
        self.assertEqual(filing_row["impact"]["expected_return"]["issuers"], 1)
        self.assertEqual(filing_row["impact"]["allocation_eligibility"]["issuers"], 1)
        self.assertEqual(filing_row["impact"]["purchase_eligibility"]["issuers"], 1)
        # Secondary capability-gap table may double-count and is labelled as such.
        secondary = report["missing_coverage_root_causes"]["capability_gaps"]
        self.assertGreaterEqual(sum(row["issuers"] for row in secondary), primary_total)

    def test_provider_and_budget_only_when_evidenced(self):
        provider = withhold(make_full("PROV"))
        provider["components"]["financial_performance"] = {"state": "unavailable", "reason": "provider rate limit 429 from external provider"}
        budget = withhold(make_full("BUDGET"))
        budget["reason"] = "research budget exhausted"
        stale = withhold(make_full("STALE"))
        stale["components"]["listing_price"] = {"state": "unavailable", "reason": "stale price data"}
        stale["listings"] = [{"listing_id": "stale_l", "symbol": "STALE", "market_price": None, "market_value_base": 100.0}]
        report = self._report([provider, budget, stale])
        self.assertEqual(row_for(report, "PROV")["primary_root_cause"], "unavailable_external_provider")
        self.assertEqual(row_for(report, "BUDGET")["primary_root_cause"], "research_budget")
        self.assertEqual(row_for(report, "STALE")["primary_root_cause"], "stale_data")

    def test_ambiguous_unresolved_claims_validation_and_specialized(self):
        ambiguous = withhold(make_full("AMB"))
        ambiguous["economic_classification"] = {"sector": "Unknown", "asset_class": "equity", "ambiguous": True}
        claims = withhold(make_full("CLAIMS"), claims=["net_debt_claim"])
        econ = withhold(make_full("ECON"))
        econ["forecast"] = {"economic_validation": {"material_validation_failures": ["implied_incremental_roic_extreme"]}}
        bank = withhold(make_full("BANK"))
        bank["components"]["intrinsic_valuation"] = {"state": "unavailable", "reason": "unsupported specialized methodology for bank archetype pending specialized assumption acquisition"}
        bank["expected_return_bounded"] = {"available": False, "company_specific": False, "expected_return": None, "reason": "unsupported_specialized_methodology"}
        report = self._report([ambiguous, claims, econ, bank])
        self.assertEqual(row_for(report, "AMB")["primary_root_cause"], "ambiguous_economic_classification")
        self.assertEqual(row_for(report, "CLAIMS")["primary_root_cause"], "unresolved_claims")
        self.assertEqual(row_for(report, "ECON")["primary_root_cause"], "economic_validation_failure")
        self.assertEqual(row_for(report, "BANK")["primary_root_cause"], "unsupported_specialized_methodology")

    def test_material_red_flags_primary_only_when_otherwise_publishable(self):
        a = make_full("RED")
        a["components"]["red_flags"] = {"state": "available", "coverage_overall": "fully_assessed", "purchase_eligibility": "blocked", "highest_severity": "critical"}
        perms = {
            "RED": {
                "actions": {
                    "valuation_driven_optimization": {"permission": "blocked", "reason": "critical red flag blocks purchase"},
                    "increase_existing_position": {"permission": "blocked", "reason": "critical red flag blocks purchase"},
                }
            }
        }
        report = self._report([a], perms=perms)
        row = row_for(report, "RED")
        self.assertEqual(row["stages"]["publishable_valuation"], "available")
        self.assertEqual(row["primary_root_cause"], "material_red_flags")
        self.assertTrue(row["critical_red_flags"])

    def test_missing_issuer_and_instrument_identity(self):
        no_issuer = make_full("XYZ")
        no_issuer["issuer_id"] = None
        no_instrument = {"issuer_id": None, "components": {}, "expected_return_bounded": {"available": False, "company_specific": False}}
        report = self._report([no_issuer, no_instrument])
        rows = report["per_issuer_funnel"]
        self.assertEqual(rows[0]["primary_root_cause"], "missing_issuer_mapping")
        self.assertTrue(rows[0]["unresolved"])
        self.assertEqual(rows[0]["stages"]["allocation_eligibility"], "unavailable")
        self.assertEqual(rows[1]["primary_root_cause"], "missing_instrument_identity")

    def test_insufficient_management_evidence(self):
        a = make_full("MGMT")
        a["components"]["management_integrity"] = {"state": "unavailable", "reason": "no management evidence acquired"}
        a["components"]["guidance_credibility"] = {"state": "unavailable", "reason": "no management evidence acquired"}
        a["eligibility"] = {"valuation_available": True, "point_estimate_publishable": True, "eligible_for_valuation_driven_allocation": False, "manual_review_required": True}
        report = self._report([a])
        row = row_for(report, "MGMT")
        self.assertEqual(row["stages"]["management_evidence"], "unavailable")
        self.assertEqual(row["primary_root_cause"], "insufficient_management_evidence")

    def test_all_root_cause_categories_present_in_table(self):
        report = self._report([make_full()])
        self.assertEqual({row["category"] for row in report["root_causes"]}, set(ROOT_CAUSE_CATEGORIES) | {"unspecified_missing_coverage"})


class CapabilityReadinessTests(unittest.TestCase):
    def test_capabilities_separated_baseline_price_only(self):
        report = coverage_report([make_baseline()], base=make_base())
        readiness = report["capability_readiness"]
        self.assertEqual(
            set(readiness),
            {
                "accounting",
                "historical_performance",
                "market_risk",
                "covariance_based_analysis",
                "strategic_asset_allocation",
                "fundamental_scenario_analysis",
                "security_level_optimization",
                "valuation_driven_optimization",
                "transaction_implementation_simulation",
                "manual_review_only_analysis",
            },
        )
        # Accounting/price-based capabilities survive missing fundamental research...
        self.assertEqual(readiness["accounting"]["status"], "eligible")
        self.assertEqual(readiness["market_risk"]["status"], "conditional")
        self.assertEqual(readiness["security_level_optimization"]["status"], "conditional")
        # ...while valuation-driven capability is ineligible (baseline != company research).
        self.assertEqual(readiness["valuation_driven_optimization"]["status"], "ineligible")
        self.assertFalse(readiness["valuation_driven_optimization"]["eligible"])
        self.assertEqual(readiness["manual_review_only_analysis"]["status"], "eligible")
        self.assertEqual(readiness["fundamental_scenario_analysis"]["status"], "ineligible")

    def test_capabilities_full_issuer(self):
        report = coverage_report([make_full()], base=make_base(), permissions_by_issuer={"FULL": FULL_PERMS})
        readiness = report["capability_readiness"]
        for key in (
            "accounting",
            "historical_performance",
            "market_risk",
            "covariance_based_analysis",
            "strategic_asset_allocation",
            "fundamental_scenario_analysis",
            "security_level_optimization",
            "valuation_driven_optimization",
            "transaction_implementation_simulation",
        ):
            self.assertEqual(readiness[key]["status"], "eligible", key)
        self.assertEqual(readiness["manual_review_only_analysis"]["status"], "conditional")
        self.assertEqual(report["readiness_statuses"]["valuation_driven_optimization"], "eligible")

    def test_market_risk_not_blocked_by_missing_fundamentals(self):
        a = make_full("PRICEONLY")
        a["components"]["financial_performance"] = {"state": "unavailable", "reason": "missing filing"}
        a = withhold(a)
        report = coverage_report([a], base=make_base())
        readiness = report["capability_readiness"]
        self.assertNotEqual(readiness["market_risk"]["status"], "ineligible")
        self.assertEqual(readiness["valuation_driven_optimization"]["status"], "ineligible")


class IdentityContractTests(unittest.TestCase):
    def test_distinctions_preserved_and_issuer_aggregated_once(self):
        positions = [
            {
                "issuer_id": "sap",
                "issuer_name": "SAP SE",
                "instrument_id": "sap_ordinary",
                "listing_id": "xetra_sap_eur",
                "symbol": "SAP",
                "exchange": "XETRA",
                "currency": "EUR",
                "reporting_currency": "EUR",
                "economic_currency_exposure": "USD",
                "domicile": "DE",
                "operating_geography": "global",
                "share_class": "ordinary",
                "market_price": 200.0,
                "market_value_base": 1000.0,
                "broker": "ibkr",
                "account_id": "A1",
                "lot_id": "lot_sap_1",
                "research_reference": "research_sap",
            },
            {
                "issuer_id": "sap",
                "issuer_name": "SAP SE",
                "instrument_id": "sap_adr",
                "listing_id": "nyse_sap_usd",
                "symbol": "SAP",
                "exchange": "NYSE",
                "currency": "USD",
                "reporting_currency": "EUR",
                "economic_currency_exposure": "USD",
                "domicile": "DE",
                "operating_geography": "global",
                "share_class": "ADR",
                "adr_ratio": 0.5,
                "market_price": 110.0,
                "market_value_base": 500.0,
                "broker": "etoro",
                "account_id": "A2",
                "lot_id": "lot_sap_2",
                "research_reference": "research_sap",
            },
        ]
        contract = build_portfolio_identity_contract(positions, base_currency="EUR")
        self.assertEqual(contract["base_currency"], "EUR")
        exposures = contract["issuer_exposures"]
        self.assertEqual(len(exposures), 1)
        self.assertAlmostEqual(exposures[0]["total_value_base"], 1500.0)
        self.assertEqual(set(exposures[0]["listing_ids"]), {"xetra_sap_eur", "nyse_sap_usd"})
        codes = {issue["code"] for issue in contract["issues"]}
        self.assertIn("cross_listing_double_counting_risk", codes)
        self.assertIn("multiple_account_same_issuer", codes)
        self.assertIn("duplicate_issuer_research_reference", codes)
        # Currency distinctions are not merged.
        ordinary, adr = contract["positions"]
        self.assertEqual(ordinary["trading_currency"], "EUR")
        self.assertEqual(ordinary["economic_currency_exposure"], "USD")
        self.assertEqual(ordinary["portfolio_base_currency"], "EUR")
        self.assertEqual(ordinary["domicile"], "DE")
        self.assertEqual(adr["reporting_currency"], "EUR")
        self.assertEqual(adr["trading_currency"], "USD")
        self.assertAlmostEqual(adr["adr_ads_ratio"], 0.5)
        self.assertEqual(contract["price_transfer"]["allowed_between_listings"], False)
        self.assertTrue(contract["research_reuse"]["sap"]["reusable_across_listings"])
        self.assertFalse(contract["research_reuse"]["sap"]["price_transferable_between_listings"])

    def test_missing_price_cross_listing_transfer_blocked(self):
        positions = [
            {"issuer_id": "acme", "instrument_id": "acme_eq", "listing_id": "l1", "symbol": "ACME", "exchange": "XETRA", "currency": "EUR", "market_price": 10.0, "market_value_base": 100.0},
            {"issuer_id": "acme", "instrument_id": "acme_eq", "listing_id": "l2", "symbol": "ACME", "exchange": "NYSE", "currency": "USD", "market_price": None, "market_value_base": 100.0},
        ]
        contract = build_portfolio_identity_contract(positions)
        codes = {issue["code"] for issue in contract["issues"]}
        self.assertIn("missing_price_on_cross_listing_transfer_blocked", codes)
        unpriced = contract["positions"][1]
        self.assertIsNone(unpriced["market_price"])

    def test_adr_ratio_missing_and_duplicate_research_across_issuers(self):
        positions = [
            {
                "issuer_id": "a",
                "instrument_id": "a_adr",
                "listing_id": "la",
                "symbol": "AAA",
                "instrument_type": "ADR",
                "currency": "USD",
                "research_reference": "shared_ref",
                "market_value_base": 100.0,
            },
            {"issuer_id": "b", "instrument_id": "b_eq", "listing_id": "lb", "symbol": "BBB", "currency": "USD", "research_reference": "shared_ref", "market_value_base": 100.0},
        ]
        contract = build_portfolio_identity_contract(positions)
        codes = {issue["code"] for issue in contract["issues"]}
        self.assertIn("missing_adr_ads_ratio", codes)
        self.assertIn("duplicate_research_reference_across_issuers", codes)

    def test_fund_lookthrough_double_counting_and_duplicate_lot(self):
        positions = [
            {"issuer_id": "sap", "instrument_id": "sap_eq", "listing_id": "lsap", "symbol": "SAP", "currency": "EUR", "lot_id": "lot_dup", "market_value_base": 100.0},
            {"issuer_id": "sap", "instrument_id": "sap_eq", "listing_id": "lsap", "symbol": "SAP", "currency": "EUR", "lot_id": "lot_dup", "market_value_base": 100.0},
            {
                "issuer_id": "fund1",
                "instrument_id": "world_etf",
                "listing_id": "letf",
                "symbol": "WORLD",
                "asset_class": "etf",
                "currency": "EUR",
                "market_value_base": 500.0,
                "underlying_holdings": [{"issuer_id": "sap", "ticker": "SAP", "weight": 0.05}],
            },
        ]
        contract = build_portfolio_identity_contract(positions)
        codes = {issue["code"] for issue in contract["issues"]}
        self.assertIn("duplicate_lot_reference", codes)
        self.assertIn("fund_lookthrough_double_counting_risk", codes)
        self.assertIn("fund_lookthrough_exposure_only", codes)

    def test_missing_identities_are_structured_issues(self):
        contract = build_portfolio_identity_contract([{"quantity": 3}, {"symbol": "ONLY", "currency": "EUR"}])
        codes = {issue["code"] for issue in contract["issues"]}
        self.assertIn("missing_instrument_identity", codes)
        self.assertIn("missing_issuer_mapping", codes)
        self.assertEqual(contract["summary"]["positions_count"], 2)


def full_analysis(**overrides):
    doc = {
        "ticker": "TEST",
        "as_of": "2026-01-15T00:00:00Z",
        "identity": {"ticker": "TEST", "isin": "US0000000010", "name": "Test Co", "sector": "Technology"},
        "market": {"price": 100.0, "price_currency": "USD"},
        "financial_package": {"reporting_currency": "USD"},
        "profile": {"sector": "Technology", "industry": "Semiconductors"},
        "valuation": {"base_value_per_share": 120.0},
        "eligibility": {"valuation_available": True, "point_estimate_publishable": True, "eligible_for_valuation_driven_allocation": True, "manual_review_required": False},
        "confidence": {"confidence_label": "medium"},
        "research": {"business_model": {"claims": [1]}},
    }
    doc.update(overrides)
    return doc


def issue_codes(result):
    return [issue["code"] for issue in result["issues"]]


class AnalysisContractTests(unittest.TestCase):
    def test_full_current_analysis_compatible(self):
        result = validate_analysis_contract(full_analysis())
        self.assertTrue(result["compatible"])
        self.assertTrue(result["is_current_fully_validated_analysis"])
        self.assertFalse(result["legacy"])
        self.assertEqual(result["structure"]["core_blocks_present"], list(CORE_ANALYSIS_BLOCKS))
        self.assertEqual(result["errors"] if "errors" in result else result["error_codes"], [])

    def test_legacy_flat_document_incompatible(self):
        result = analyze_cache_compatibility({"ticker": "OLD", "price": 5.0, "base_value_per_share": 6.0, "valuation_available": True})
        self.assertFalse(result["compatible"])
        self.assertTrue(result["legacy"])
        self.assertFalse(result["is_current_fully_validated_analysis"])
        self.assertIn("legacy_unwrapped_document", issue_codes(result))

    def test_incompatible_and_legacy_schema_versions(self):
        future = validate_analysis_contract(full_analysis(schema_version="999"))
        self.assertFalse(future["compatible"])
        self.assertIn("incompatible_schema_version", issue_codes(future))
        legacy = validate_analysis_contract(full_analysis(schema_version="7.0"))
        self.assertFalse(legacy["compatible"])
        self.assertTrue(legacy["legacy"])
        self.assertIn("legacy_schema_version", issue_codes(legacy))
        current = validate_analysis_contract(full_analysis(schema_version="7.4"))
        self.assertTrue(current["compatible"], current["issues"])

    def test_superseded_evidence_incompatible(self):
        result = validate_analysis_contract(full_analysis(superseded=True, superseded_by="newer"))
        self.assertFalse(result["compatible"])
        self.assertTrue(result["superseded"])
        self.assertIn("superseded_evidence", issue_codes(result))

    def test_as_of_match_and_mismatch(self):
        matched = analyze_cache_compatibility(full_analysis(), as_of_dt="2026-01-15")
        self.assertTrue(matched["compatible"])
        self.assertTrue(matched["as_of_compatible"])
        mismatched = analyze_cache_compatibility(full_analysis(), as_of_dt="2026-02-01")
        self.assertFalse(mismatched["compatible"])
        self.assertFalse(mismatched["as_of_compatible"])
        self.assertIn("as_of_mismatch", issue_codes(mismatched))

    def test_missing_core_blocks_and_incomplete_classification(self):
        doc = full_analysis()
        del doc["identity"]
        del doc["financial_package"]
        result = validate_analysis_contract(doc)
        self.assertFalse(result["compatible"])
        self.assertIn("identity", result["structure"]["core_blocks_missing"])
        self.assertEqual(result["missing_fields"], result["structure"]["core_blocks_missing"])
        incomplete = validate_analysis_contract(full_analysis(profile={"sector": "Unknown"}, financial_package={}))
        self.assertIn("incomplete_classification", issue_codes(incomplete))

    def test_conditional_and_publication_invariants(self):
        doc = full_analysis()
        doc["eligibility"] = {"valuation_available": True, "point_estimate_publishable": False, "eligible_for_valuation_driven_allocation": True, "conditional_valuation": True}
        doc["publication"] = {"authoritative_valuation_fields_withheld": True}
        doc["base_value_per_share_published"] = 120.0
        result = validate_analysis_contract(doc)
        self.assertIn("conditional_calculation", issue_codes(result))
        self.assertIn("eligibility_invariant_violation", issue_codes(result))
        self.assertIn("diagnostic_valuation_leakage", issue_codes(result))
        self.assertFalse(result["compatible"])
        self.assertFalse(result["publishable_valuation"])

    def test_wrapped_cache_envelope_current_and_legacy(self):
        current = analyze_cache_compatibility({"analysis": full_analysis(), "schema_version": "7.4", "as_of": "2026-01-15"}, as_of_dt="2026-01-15")
        self.assertTrue(current["compatible"], current["issues"])
        self.assertTrue(current["structure"]["wrapped"])
        legacy = analyze_cache_compatibility({"analysis": full_analysis(), "schema_version": "7.0"}, as_of_dt="2026-01-15")
        self.assertFalse(legacy["compatible"])
        self.assertTrue(legacy["legacy"])

    def test_non_mapping_document(self):
        result = validate_analysis_contract(None)
        self.assertFalse(result["compatible"])
        self.assertIn("missing_document", issue_codes(result))
        self.assertFalse(result["is_current_fully_validated_analysis"])


if __name__ == "__main__":
    unittest.main()
