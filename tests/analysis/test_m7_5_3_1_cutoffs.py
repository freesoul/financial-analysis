import tempfile
import unittest
from datetime import date
from pathlib import Path

from invest.analysis.cutoffs import resolve_analytical_cutoff
from invest.analysis.operating_acquisition import acquire_cached_operating_evidence
from invest.analysis.operating_history import acquire_operating_history


class CutoffResolutionTests(unittest.TestCase):
    def test_document_cutoff_and_explicit_override(self):
        resolved = resolve_analytical_cutoff({"as_of": "2026-09-30T12:00:00Z"})
        self.assertTrue(resolved.ok)
        self.assertEqual(resolved.cutoff_date, date(2026, 9, 30))
        override = resolve_analytical_cutoff({"as_of": "2026-09-30T12:00:00Z"}, as_of="2025-12-31")
        self.assertEqual(override.cutoff_date, date(2025, 12, 31))

    def test_missing_and_malformed_cutoffs_are_classified_refusals(self):
        missing = resolve_analytical_cutoff({})
        self.assertFalse(missing.ok)
        self.assertEqual(missing.status, "missing_analytical_cutoff")
        self.assertEqual(missing.refusal["code"], "missing_analytical_cutoff")
        malformed = resolve_analytical_cutoff({"as_of": "not-a-date"})
        self.assertFalse(malformed.ok)
        self.assertEqual(malformed.status, "malformed_analytical_cutoff")
        self.assertEqual(malformed.refusal["code"], "malformed_analytical_cutoff")
        # Current-run timestamp is only used when explicitly captured.
        current = resolve_analytical_cutoff({}, current_run_timestamp="2026-12-26T08:00:00Z")
        self.assertTrue(current.ok)
        self.assertEqual(current.source, "explicit_current_run_timestamp")

    def test_missing_cutoff_refused_in_acquisition(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            doc = {"financial_package": {"company_inputs": {"company_id": "tst"}, "reporting_currency": "USD"}}
            acquired = acquire_cached_operating_evidence(doc, cache_dir=root, as_of="", ticker="tst")
            self.assertEqual(acquired["evidence"], [])
            self.assertEqual(acquired["refusal"]["code"], "missing_analytical_cutoff")
            self.assertIn("no historical operating evidence", acquired["limitations"][0])


class CutoffAcquisitionTests(unittest.TestCase):
    def _write_doc(self, root: Path, url: str, filename: str, text: str):
        body = root / f"{filename}.body"
        body.write_text(text, encoding="utf-8")
        (root / f"{filename}.json").write_text('{"url":"' + url + '"}', encoding="utf-8")

    def _release_html(self, date_text: str, revenue: str) -> str:
        return (
            f"<html><body><p>FOR IMMEDIATE RELEASE {date_text}</p>"
            "<table><tr><td></td><td>Three Months Ended September 30, 2024</td><td>Three Months Ended September 30, 2023</td></tr>"
            f"<tr><td>Total revenue</td><td>${revenue}</td><td>$90</td></tr></table></body></html>"
        )

    def test_future_publications_excluded_and_same_evidence_changes_with_cutoff(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write_doc(root, "https://www.sec.gov/Archives/edgar/data/1/000000000124000001/ex991.htm", "a", self._release_html("October 20, 2024", "100"))
            self._write_doc(root, "https://www.sec.gov/Archives/edgar/data/1/000000000125000001/ex991.htm", "b", self._release_html("October 20, 2025", "110"))
            doc = {"identity": {"ticker": "TST"}, "financial_package": {"company_inputs": {"company_id": "tst"}, "reporting_currency": "USD"}}
            early = acquire_operating_history(doc, cache_dir=root, as_of="2024-12-31", ticker="tst")
            later = acquire_operating_history(doc, cache_dir=root, as_of="2025-12-31", ticker="tst")
            self.assertTrue(early["available"])
            self.assertEqual(early["document_count"], 1)
            self.assertEqual(later["document_count"], 2)
            self.assertGreater(later["observation_count"], early["observation_count"])
            for obs in early["observations"]:
                self.assertLessEqual(obs["available_at"][:10], "2024-12-31")

    def test_revised_document_records_conflict_and_supersession(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write_doc(root, "https://www.sec.gov/Archives/edgar/data/1/000000000125000001/ex991.htm", "a", self._release_html("October 20, 2025", "100"))
            self._write_doc(root, "https://www.sec.gov/Archives/edgar/data/1/000000000125000002/ex991.htm", "b", self._release_html("December 20, 2025", "105"))
            doc = {"identity": {"ticker": "TST"}, "financial_package": {"company_inputs": {"company_id": "tst"}, "reporting_currency": "USD"}}
            history = acquire_operating_history(doc, cache_dir=root, as_of="2025-12-31", ticker="tst")
            self.assertGreaterEqual(len(history["conflicts"]), 1)
            conflict = history["conflicts"][0]
            self.assertEqual(conflict["resolution"], "latest available publication used; earlier observation marked superseded")
            self.assertEqual(conflict["existing_value"], 100.0)
            self.assertEqual(conflict["restated_value"], 105.0)


if __name__ == "__main__":
    unittest.main()
