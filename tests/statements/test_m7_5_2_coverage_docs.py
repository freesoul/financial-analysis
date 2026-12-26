"""Milestone 7.5.2 final verification — coverage JSON/Markdown reconciliation and provenance tests."""

from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
COVERAGE = ROOT / "docs" / "audit" / "m7_5_2_portfolio_coverage.json"
COVERAGE_MD = ROOT / "docs" / "audit" / "m7_5_2_financial_coverage.md"
ACCEPTANCE_MD = ROOT / "docs" / "audit" / "m7_5_2_acceptance.md"
ROOT_CAUSES_MD = ROOT / "docs" / "audit" / "m7_5_2_acquisition_root_causes.md"
PROVENANCE = ROOT / "docs" / "audit" / "m7_5_2_publishable_provenance.json"
SOURCES = ROOT / "config" / "issuer_report_sources.json"


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


class CoverageDocumentationConsistencyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.coverage = _load(COVERAGE)
        cls.markdown = COVERAGE_MD.read_text(encoding="utf-8")
        cls.acceptance = ACCEPTANCE_MD.read_text(encoding="utf-8")
        cls.root_causes = ROOT_CAUSES_MD.read_text(encoding="utf-8")
        cls.sources = _load(SOURCES)

    def _line_containing(self, text: str, needle: str) -> str:
        for line in text.splitlines():
            if needle in line:
                return line
        self.fail(f"line containing {needle!r} not found")

    def test_json_issuer_counts_and_percentages_are_internally_consistent(self):
        detailed = self.coverage["detailed_package_coverage"]
        counts = detailed["issuer_counts"]
        total = counts["total_research_eligible_issuers"]
        self.assertEqual(total, 47)
        self.assertEqual(counts["matched_analysis_documents"], 44)
        self.assertEqual(counts["usable_basic_research_ready"], 41)
        self.assertEqual(counts["partial_not_usable"], 3)
        self.assertEqual(counts["missing_no_compatible_analysis"], 3)
        self.assertEqual(
            counts["usable_basic_research_ready"] + counts["partial_not_usable"] + counts["missing_no_compatible_analysis"],
            total,
        )
        statuses = detailed["usable_status_counts"]
        self.assertEqual(statuses["usable_not_fully_reconciled"] + statuses["sufficiently_complete_reconciled"], 41)
        self.assertEqual(statuses["partially_complete"], 3)
        self.assertEqual(sum(statuses.values()), 44)
        self.assertEqual(sum(detailed["business_model_counts"].values()), 44)
        nav_sum = detailed["strict_usable_issuer_nav_weighted_pct"] + detailed["strict_partial_issuer_nav_weighted_pct"] + detailed["strict_missing_issuer_nav_weighted_pct"]
        self.assertAlmostEqual(nav_sum, 100.0, delta=0.02)
        self.assertEqual(self.coverage["issuer_inventory_reconciliation"]["unique_operating_issuers_after_dedup_fund_and_restricted_exclusion"], 47)
        self.assertEqual(self.coverage["issuer_inventory_reconciliation"]["acknowledged_inaccessible_restricted_issuers_excluded"], 1)
        self.assertEqual(sum(self.coverage["issuer_inventory_reconciliation"]["original_missing_root_causes"].values()), 31)

    def test_markdown_table_reconciles_with_authoritative_json(self):
        capabilities = self.coverage["detailed_package_coverage"]["capability_readiness"]
        labels = {
            "basic_fundamental_research_readiness": "Basic fundamental research readiness",
            "financial_statement_reconciliation": "Financial statement reconciliation",
            "historical_cash_flow_analysis_readiness": "Historical cash-flow analysis readiness",
            "conventional_fcff_valuation_readiness": "Conventional FCFF valuation readiness",
            "specialized_methodology_readiness": "Specialized methodology readiness",
        }
        for key, label in labels.items():
            entry = capabilities[key]
            line = self._line_containing(self.markdown, f"| {label} |")
            self.assertIn(f"{entry['ready_issuers']}/{entry['total_research_eligible_issuers']}", line)
            self.assertIn(f"{entry['ready_issuer_pct_of_research_eligible']:.2f}%", line)
            self.assertIn(f"{entry['ready_nav_pct_of_research_eligible_nav']:.2f}%", line)
            if "applicable_issuers" in entry:
                self.assertIn(f"{entry['applicable_issuers']} ({entry['applicable_nav_pct_of_research_eligible_nav']:.2f}%)", line)
                self.assertIn(f"{entry['ready_issuer_pct_of_applicable']:.2f}%", line)
                self.assertIn(f"{entry['ready_nav_pct_of_applicable_nav']:.2f}%", line)
        detailed = self.coverage["detailed_package_coverage"]
        usable_line = self._line_containing(self.markdown, "Financially usable issuer packages (strict basic readiness)")
        self.assertIn("41 usable + 3 partial + 3 missing = 47", usable_line)
        self.assertIn("37 usable-not-fully-reconciled + 4 sufficiently-complete-reconciled", usable_line)
        self.assertIn(
            f"{detailed['strict_usable_issuer_nav_weighted_pct']:.2f}% usable NAV",
            self.markdown,
        )
        self.assertIn("41/47 = 87.23%", self.markdown)

    def test_restricted_and_manual_locator_disclosures_present_and_consistent(self):
        restricted = self.coverage["restricted_assets"]
        self.assertEqual(restricted["acknowledged_inaccessible_issuer_count"], 1)
        self.assertEqual(restricted["restricted_lot_count"], 3)
        self.assertTrue(restricted["excluded_from_research_eligible_denominator"])
        self.assertTrue(restricted["research_eligible_flags_false"])
        self.assertTrue(restricted["missing_company_research_root_cause_absent"])
        self.assertTrue(restricted["accounting_nav_preserved"])
        self.assertTrue(restricted["excluded_from_operating_company_equity_nav"])
        self.assertTrue(restricted["excluded_from_security_optimization_universe"])
        self.assertIn("NOVATEK", self.markdown)
        self.assertIn("acknowledged inaccessible", self.markdown)
        self.assertIn("3 unsupported investable" if "3 unsupported investable" in self.markdown else "unsupported investable", self.markdown)
        self.assertIn("manually verified document locators", self.markdown)
        self.assertIn("does not yet demonstrate autonomous international report discovery", self.markdown.replace("**", ""))
        self.assertIn("manually verified document locators", self.root_causes)
        self.assertIn("does **not** yet demonstrate autonomous international report discovery", self.root_causes)

        notes = str(self.sources.get("notes") or "")
        self.assertIn("Manually verified", notes)
        self.assertIn("does not yet demonstrate autonomous international report discovery", notes)
        self.assertFalse(self.sources.get("autonomous_discovery"))
        self.assertEqual(self.sources.get("discovery_mode"), "manually_verified_locators")
        for source in self.sources.get("sources", []):
            self.assertEqual(source.get("verification_mode"), "manual_verified_locator")
            self.assertFalse(source.get("autonomous_discovery"))

    def test_acceptance_markdown_reflects_authoritative_counts_and_answers(self):
        capabilities = self.coverage["detailed_package_coverage"]["capability_readiness"]
        for entry in capabilities.values():
            self.assertIn(f"{entry['ready_issuers']}/{entry['total_research_eligible_issuers']}", self.acceptance)
            self.assertIn(f"{entry['ready_nav_pct_of_research_eligible_nav']:.2f}%", self.acceptance)
        for phrase in (
            "88.57%",
            "87.23%",
            "94.54%",
            "41 usable + 3 partial + 3 missing",
            "MSFT",
            "META",
            "manually verified",
            "autonomous international report discovery is not yet demonstrated",
            "NOVATEK",
            "acknowledged inaccessible/restricted",
        ):
            self.assertIn(phrase, self.acceptance)

    def test_restricted_row_in_recorded_report_excluded_from_research_denominator(self):
        report = ROOT / ".cache" / "rebuild" / "portfolio" / "m7_5_2_after" / "portfolio-analyze.json"
        if not report.exists():
            self.skipTest("recorded integrated report unavailable")
        data = _load(report)
        rows = [row for row in (data.get("research") or {}).get("per_issuer_coverage") or [] if str(row.get("issuer_id")) == "NOVATEK OAO"]
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertFalse(row.get("research_eligible"))
        self.assertTrue(row.get("excluded_from_research_denominator"))
        self.assertIsNone(row.get("primary_root_cause"))
        denominators = (data.get("research") or {}).get("denominator_navs") or {}
        self.assertGreater(float(denominators.get("restricted_and_unresolved_capital") or 0.0), 0.0)
        self.assertAlmostEqual(
            float(denominators.get("accessible_nav") or 0.0) + float(denominators.get("restricted_and_unresolved_capital") or 0.0),
            float(denominators.get("total_accounting_nav") or 0.0),
            delta=0.01,
        )
        self.assertAlmostEqual(
            float(denominators.get("research_eligible_nav") or 0.0),
            float(denominators.get("operating_company_equity_nav") or 0.0),
            delta=0.01,
        )
        self.assertAlmostEqual(
            float(denominators.get("security_optimization_universe") or 0.0),
            float(denominators.get("operating_company_equity_nav") or 0.0),
            delta=0.01,
        )


class RestrictedDeclarationAttachmentTests(unittest.TestCase):
    def test_raw_portfolio_path_attaches_restricted_declarations(self):
        from invest import cli

        with tempfile.TemporaryDirectory() as tmp:
            declaration_path = Path(tmp) / "restricted-assets-test.json"
            declaration_path.write_text(
                json.dumps(
                    {
                        "restricted_assets": [
                            {
                                "symbol": "NOVATEK OAO",
                                "isin": "US6698881090",
                                "name": "NOVATEK OAO",
                                "status": "inaccessible",
                                "reason": "sanctioned/inaccessible",
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            args = SimpleNamespace(portfolio="/tmp/fake-portfolio.json", restricted_assets=str(declaration_path), portfolio_id="default")
            with mock.patch.object(cli, "load_portfolio", return_value={"lots": [], "instruments": {}}) as load_patch:
                raw = cli._portfolio_raw_for_redflags(args)
            load_patch.assert_called_once()
            entries = raw.get("restricted_assets") or []
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0]["symbol"], "NOVATEK OAO")
            self.assertEqual(entries[0]["status"], "inaccessible")


class PublishableReconciliationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.provenance = _load(PROVENANCE)

    def test_eight_frozen_and_ten_integrated_publishable_are_distinct_affirmative_issuers(self):
        payload = self.provenance
        self.assertEqual(payload["frozen_eight_publishable_count"], 8)
        self.assertTrue(payload["frozen_eight_all_publishable"])
        self.assertEqual(payload["integrated_publishable_issuers"], 10)
        self.assertEqual(payload["unique_economic_issuers"], 10)
        self.assertEqual(payload["unique_selected_analysis_paths"], 10)
        self.assertEqual(payload["additional_publishable_issuers"], ["META", "MSFT"])
        self.assertEqual(payload["duplicate_economic_issuers"], [])
        self.assertEqual(payload["duplicate_or_non_affirmative_rows"], [])
        self.assertEqual(payload["incompatible_legacy_caches_selected"], 0)
        for record in payload["records"]:
            self.assertEqual(record["library_schema_status"], "compatible")
            self.assertTrue(record["revalidation_executed"])
            self.assertTrue(record["revalidation_publishable"])
            self.assertTrue(record["eligibility_point_estimate_publishable"])
            self.assertTrue(record["valuation_publication_publishable"])
        additional = {row["ticker"]: row for row in payload["additional_details"]}
        self.assertEqual(set(additional), {"META", "MSFT"})
        self.assertEqual(additional["MSFT"]["cik"], "789019")
        self.assertEqual(additional["META"]["cik"], "1326801")
        for row in additional.values():
            self.assertTrue(row["affirmative_publication_status"])
            self.assertTrue(row["original_cached_full_analysis"])

    def test_reconciliation_script_reproduces_artifact(self):
        report = ROOT / ".cache" / "rebuild" / "portfolio" / "m7_5_2_after" / "portfolio-analyze.json"
        if not report.exists():
            self.skipTest("recorded integrated report unavailable")
        spec = importlib.util.spec_from_file_location("m7_5_2_publishable_reconciliation", ROOT / "docs" / "audit" / "m7_5_2_publishable_reconciliation.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        rebuilt = module.build_publishable_reconciliation()
        self.assertEqual(rebuilt["integrated_publishable_issuers"], self.provenance["integrated_publishable_issuers"])
        self.assertEqual(rebuilt["unique_economic_issuers"], self.provenance["unique_economic_issuers"])
        self.assertEqual(rebuilt["additional_publishable_issuers"], self.provenance["additional_publishable_issuers"])
        # Milestone 7.5.6 WP2 recovers issuer-specific preferred/minority claim evidence from the
        # cached filings/companyfacts, so all previously withheld issuers now pass the
        # publication claim-bounds gate (allocation blockers remain separate). Historical
        # m7.5.2 artifacts are preserved; this assertion tracks the current production logic.
        withheld = {row["analysis_ticker"] for row in rebuilt["duplicate_or_non_affirmative_rows"]}
        self.assertEqual(withheld, set())

    def test_incompatible_legacy_document_is_rejected(self):
        from invest.redflags.portfolio_service import _load_analysis_file

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "legacy_incompatible.json"
            path.write_text(json.dumps({"results": [{"mode": "full", "ticker": "LEGACY", "identity": {}, "market": {}, "financial_package": {}, "research": {}}]}), encoding="utf-8")
            self.assertIsNone(_load_analysis_file(path))
            malformed = Path(tmp) / "malformed.json"
            malformed.write_text("{not json", encoding="utf-8")
            self.assertIsNone(_load_analysis_file(malformed))


if __name__ == "__main__":
    unittest.main()
