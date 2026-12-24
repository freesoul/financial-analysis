"""WP5 behavioral tests: industry classification and industry-specific rule pack."""
# pylint: disable=missing-class-docstring, missing-function-docstring, import-outside-toplevel, unused-argument, redefined-outer-name, use-dict-literal

import unittest

from invest.redflags import CompanyContext, RuleRegistry, build_default_registry, evaluate_rule
from invest.redflags.coverage import RULE_EVIDENCE, assess_rule_coverage
from invest.redflags.industry import INDUSTRY_TAGS, TEMPLATE_IDS, classify_industry
from invest.redflags.rules_accounting import register_accounting_rules
from invest.redflags.rules_business import register_business_rules
from invest.redflags.rules_capital import register_capital_rules
from invest.redflags.rules_governance import register_governance_rules

REG = build_default_registry()
IND_RULE_IDS = sorted(rid for rid in RULE_EVIDENCE if rid.startswith("IND_"))


def _ctx(industry, *, business=None, facts=None, prior_facts=None, metrics=None, capital=None, as_of="2024-12-31"):
    return CompanyContext(
        issuer_id="ACME",
        industry=industry,
        business=business or {},
        facts=facts or {},
        prior_facts=prior_facts or {},
        metrics=metrics or {},
        capital=capital or {},
        as_of=as_of,
        period_end=as_of,
    )


def _rule(rule_id, industry, **kwargs):
    rule = REG.get(rule_id)
    assert rule is not None, rule_id
    return evaluate_rule(rule, _ctx(industry, **kwargs))


class ClassificationTests(unittest.TestCase):
    def test_sic_6021_is_bank(self):
        result = classify_industry({"sic": "6021"})
        self.assertEqual(result["industry"], "bank")
        self.assertEqual(result["template"], TEMPLATE_IDS["bank"])
        self.assertEqual(result["confidence"], "high")
        self.assertIn("sic:6021", result["basis"])
        self.assertFalse(result["unsupported"])

    def test_reit_and_real_estate(self):
        self.assertEqual(classify_industry({"industry": "REIT—Diversified"})["industry"], "reit")
        self.assertEqual(classify_industry({"industry": "Real Estate"})["industry"], "reit")
        self.assertEqual(classify_industry({"industry": "real-estate"})["industry"], "reit")
        self.assertEqual(classify_industry({"sector": "Real Estate"})["industry"], "reit")

    def test_semiconductor(self):
        self.assertEqual(classify_industry({"industry": "Semiconductors"})["industry"], "semiconductors")
        self.assertEqual(classify_industry({"sic": 3674})["industry"], "semiconductors")

    def test_luxury_and_lvmh_like(self):
        self.assertEqual(classify_industry({"industry": "Luxury Goods"})["industry"], "luxury")
        self.assertEqual(classify_industry({"name": "LVMH Moët Hennessy Louis Vuitton SE"})["industry"], "luxury")

    def test_energy(self):
        self.assertEqual(classify_industry({"industry": "Oil & Gas E&P"})["industry"], "energy")
        self.assertEqual(classify_industry({"industry": "Petroleum Refining"})["industry"], "energy")

    def test_pharma(self):
        self.assertEqual(classify_industry({"industry": "Pharmaceuticals"})["industry"], "pharma")
        self.assertEqual(classify_industry({"sic": "2834"})["industry"], "pharma")

    def test_software(self):
        self.assertEqual(classify_industry({"industry": "Software—Application"})["industry"], "software")
        self.assertEqual(classify_industry({"description": "SaaS platform for field service"})["industry"], "software")
        self.assertEqual(classify_industry({"sic": "7372"})["industry"], "software")

    def test_other_industries_map_to_taxonomy(self):
        self.assertEqual(classify_industry({"sic": 6311})["industry"], "insurance")
        self.assertEqual(classify_industry({"industry": "Airlines"})["industry"], "airlines")
        self.assertEqual(classify_industry({"industry": "Utilities—Regulated Electric"})["industry"], "utilities")
        self.assertEqual(classify_industry({"industry": "Packaged Foods"})["industry"], "other")

    def test_gibberish_is_unsupported(self):
        result = classify_industry({"name": "Zzyzx Qworp", "description": "frobnicates widgets"})
        self.assertEqual(result["industry"], "other")
        self.assertTrue(result["unsupported"])
        self.assertEqual(result["confidence"], "low")

    def test_taxonomy_and_templates_cover_contract(self):
        self.assertEqual(
            set(INDUSTRY_TAGS),
            {"software", "semiconductors", "bank", "insurance", "reit", "luxury", "energy", "pharma", "industrials", "retail", "utilities", "airlines", "other"},
        )
        self.assertEqual(set(TEMPLATE_IDS), set(INDUSTRY_TAGS))
        self.assertEqual(len(set(TEMPLATE_IDS.values())), len(TEMPLATE_IDS))

    def test_deterministic_and_sic_takes_priority(self):
        source = {"sic": "6021", "industry": "Software—Application", "name": "Acme"}
        first = classify_industry(source)
        self.assertEqual(first, classify_industry(source))
        self.assertEqual(first["industry"], "bank")


class RegistryTests(unittest.TestCase):
    def test_all_declared_ind_rules_registered(self):
        registered = {rule.rule_id for rule in REG.all() if rule.rule_id.startswith("IND_")}
        self.assertEqual(registered, set(IND_RULE_IDS))
        self.assertEqual(len(IND_RULE_IDS), 23)
        for rule_id in IND_RULE_IDS:
            rule = REG.get(rule_id)
            self.assertEqual(rule.category, "business_and_competitive")
            self.assertIsNotNone(rule.applicable_industries)
            self.assertTrue(rule.applicable_industries <= INDUSTRY_TAGS)

    def test_registry_builds_twice_without_duplicate_ids_and_length_increase(self):
        base = RuleRegistry()
        register_accounting_rules(base)
        register_governance_rules(base)
        register_capital_rules(base)
        register_business_rules(base)
        first = build_default_registry()
        second = build_default_registry()
        self.assertEqual(len(first), len(second))
        self.assertEqual(len(first), len(base) + len(IND_RULE_IDS))

    def test_every_rule_is_not_applicable_outside_its_sector(self):
        for rule_id in IND_RULE_IDS:
            finding = _rule(rule_id, "other")
            self.assertEqual(finding.status.value, "not_applicable", rule_id)

    def test_missing_evidence_is_never_clear(self):
        industries = {rule_id: next(iter(REG.get(rule_id).applicable_industries)) for rule_id in IND_RULE_IDS}
        for rule_id, industry in industries.items():
            finding = _rule(rule_id, industry)
            self.assertEqual(finding.status.value, "unknown", rule_id)
            self.assertEqual(finding.claim_category.value, "missing_evidence", rule_id)

    def test_scope_names_match_coverage_profiles(self):
        fixtures = {
            "IND_SOFTWARE_NRR": ("software", {"software": {"nrr": 1.05}}),
            "IND_SOFTWARE_RPO": ("software", {"software": {"rpo_growth": 0.10}}),
            "IND_SEMI_CUSTOMER_CONCENTRATION": ("semiconductors", {"top_customer_share": 0.10}),
            "IND_BANK_CAPITAL": ("bank", {"bank_capital": {"cet1_ratio": 0.12}}),
            "IND_BANK_ASSET_QUALITY": ("bank", {"bank_asset_quality": {"npl_ratio": 0.01}}),
            "IND_BANK_FUNDING": ("bank", {"bank_funding": {"loan_to_deposit": 0.9}}),
            "IND_REIT_AFFO": ("reit", {"reit_affo": {"affo_ps": 4.0, "dividend_ps": 2.4}}),
            "IND_REIT_OCCUPANCY": ("reit", {"reit_occupancy": {"occupancy": 0.95}}),
            "IND_REIT_LEASES": ("reit", {"reit_leases": {"wale_years": 7.0}}),
            "IND_REIT_REFINANCING": ("reit", {"reit_debt": {"weighted_avg_maturity_years": 4.0}}),
            "IND_LUXURY_PRICING": ("luxury", {"luxury": {"price_increase": 0.05, "volume_growth": 0.02}}),
            "IND_ENERGY_RESERVES": ("energy", {"energy_reserves": {"reserve_life_years": 10.0}}),
            "IND_ENERGY_PRODUCTION_ECONOMICS": ("energy", {"energy_economics": {"realized_price_per_boe": 55.0, "lifting_cost_per_boe": 20.0}}),
            "IND_PHARMA_PATENT_CLIFF": ("pharma", {"patents": [{"drug": "A", "revenue_share": 0.1, "expiry_year": 2035}]}),
            "IND_PHARMA_CONCENTRATION": ("pharma", {"product_concentration": {"top_product_share": 0.2}}),
            "IND_PHARMA_PIPELINE": ("pharma", {"pipeline": {"late_stage_assets": 4}}),
            "IND_PHARMA_REGULATORY": ("pharma", {"regulatory": {"warning_letters": 0}}),
        }
        for rule_id, (industry, business) in fixtures.items():
            scope = RULE_EVIDENCE[rule_id].scopes[0]
            coverage = assess_rule_coverage(REG.get(rule_id), _ctx(industry, business=business))
            self.assertIn(f"scope:{scope}", coverage["present"], rule_id)

    def test_fact_rule_profiles_are_fully_assessed(self):
        fixtures = {
            "IND_SOFTWARE_SBC": dict(facts={"sbc": 8, "revenue": 100}, prior_facts={"sbc": 8, "revenue": 90}),
            "IND_SOFTWARE_CAPDEV": dict(facts={"capex_intangible": 10, "revenue": 100}),
            "IND_SEMI_INVENTORY": dict(facts={"inventory": 100, "revenue": 500}, prior_facts={"inventory": 90, "revenue": 480}),
            "IND_SEMI_CAPEX_DEMAND": dict(facts={"capex": 50, "revenue": 500}, prior_facts={"capex": 45, "revenue": 480}),
            "IND_LUXURY_INVENTORY": dict(facts={"inventory": 100, "revenue": 500}, prior_facts={"inventory": 90, "revenue": 480}),
            "IND_ENERGY_DIVIDEND_COVERAGE": dict(facts={"operating_cash_flow": 100, "capex": 40, "dividends_paid": 30}),
        }
        industries = {
            "IND_SOFTWARE_SBC": "software",
            "IND_SOFTWARE_CAPDEV": "software",
            "IND_SEMI_INVENTORY": "semiconductors",
            "IND_SEMI_CAPEX_DEMAND": "semiconductors",
            "IND_LUXURY_INVENTORY": "luxury",
            "IND_ENERGY_DIVIDEND_COVERAGE": "energy",
        }
        for rule_id, kwargs in fixtures.items():
            coverage = assess_rule_coverage(REG.get(rule_id), _ctx(industries[rule_id], **kwargs))
            self.assertEqual(coverage["state"], "fully_assessed", rule_id)


class SoftwareIndustryTests(unittest.TestCase):
    def test_nrr_flagged_clear_and_calculated(self):
        flagged = _rule("IND_SOFTWARE_NRR", "software", business={"software": {"nrr": 0.95}})
        self.assertEqual(flagged.status.value, "warning")
        self.assertEqual(flagged.calculations["nrr"], 0.95)
        self.assertEqual(flagged.calculations["gap_to_min"], -0.05)
        serious = _rule("IND_SOFTWARE_NRR", "software", business={"software": {"nrr": 0.85}})
        self.assertEqual(serious.status.value, "serious")
        clear = _rule("IND_SOFTWARE_NRR", "software", business={"software": {"nrr": 1.10}})
        self.assertEqual(clear.status.value, "clear")

    def test_rpo_growth_shortfall_vs_revenue(self):
        flagged = _rule("IND_SOFTWARE_RPO", "software", business={"software": {"rpo_growth": 0.02, "revenue_growth": 0.15}})
        self.assertEqual(flagged.status.value, "warning")
        self.assertAlmostEqual(flagged.calculations["rpo_growth"], 0.02)
        clear = _rule("IND_SOFTWARE_RPO", "software", business={"software": {"rpo_growth": 0.12, "revenue_growth": 0.08}})
        self.assertEqual(clear.status.value, "clear")

    def test_sbc_intensity_flagged_and_clear(self):
        flagged = _rule("IND_SOFTWARE_SBC", "software", facts={"sbc": 30, "revenue": 100}, prior_facts={"sbc": 20, "revenue": 100})
        self.assertEqual(flagged.status.value, "serious")
        self.assertEqual(flagged.calculations["sbc_over_revenue"], 0.30)
        self.assertEqual(flagged.calculations["change"], 0.10)
        clear = _rule("IND_SOFTWARE_SBC", "software", facts={"sbc": 8, "revenue": 100}, prior_facts={"sbc": 8, "revenue": 100})
        self.assertEqual(clear.status.value, "clear")
        unknown = _rule("IND_SOFTWARE_SBC", "software", facts={"sbc": 8, "revenue": 100})
        self.assertEqual(unknown.status.value, "unknown")

    def test_capitalised_development_flagged_and_clear(self):
        flagged = _rule("IND_SOFTWARE_CAPDEV", "software", facts={"capex_intangible": 30, "revenue": 100})
        self.assertEqual(flagged.status.value, "serious")
        self.assertEqual(flagged.calculations["capex_intangible_over_revenue"], 0.30)
        clear = _rule("IND_SOFTWARE_CAPDEV", "software", facts={"capex_intangible": 10, "revenue": 100})
        self.assertEqual(clear.status.value, "clear")


class SemiconductorIndustryTests(unittest.TestCase):
    def test_inventory_outgrowing_revenue(self):
        flagged = _rule("IND_SEMI_INVENTORY", "semiconductors", facts={"inventory": 150, "revenue": 500}, prior_facts={"inventory": 100, "revenue": 480})
        self.assertEqual(flagged.status.value, "warning")
        self.assertAlmostEqual(flagged.calculations["inventory_growth"], 0.5)
        self.assertAlmostEqual(flagged.calculations["revenue_growth"], 0.0417)
        self.assertAlmostEqual(flagged.calculations["growth_gap"], 0.4583)
        clear = _rule("IND_SEMI_INVENTORY", "semiconductors", facts={"inventory": 110, "revenue": 550}, prior_facts={"inventory": 100, "revenue": 500})
        self.assertEqual(clear.status.value, "clear")

    def test_customer_concentration_flagged_and_clear(self):
        flagged = _rule("IND_SEMI_CUSTOMER_CONCENTRATION", "semiconductors", business={"top_customer_share": 0.25})
        self.assertEqual(flagged.status.value, "warning")
        self.assertEqual(flagged.calculations["top_customer_share"], 0.25)
        serious = _rule("IND_SEMI_CUSTOMER_CONCENTRATION", "semiconductors", business={"top_customer_share": 0.40})
        self.assertEqual(serious.status.value, "serious")
        clear = _rule("IND_SEMI_CUSTOMER_CONCENTRATION", "semiconductors", business={"top_customer_share": 0.10})
        self.assertEqual(clear.status.value, "clear")
        self.assertEqual(_rule("IND_SEMI_CUSTOMER_CONCENTRATION", "semiconductors").status.value, "unknown")

    def test_capex_ahead_of_demand(self):
        flagged = _rule("IND_SEMI_CAPEX_DEMAND", "semiconductors", facts={"capex": 150, "revenue": 500}, prior_facts={"capex": 100, "revenue": 480})
        self.assertEqual(flagged.status.value, "warning")
        self.assertAlmostEqual(flagged.calculations["capex_growth"], 0.5)
        self.assertAlmostEqual(flagged.calculations["growth_gap"], 0.4583)
        clear = _rule("IND_SEMI_CAPEX_DEMAND", "semiconductors", facts={"capex": 110, "revenue": 550}, prior_facts={"capex": 100, "revenue": 500})
        self.assertEqual(clear.status.value, "clear")


class BankIndustryTests(unittest.TestCase):
    def test_capital_flagged_clear_and_serious(self):
        flagged = _rule("IND_BANK_CAPITAL", "bank", business={"bank_capital": {"cet1_ratio": 0.05, "tier1_ratio": 0.06, "leverage_ratio": 0.025}})
        self.assertEqual(flagged.status.value, "warning")
        self.assertEqual(flagged.calculations["cet1_ratio"], 0.05)
        serious = _rule("IND_BANK_CAPITAL", "bank", business={"bank_capital": {"cet1_ratio": 0.04}})
        self.assertEqual(serious.status.value, "serious")
        clear = _rule("IND_BANK_CAPITAL", "bank", business={"bank_capital": {"cet1_ratio": 0.12, "tier1_ratio": 0.13, "leverage_ratio": 0.055}})
        self.assertEqual(clear.status.value, "clear")
        self.assertEqual(_rule("IND_BANK_CAPITAL", "bank").status.value, "unknown")

    def test_asset_quality_flagged_and_clear(self):
        flagged = _rule("IND_BANK_ASSET_QUALITY", "bank", business={"bank_asset_quality": {"npl_ratio": 0.05, "npl_coverage_ratio": 0.60, "provision_to_loans": 0.03, "charge_off_ratio": 0.02}})
        self.assertEqual(flagged.status.value, "warning")
        self.assertEqual(flagged.calculations["npl_ratio"], 0.05)
        serious = _rule("IND_BANK_ASSET_QUALITY", "bank", business={"bank_asset_quality": {"npl_ratio": 0.07}})
        self.assertEqual(serious.status.value, "serious")
        clear = _rule("IND_BANK_ASSET_QUALITY", "bank", business={"bank_asset_quality": {"npl_ratio": 0.01, "npl_coverage_ratio": 1.20, "provision_to_loans": 0.005, "charge_off_ratio": 0.003}})
        self.assertEqual(clear.status.value, "clear")

    def test_funding_structure_flagged_and_clear(self):
        flagged = _rule("IND_BANK_FUNDING", "bank", business={"bank_funding": {"loan_to_deposit": 1.20, "deposit_growth": -0.10, "wholesale_funding_share": 0.50, "uninsured_deposit_share": 0.50}})
        self.assertEqual(flagged.status.value, "warning")
        self.assertEqual(flagged.calculations["loan_to_deposit"], 1.20)
        serious = _rule("IND_BANK_FUNDING", "bank", business={"bank_funding": {"loan_to_deposit": 1.35}})
        self.assertEqual(serious.status.value, "serious")
        clear = _rule("IND_BANK_FUNDING", "bank", business={"bank_funding": {"loan_to_deposit": 0.90, "deposit_growth": 0.03, "wholesale_funding_share": 0.20, "uninsured_deposit_share": 0.20}})
        self.assertEqual(clear.status.value, "clear")


class ReitIndustryTests(unittest.TestCase):
    def test_affo_payout_flagged_and_clear(self):
        flagged = _rule("IND_REIT_AFFO", "reit", business={"reit_affo": {"affo_ps": 4.0, "dividend_ps": 3.8}})
        self.assertEqual(flagged.status.value, "warning")
        self.assertAlmostEqual(flagged.calculations["affo_payout"], 0.95)
        serious = _rule("IND_REIT_AFFO", "reit", business={"reit_affo": {"affo_ps": 4.0, "dividend_ps": 4.5}})
        self.assertEqual(serious.status.value, "serious")
        clear = _rule("IND_REIT_AFFO", "reit", business={"reit_affo": {"affo_ps": 4.0, "dividend_ps": 2.4}})
        self.assertEqual(clear.status.value, "clear")
        self.assertEqual(_rule("IND_REIT_AFFO", "reit").status.value, "unknown")

    def test_occupancy_flagged_and_clear(self):
        flagged = _rule("IND_REIT_OCCUPANCY", "reit", business={"reit_occupancy": {"occupancy": 0.88, "prior_occupancy": 0.89}})
        self.assertEqual(flagged.status.value, "warning")
        self.assertEqual(flagged.calculations["occupancy_decline"], 0.01)
        serious = _rule("IND_REIT_OCCUPANCY", "reit", business={"reit_occupancy": {"occupancy": 0.88, "prior_occupancy": 0.95}})
        self.assertEqual(serious.status.value, "serious")
        clear = _rule("IND_REIT_OCCUPANCY", "reit", business={"reit_occupancy": {"occupancy": 0.95, "prior_occupancy": 0.94, "same_store_noi_growth": 0.03}})
        self.assertEqual(clear.status.value, "clear")

    def test_leases_flagged_and_clear(self):
        flagged = _rule("IND_REIT_LEASES", "reit", business={"reit_leases": {"wale_years": 4.0, "lease_expiry_next_2y_share": 0.30}})
        self.assertEqual(flagged.status.value, "warning")
        self.assertEqual(flagged.calculations["wale_years"], 4.0)
        clear = _rule("IND_REIT_LEASES", "reit", business={"reit_leases": {"wale_years": 7.0, "lease_expiry_next_2y_share": 0.10, "tenant_concentration": 0.08, "renewal_spread": 0.03}})
        self.assertEqual(clear.status.value, "clear")
        partial = _rule("IND_REIT_LEASES", "reit", business={"reit_leases": {"wale_years": 7.0}})
        self.assertEqual(partial.status.value, "unknown")

    def test_refinancing_flagged_and_clear(self):
        flagged = _rule("IND_REIT_REFINANCING", "reit", business={"reit_debt": {"debt_due_next_2y": 500, "liquidity": 400}})
        self.assertEqual(flagged.status.value, "warning")
        self.assertAlmostEqual(flagged.calculations["liquidity_coverage"], 0.8)
        serious = _rule("IND_REIT_REFINANCING", "reit", business={"reit_debt": {"debt_due_next_2y": 500, "liquidity": 150}})
        self.assertEqual(serious.status.value, "serious")
        clear = _rule(
            "IND_REIT_REFINANCING",
            "reit",
            business={"reit_debt": {"debt_due_next_2y": 500, "liquidity": 600, "weighted_avg_maturity_years": 4.0, "net_debt_over_ebitda": 5.0, "interest_coverage": 3.0}},
        )
        self.assertEqual(clear.status.value, "clear")


class LuxuryIndustryTests(unittest.TestCase):
    def test_pricing_above_demand_and_discounting(self):
        flagged = _rule("IND_LUXURY_PRICING", "luxury", business={"luxury": {"price_increase": 0.15, "volume_growth": -0.02}})
        self.assertEqual(flagged.status.value, "warning")
        self.assertTrue(flagged.calculations["overpricing"])
        serious = _rule("IND_LUXURY_PRICING", "luxury", business={"luxury": {"price_increase": 0.25, "volume_growth": -0.06}})
        self.assertEqual(serious.status.value, "serious")
        discounting = _rule("IND_LUXURY_PRICING", "luxury", business={"luxury": {"price_increase": -0.05, "volume_growth": 0.02}})
        self.assertEqual(discounting.status.value, "warning")
        clear = _rule("IND_LUXURY_PRICING", "luxury", business={"luxury": {"price_increase": 0.05, "volume_growth": 0.04}})
        self.assertEqual(clear.status.value, "clear")
        self.assertEqual(_rule("IND_LUXURY_PRICING", "luxury").status.value, "unknown")

    def test_inventory_flagged_and_clear(self):
        flagged = _rule("IND_LUXURY_INVENTORY", "luxury", facts={"inventory": 130, "revenue": 500}, prior_facts={"inventory": 100, "revenue": 480})
        self.assertEqual(flagged.status.value, "warning")
        self.assertAlmostEqual(flagged.calculations["growth_gap"], 0.2583)
        clear = _rule("IND_LUXURY_INVENTORY", "luxury", facts={"inventory": 110, "revenue": 550}, prior_facts={"inventory": 100, "revenue": 500})
        self.assertEqual(clear.status.value, "clear")


class EnergyIndustryTests(unittest.TestCase):
    def test_reserves_flagged_and_clear(self):
        flagged = _rule("IND_ENERGY_RESERVES", "energy", business={"energy_reserves": {"reserve_life_years": 6.0, "replacement_ratio": 1.0}})
        self.assertEqual(flagged.status.value, "warning")
        self.assertEqual(flagged.calculations["reserve_life_years"], 6.0)
        serious = _rule("IND_ENERGY_RESERVES", "energy", business={"energy_reserves": {"reserve_life_years": 4.0}})
        self.assertEqual(serious.status.value, "serious")
        clear = _rule("IND_ENERGY_RESERVES", "energy", business={"energy_reserves": {"reserve_life_years": 12.0, "replacement_ratio": 1.2}})
        self.assertEqual(clear.status.value, "clear")
        self.assertEqual(_rule("IND_ENERGY_RESERVES", "energy").status.value, "unknown")

    def test_production_economics_flagged_and_clear(self):
        flagged = _rule("IND_ENERGY_PRODUCTION_ECONOMICS", "energy", business={"energy_economics": {"realized_price_per_boe": 40.0, "lifting_cost_per_boe": 35.0}})
        self.assertEqual(flagged.status.value, "warning")
        self.assertAlmostEqual(flagged.calculations["margin"], 0.125)
        serious = _rule("IND_ENERGY_PRODUCTION_ECONOMICS", "energy", business={"energy_economics": {"realized_price_per_boe": 30.0, "lifting_cost_per_boe": 35.0}})
        self.assertEqual(serious.status.value, "serious")
        clear = _rule("IND_ENERGY_PRODUCTION_ECONOMICS", "energy", business={"energy_economics": {"realized_price_per_boe": 60.0, "lifting_cost_per_boe": 20.0, "fcf_breakeven_price": 35.0}})
        self.assertEqual(clear.status.value, "clear")

    def test_dividend_coverage_flagged_and_clear(self):
        flagged = _rule("IND_ENERGY_DIVIDEND_COVERAGE", "energy", facts={"operating_cash_flow": 100, "capex": 60, "dividends_paid": 50})
        self.assertEqual(flagged.status.value, "warning")
        self.assertEqual(flagged.calculations["fcf"], 40)
        self.assertAlmostEqual(flagged.calculations["coverage"], 0.8)
        serious = _rule("IND_ENERGY_DIVIDEND_COVERAGE", "energy", facts={"operating_cash_flow": 80, "capex": 70, "dividends_paid": 50})
        self.assertEqual(serious.status.value, "serious")
        clear = _rule("IND_ENERGY_DIVIDEND_COVERAGE", "energy", facts={"operating_cash_flow": 150, "capex": 50, "dividends_paid": 50})
        self.assertEqual(clear.status.value, "clear")


class PharmaIndustryTests(unittest.TestCase):
    def test_patent_cliff_flagged_and_clear(self):
        flagged = _rule(
            "IND_PHARMA_PATENT_CLIFF",
            "pharma",
            business={"patents": [{"drug": "A", "revenue_share": 0.25, "expiry_year": 2026}, {"drug": "B", "revenue_share": 0.50, "expiry_year": 2035}]},
            as_of="2024-12-31",
        )
        self.assertEqual(flagged.status.value, "warning")
        self.assertEqual(flagged.calculations["cutoff_year"], 2027)
        self.assertAlmostEqual(flagged.calculations["at_risk_share"], 0.25)
        serious = _rule("IND_PHARMA_PATENT_CLIFF", "pharma", business={"patents": [{"drug": "A", "revenue_share": 0.40, "expiry_year": 2026}]}, as_of="2024-12-31")
        self.assertEqual(serious.status.value, "serious")
        clear = _rule(
            "IND_PHARMA_PATENT_CLIFF",
            "pharma",
            business={"patents": [{"drug": "A", "revenue_share": 0.15, "expiry_year": 2026}, {"drug": "B", "revenue_share": 0.50, "expiry_year": 2035}]},
            as_of="2024-12-31",
        )
        self.assertEqual(clear.status.value, "clear")
        self.assertEqual(_rule("IND_PHARMA_PATENT_CLIFF", "pharma").status.value, "unknown")

    def test_product_concentration_flagged_and_clear(self):
        flagged = _rule("IND_PHARMA_CONCENTRATION", "pharma", business={"product_concentration": {"top_product_share": 0.45, "product": "Drug A"}})
        self.assertEqual(flagged.status.value, "warning")
        self.assertEqual(flagged.calculations["top_product_share"], 0.45)
        serious = _rule("IND_PHARMA_CONCENTRATION", "pharma", business={"product_concentration": {"top_product_share": 0.60}})
        self.assertEqual(serious.status.value, "serious")
        clear = _rule("IND_PHARMA_CONCENTRATION", "pharma", business={"product_concentration": {"top_product_share": 0.20}})
        self.assertEqual(clear.status.value, "clear")

    def test_pipeline_thin_flagged_and_clear(self):
        flagged = _rule("IND_PHARMA_PIPELINE", "pharma", business={"pipeline": {"late_stage_assets": 1}})
        self.assertEqual(flagged.status.value, "warning")
        serious = _rule("IND_PHARMA_PIPELINE", "pharma", business={"pipeline": {"late_stage_assets": 0}})
        self.assertEqual(serious.status.value, "serious")
        clear = _rule("IND_PHARMA_PIPELINE", "pharma", business={"pipeline": {"late_stage_assets": 4, "pipeline_to_revenue": 0.14}})
        self.assertEqual(clear.status.value, "clear")

    def test_regulatory_events_flagged_and_clear(self):
        flagged = _rule("IND_PHARMA_REGULATORY", "pharma", business={"regulatory": {"warning_letters": 1}})
        self.assertEqual(flagged.status.value, "warning")
        serious = _rule("IND_PHARMA_REGULATORY", "pharma", business={"regulatory": {"clinical_holds": 1}})
        self.assertEqual(serious.status.value, "serious")
        repeated = _rule("IND_PHARMA_REGULATORY", "pharma", business={"regulatory": {"warning_letters": 2}})
        self.assertEqual(repeated.status.value, "serious")
        clear = _rule(
            "IND_PHARMA_REGULATORY",
            "pharma",
            business={"regulatory": {"open_investigations": 0, "warning_letters": 0, "clinical_holds": 0, "approval_delays": 0, "remediation_status": "closed"}},
        )
        self.assertEqual(clear.status.value, "clear")
        self.assertEqual(_rule("IND_PHARMA_REGULATORY", "pharma").status.value, "unknown")


class NotApplicableOutsideIndustryTests(unittest.TestCase):
    def test_software_rules_not_applied_to_bank(self):
        self.assertEqual(_rule("IND_SOFTWARE_NRR", "bank", business={"software": {"nrr": 0.5}}).status.value, "not_applicable")
        self.assertEqual(_rule("IND_BANK_CAPITAL", "software", business={"bank_capital": {"cet1_ratio": 0.01}}).status.value, "not_applicable")

    def test_reit_rules_not_applied_to_energy(self):
        finding = _rule("IND_REIT_AFFO", "energy", business={"reit_affo": {"affo_ps": 1.0, "dividend_ps": 5.0}})
        self.assertEqual(finding.status.value, "not_applicable")

    def test_energy_rules_not_applied_to_reit(self):
        finding = _rule("IND_ENERGY_RESERVES", "reit", business={"energy_reserves": {"reserve_life_years": 1.0}})
        self.assertEqual(finding.status.value, "not_applicable")

    def test_pharma_rules_not_applied_to_software(self):
        finding = _rule("IND_PHARMA_PATENT_CLIFF", "software", business={"patents": [{"drug": "A", "revenue_share": 1.0, "expiry_year": 2025}]})
        self.assertEqual(finding.status.value, "not_applicable")


if __name__ == "__main__":
    unittest.main()
