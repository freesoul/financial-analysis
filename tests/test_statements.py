"""Tests for global statements, translations, releases and FCFF model."""

import json
import tempfile
import unittest
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from invest.cases.statements_case import (
    build_statements_case_report,
    replay_statements_case_report,
)
from invest.config import fixtures_dir
from invest.errors import EvidenceError, ModelValidationError
from invest.reporting.render import render_statements_text, report_to_json
from invest.statements.esef import load_esef_snapshot
from invest.statements.model import (
    ClaimVersion,
    TranslationError,
    TranslationEvidence,
    claim_history,
    reconcile_statement_identity,
    select_claim_version,
    select_statement_fact,
)
from invest.statements.mops import load_mops_snapshot
from invest.statements.releases import load_release_fixture
from invest.valuation.fcff_model import (
    ConsolidatedActuals,
    ForecastAssumptions,
    run_consolidated_fcff,
    sensitivity_grid,
)


def _fixtures() -> Path:
    return fixtures_dir() / "statements"


class MopsTests(unittest.TestCase):
    """Tests for Taiwan MOPS parsing, units and cumulative periods."""

    @classmethod
    def setUpClass(cls):
        cls.annual = load_mops_snapshot(
            _fixtures() / "mops_tsmc_2025q4.html",
            _fixtures() / "mops_tsmc_2025q4.json",
        )
        cls.interim = load_mops_snapshot(
            _fixtures() / "mops_tsmc_2026q2.html",
            _fixtures() / "mops_tsmc_2026q2.json",
        )

    def test_bilingual_labels_units_and_scale(self):
        document = self.annual["document"]
        self.assertEqual(document["title"], "2330 2025Q4 Financial report")
        self.assertEqual(document["unit_label_zh"], "新臺幣仟元")
        self.assertEqual(document["unit_label_en"], "NT$ thousands")
        revenue = select_statement_fact(self.annual["facts"], "revenue", period_end=date(2025, 12, 31))
        self.assertIsNotNone(revenue)
        self.assertEqual(revenue.concept, "ifrs-full:Revenue")
        self.assertAlmostEqual(revenue.raw_value, 3_809_054_272.0)
        self.assertEqual(revenue.source_multiplier, 1000.0)
        self.assertEqual(revenue.standard_unit, "TWD_m")
        self.assertAlmostEqual(revenue.standard_value, 3_809_054.272)
        self.assertEqual(revenue.original_label, "營業收入合計")
        self.assertEqual(revenue.translated_label, "Total operating revenue")
        self.assertEqual(revenue.translation.review_status, "verified_issuer_bilingual")
        self.assertEqual(revenue.translation.require_reviewed(), "Total operating revenue")
        self.assertEqual(revenue.period_kind, "annual")
        self.assertTrue(revenue.cumulative)

    def test_balance_sheet_reconciles_for_annual_and_interim(self):
        annual_check = reconcile_statement_identity(
            self.annual["facts"],
            period_end=date(2025, 12, 31),
            left_metric="assets",
            right_metrics=("liabilities", "equity"),
        )
        interim_check = reconcile_statement_identity(
            self.interim["facts"],
            period_end=date(2026, 6, 30),
            left_metric="assets",
            right_metrics=("liabilities", "equity"),
        )
        self.assertTrue(annual_check["passed"])
        self.assertAlmostEqual(annual_check["difference"], 0.0, places=6)
        self.assertTrue(interim_check["passed"])
        self.assertAlmostEqual(interim_check["difference"], 0.0, places=6)

    def test_cumulative_cash_flow_and_standalone_quarter(self):
        ocf = select_statement_fact(self.interim["facts"], "operating_cash_flow", period_end=date(2026, 6, 30))
        revenue = select_statement_fact(
            self.interim["facts"],
            "revenue",
            period_start=date(2026, 4, 1),
            period_end=date(2026, 6, 30),
        )
        ytd_revenue = select_statement_fact(
            self.interim["facts"],
            "revenue",
            period_start=date(2026, 1, 1),
            period_end=date(2026, 6, 30),
        )
        self.assertEqual(ocf.period_start, date(2026, 1, 1))
        self.assertEqual(ocf.period_kind, "year_to_date")
        self.assertTrue(ocf.cumulative)
        self.assertAlmostEqual(ocf.standard_value, 1_482_341.242)
        self.assertEqual(revenue.period_kind, "standalone")
        self.assertFalse(revenue.cumulative)
        self.assertAlmostEqual(revenue.standard_value, 1_270_380.250)
        self.assertEqual(ytd_revenue.period_kind, "year_to_date")
        self.assertAlmostEqual(ytd_revenue.standard_value, 2_404_483.690)


class TranslationTests(unittest.TestCase):
    """Tests for translated evidence review gates."""

    def test_unresolved_critical_translation_blocks_calculation(self):
        evidence = TranslationEvidence(
            evidence_id="TR_TEST",
            source_language="zh-TW",
            original_text="營業收入",
            translated_text="",
            translator="unresolved",
            review_status="unresolved",
            source_url="fixture://local",
            locator="row",
        )
        with self.assertRaises(TranslationError):
            evidence.require_reviewed()


class EsefTests(unittest.TestCase):
    """Tests for European ESEF xBRL-JSON parsing and balances."""

    @classmethod
    def setUpClass(cls):
        cls.parsed = load_esef_snapshot(_fixtures() / "ferrari_esef_2025.json")

    def test_esef_facts_periods_units_and_balance(self):
        doc = self.parsed["document"]
        self.assertEqual(doc["entity_lei"], "549300RIVY5EX8RCON76")
        self.assertEqual(doc["entity_name"], "Ferrari N.V.")
        self.assertEqual(doc["publication_date"], "2026-03-04")
        self.assertEqual(doc["publication_date_confidence"], "secondary_public_reference")
        self.assertEqual(doc["validation_messages_status"], "unavailable")
        self.assertIsNone(doc["validation_counts"]["errors"])
        facts = self.parsed["facts"]
        period_end = date(2025, 12, 31)
        revenue = select_statement_fact(facts, "revenue", period_end=period_end)
        self.assertAlmostEqual(revenue.standard_value, 7145.768)
        self.assertEqual(revenue.standard_unit, "EUR_m")
        self.assertEqual(revenue.period_start, date(2025, 1, 1))
        self.assertEqual(revenue.period_kind, "annual")
        assets = select_statement_fact(facts, "assets", period_end=period_end)
        equity = select_statement_fact(facts, "equity", period_end=period_end)
        equity_liabilities = select_statement_fact(facts, "equity_and_liabilities", period_end=period_end)
        self.assertEqual(assets.instant, period_end)
        self.assertAlmostEqual(assets.standard_value, 9628.352)
        self.assertAlmostEqual(equity.standard_value, 3914.742)
        self.assertAlmostEqual(equity_liabilities.standard_value, 9628.352)
        self.assertAlmostEqual(assets.standard_value - equity.standard_value, 5713.610)
        capex = select_statement_fact(facts, "capex", period_end=period_end)
        self.assertAlmostEqual(capex.standard_value, 485.210)
        ocf = select_statement_fact(facts, "operating_cash_flow", period_end=period_end)
        self.assertAlmostEqual(ocf.standard_value, 2349.306)
        check = reconcile_statement_identity(
            facts,
            period_end=period_end,
            left_metric="assets",
            right_metrics=("equity_and_liabilities",),
        )
        self.assertTrue(check["passed"])
        self.assertAlmostEqual(check["difference"], 0.0, places=6)

    def test_esef_comparative_year_available(self):
        prior = select_statement_fact(self.parsed["facts"], "revenue", period_end=date(2024, 12, 31))
        self.assertAlmostEqual(prior.standard_value, 6676.668)
        self.assertEqual(prior.period_kind, "annual")


class ReleaseTests(unittest.TestCase):
    """Tests for corrected-release point-in-time claim versions."""

    @classmethod
    def setUpClass(cls):
        cls.fixture = load_release_fixture(_fixtures() / "corrected_release_tsmc_2025q2.json")
        cls.key = "tsmc.2025.revenue_outlook"

    def test_point_in_time_claim_versions_and_supersedes(self):
        before_original = datetime(2025, 7, 17, 11, 0, tzinfo=UTC)
        before_amendment = datetime(2025, 7, 20, 0, 0, tzinfo=UTC)
        after_amendment = datetime(2025, 7, 22, 0, 0, tzinfo=UTC)
        self.assertIsNone(select_claim_version(self.fixture["claims"], self.key, before_original))
        first = select_claim_version(self.fixture["claims"], self.key, before_amendment)
        corrected = select_claim_version(self.fixture["claims"], self.key, after_amendment)
        self.assertEqual(first.version, 1)
        self.assertEqual(first.text, "to increase by close to 30%")
        self.assertEqual(corrected.version, 2)
        self.assertEqual(corrected.text, "to increase by around 30%")
        self.assertEqual(corrected.supersedes, first.claim_id)
        history = claim_history(self.fixture["claims"], self.key)
        self.assertEqual([claim.version for claim in history], [1, 2])
        self.assertEqual(len(self.fixture["releases"]), 2)
        self.assertEqual(
            self.fixture["releases"][1].supersedes,
            self.fixture["releases"][0].release_id,
        )


class ConsolidatedFcffTests(unittest.TestCase):
    """Tests for the consolidated FCFF model and refusals."""

    def setUp(self):
        self.actuals = ConsolidatedActuals(
            period_label="FY test",
            currency="USD",
            revenue=1000.0,
            operating_income=200.0,
            pretax_income=180.0,
            cash_taxes=36.0,
            depreciation_amortization=50.0,
            capex=60.0,
            nwc_change=10.0,
            operating_cash_flow=190.0,
            interest_expense=20.0,
            nonoperating_income=10.0,
            total_debt=100.0,
            cash_and_investments=30.0,
            diluted_shares=10.0,
            source_filing="fixture",
        )
        self.assumptions = ForecastAssumptions(
            scenario="base",
            currency="USD",
            revenue_growth=(0.0,),
            ebit_margin=(0.2,),
            cash_tax_rate=0.2,
            dep_amort_pct_revenue=0.05,
            capex_pct_revenue=0.06,
            nwc_pct_incremental_revenue=0.1,
            wacc=0.10,
            terminal_growth=0.02,
            net_debt=70.0,
            diluted_shares=10.0,
        )

    def test_hand_checked_one_year_case(self):
        result = run_consolidated_fcff(self.actuals, self.assumptions)
        self.assertAlmostEqual(result["forecast_rows"][0]["fcff"], 150.0)
        self.assertAlmostEqual(result["pv_explicit_fcff"], 150.0 / 1.1)
        self.assertAlmostEqual(result["terminal_value"], 1912.5)
        self.assertAlmostEqual(result["pv_terminal_value"], 1912.5 / 1.1)
        self.assertAlmostEqual(result["enterprise_value"], 1875.0)
        self.assertAlmostEqual(result["equity_value"], 1805.0)
        self.assertAlmostEqual(result["value_per_share"], 180.5)
        self.assertAlmostEqual(result["terminal_value_share"], (1912.5 / 1.1) / 1875.0)
        self.assertEqual(len(result["checks"]), 3)
        self.assertTrue(all(check["passed"] for check in result["checks"]))
        bridge = result["actual_bridge"]
        self.assertAlmostEqual(bridge["cash_tax_rate"], 0.2)
        self.assertAlmostEqual(bridge["nopat"], 160.0)
        self.assertAlmostEqual(bridge["fcff_drivers"], 140.0)
        self.assertAlmostEqual(bridge["fcff_ocf_bridge"], 138.0)
        self.assertEqual(bridge["status"], "passed")

    def test_missing_inputs_are_named(self):
        incomplete = ConsolidatedActuals(period_label="FY test", currency="USD", revenue=1000.0)
        with self.assertRaises(ModelValidationError) as context:
            run_consolidated_fcff(incomplete, self.assumptions)
        message = str(context.exception)
        self.assertIn("operating_income", message)
        self.assertIn("capex", message)
        self.assertIn("diluted_shares", message)

    def test_invalid_wacc_growth_and_assumption_ranges_rejected(self):
        with self.assertRaises(ModelValidationError) as context:
            run_consolidated_fcff(
                self.actuals,
                replace(self.assumptions, wacc=0.02, terminal_growth=0.02),
            )
        self.assertIn("greater than terminal growth", str(context.exception))
        with self.assertRaises(ModelValidationError):
            run_consolidated_fcff(self.actuals, replace(self.assumptions, cash_tax_rate=1.5))
        with self.assertRaises(ModelValidationError):
            run_consolidated_fcff(self.actuals, replace(self.assumptions, diluted_shares=0.0))
        with self.assertRaises(ModelValidationError) as context:
            run_consolidated_fcff(self.actuals, replace(self.assumptions, wacc=None))
        self.assertIn("wacc", str(context.exception))

    def test_sensitivity_grid_skips_invalid_wacc_growth_pairs(self):
        grid = sensitivity_grid(
            self.actuals,
            self.assumptions,
            wacc_values=(0.03, 0.10),
            growth_values=(0.02, 0.03),
        )
        self.assertEqual(len(grid), 3)
        self.assertNotIn(
            {"wacc": 0.03, "terminal_growth": 0.03},
            [{"wacc": row["wacc"], "terminal_growth": row["terminal_growth"]} for row in grid],
        )


class StatementsCaseTests(unittest.TestCase):
    """Tests for the combined statements and cash-flow report."""

    @classmethod
    def setUpClass(cls):
        cls.report = build_statements_case_report()

    def test_document_verification_and_balances(self):
        report = self.report
        self.assertEqual(report["milestone"], "2")
        self.assertEqual(report["failed_checks"], [])
        self.assertEqual(
            report["microsoft"]["annual"]["filing"]["accession"],
            "0001193125-26-323660",
        )
        self.assertEqual(
            report["microsoft"]["interim"]["filing"]["accession"],
            "0001193125-26-436133",
        )
        self.assertAlmostEqual(report["microsoft"]["annual"]["facts"]["revenue"]["value"], 331839.0)
        self.assertAlmostEqual(report["microsoft"]["interim"]["facts"]["revenue"]["value"], 92279.0)
        self.assertTrue(
            all(check["passed"] for check in report["microsoft"]["checks"] + report["european_local_filing"]["checks"])
        )
        self.assertAlmostEqual(
            report["european_local_filing"]["facts"]["revenue"]["standard_value"],
            7145.768,
        )
        self.assertAlmostEqual(
            report["european_local_filing"]["derived"]["liabilities_from_equity_and_liabilities_minus_equity"],
            5713.610,
        )
        self.assertEqual(len(report["asian_local_filing"]["translation_evidence"]), 12)
        self.assertEqual(report["cost_summary"]["external_calls"], 0)
        self.assertEqual(report["cost_summary"]["paid_provider_calls"], 0)
        self.assertEqual(report["cost_summary"]["ai_calls"], 0)

    def test_units_and_translations_and_corrected_release(self):
        units = {item["source"]: item for item in self.report["units_summary"]}
        self.assertEqual(units["SEC EDGAR 10-K/10-Q"]["standard_unit"], "USD_m")
        self.assertEqual(units["ESEF xBRL-JSON"]["standard_unit"], "EUR_m")
        mops_unit = units["Taiwan MOPS inline XBRL"]
        self.assertEqual(mops_unit["standard_unit"], "TWD_m")
        self.assertEqual(mops_unit["example_source_multiplier"], 1000.0)
        self.assertAlmostEqual(mops_unit["example_standard_value"], 3809054.272)
        for row in self.report["asian_local_filing"]["translation_evidence"]:
            self.assertEqual(
                row["translation_evidence"]["review_status"],
                "verified_issuer_bilingual",
            )
            self.assertTrue(row["original_label"])
            self.assertTrue(row["translated_label"])
        release = self.report["corrected_release"]
        self.assertEqual(release["before_claim"]["text"], "to increase by close to 30%")
        self.assertEqual(release["after_claim"]["text"], "to increase by around 30%")
        self.assertEqual(release["after_claim"]["supersedes"], release["before_claim"]["claim_id"])
        self.assertEqual(len(release["claim_history"]), 2)

    def test_real_issuer_cash_flow_model_and_checks(self):
        model = self.report["cash_flow_model"]
        self.assertEqual(model["actuals"]["period_label"], "FY2026 ended 2026-06-30")
        self.assertAlmostEqual(model["actuals"]["revenue"], 331839.0)
        self.assertAlmostEqual(model["actual_bridge"]["cash_tax_rate"], 0.12768932226065785)
        self.assertAlmostEqual(model["actual_bridge"]["nwc_change"], 4895.0)
        self.assertEqual(model["actual_bridge"]["status"], "passed")
        self.assertTrue(all(check["passed"] for check in model["checks"]))
        self.assertAlmostEqual(model["base"]["value_per_share"], 155.60109119460543, places=6)
        self.assertLess(
            model["scenarios"]["bear"]["value_per_share"],
            model["scenarios"]["base"]["value_per_share"],
        )
        self.assertLess(
            model["scenarios"]["base"]["value_per_share"],
            model["scenarios"]["bull"]["value_per_share"],
        )
        self.assertGreater(model["base"]["terminal_value_share"], 0.8)
        self.assertEqual(len(model["sensitivity"]), 9)
        self.assertEqual(model["market_price_reference"]["provider"], "EODHD")
        self.assertFalse(model["market_price_reference"]["used_in_intrinsic_value"])
        self.assertTrue(model["market_price_reference"]["source_url"].startswith("https://eodhd.com/"))

    def test_report_reproducible_json_and_replay(self):
        second = build_statements_case_report()
        self.assertEqual(second["manifest"]["fingerprint"], self.report["manifest"]["fingerprint"])
        self.assertEqual(second["run_id"], self.report["run_id"])
        round_tripped = json.loads(report_to_json(self.report))
        replayed = replay_statements_case_report(round_tripped)
        self.assertEqual(
            replayed["manifest"]["fingerprint"],
            self.report["manifest"]["fingerprint"],
        )
        self.assertEqual(replayed["microsoft"], self.report["microsoft"])
        self.assertEqual(
            replayed["european_local_filing"],
            self.report["european_local_filing"],
        )
        self.assertEqual(replayed["asian_local_filing"], self.report["asian_local_filing"])
        self.assertEqual(replayed["corrected_release"], self.report["corrected_release"])
        self.assertEqual(replayed["cash_flow_model"], self.report["cash_flow_model"])
        self.assertTrue(replayed["manifest"]["replay_verification"]["verified"])
        self.assertEqual(replayed["cost_summary"]["external_calls"], 0)
        text = render_statements_text(self.report)
        self.assertIn("Global statements and cash-flow model report", text)
        self.assertIn("to increase by around 30%", text)
        self.assertIn("Initial consolidated FCFF model", text)
        tampered = json.loads(report_to_json(self.report))
        tampered["manifest"]["input_digests"]["sec_msft_statements.json"] = "0" * 64
        with self.assertRaises(EvidenceError):
            replay_statements_case_report(tampered)
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(EvidenceError):
            build_statements_case_report(fixtures=Path(tmp))


if __name__ == "__main__":
    unittest.main()


class NumericRestatementTests(unittest.TestCase):
    """Tests for numeric restatement history and historical selection."""

    def test_numeric_restatement_history_and_point_in_time(self):
        t1 = datetime(2026, 2, 10, 12, 0, tzinfo=UTC)
        t2 = datetime(2026, 3, 4, 9, 0, tzinfo=UTC)
        t3 = datetime(2026, 4, 15, 16, 0, tzinfo=UTC)
        claims = [
            ClaimVersion(
                claim_id="REV_V1",
                claim_key="issuer.revenue.2025",
                release_id="REL_FY2025",
                text="reported revenue 100.0 EUR_m",
                available_at=t1,
                first_observed_at=t1,
                version=1,
                supersedes=None,
                source_url="fixture://restatement/v1",
                locator="income statement line 1",
                numeric_value=100.0,
                unit="EUR_m",
            ),
            ClaimVersion(
                claim_id="REV_V2",
                claim_key="issuer.revenue.2025",
                release_id="REL_FY2025_RESTATED",
                text="restated revenue 95.0 EUR_m",
                available_at=t2,
                first_observed_at=t2,
                version=2,
                supersedes="REV_V1",
                source_url="fixture://restatement/v2",
                locator="restated income statement line 1",
                numeric_value=95.0,
                unit="EUR_m",
            ),
            ClaimVersion(
                claim_id="REV_V3",
                claim_key="issuer.revenue.2025",
                release_id="REL_FY2025_CORRECTED",
                text="corrected revenue 96.0 EUR_m",
                available_at=t3,
                first_observed_at=t3,
                version=3,
                supersedes="REV_V2",
                source_url="fixture://restatement/v3",
                locator="corrected income statement line 1",
                numeric_value=96.0,
                unit="EUR_m",
            ),
        ]
        self.assertEqual(
            select_claim_version(claims, "issuer.revenue.2025", t1 + timedelta(hours=1)).numeric_value,
            100.0,
        )
        self.assertEqual(
            select_claim_version(claims, "issuer.revenue.2025", t2 + timedelta(hours=1)).numeric_value,
            95.0,
        )
        latest = select_claim_version(claims, "issuer.revenue.2025", t3 + timedelta(hours=1))
        self.assertEqual(latest.numeric_value, 96.0)
        self.assertEqual(latest.supersedes, "REV_V2")
        history = claim_history(claims, "issuer.revenue.2025")
        self.assertEqual([item.version for item in history], [1, 2, 3])
        self.assertEqual(
            [item.numeric_value for item in history],
            [100.0, 95.0, 96.0],
        )
        self.assertAlmostEqual(history[1].numeric_value - history[0].numeric_value, -5.0)
        self.assertEqual(history[0].claim_id, "REV_V1")
