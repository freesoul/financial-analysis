"""Per-company research report artifact generation tests (offline)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from invest.portfolio.company_report_artifacts import write_company_research_reports


def _minimal_analysis(ticker="RMS.PA", name="Hermes"):
    return {
        "ticker": ticker,
        "as_of": "2026-12-25",
        "identity": {"ticker": ticker, "tickers": [ticker], "name": name},
        "market": {"ticker": ticker, "price": 100.0, "price_currency": "EUR"},
        "dependencies": {
            "dependencies": [
                {
                    "cause_id": "luxury_demand",
                    "effect_id": "revenue",
                    "direction_status": "positive",
                    "quantified": True,
                    "sensitivity": {"base": 1.2},
                    "mechanism": "Demand growth raises revenue",
                }
            ],
            "graph": {
                "nodes": [
                    {"node_id": "luxury_demand", "name": "Luxury demand"},
                    {"node_id": "revenue", "name": "Revenue"},
                ],
                "edges": [
                    {
                        "cause_id": "luxury_demand",
                        "effect_id": "revenue",
                        "direction_status": "positive",
                        "quantified": True,
                    }
                ],
            },
        },
    }


class _ExplodingMapping(dict):
    def get(self, *args, **kwargs):  # pylint: disable=arguments-differ
        raise RuntimeError("boom")


class CompanyReportArtifactsTests(unittest.TestCase):
    def test_generates_md_and_html_with_dependency_diagram_and_aliases(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "analyses"
            links = write_company_research_reports(
                {"issuer:rms": _minimal_analysis()},
                analyses_root=root,
                plan={"issuers": [{"issuer_id": "issuer:rms", "ticker": "RMS.PA", "symbol": "RMS"}]},
                execution_rows=[{"issuer_id": "issuer:rms", "ticker": "RMS.PA"}],
            )
            managed = root / "portfolio_companies"
            md_path = managed / "rms.pa.md"
            html_path = managed / "rms.pa.html"
            self.assertTrue(md_path.is_file())
            self.assertTrue(html_path.is_file())

            markdown_text = md_path.read_text(encoding="utf-8")
            self.assertIn("```mermaid", markdown_text)
            self.assertIn("flowchart LR", markdown_text)

            html_text = html_path.read_text(encoding="utf-8")
            self.assertIn("Economic dependencies", html_text)
            self.assertIn("<svg", html_text)

            # Alias map: issuer id and exact ticker point at the HTML file;
            # "RMS" links only because the plan row carries it as an explicit
            # exact symbol key (never derived by splitting "RMS.PA").
            expected = html_path.resolve().as_posix()
            self.assertEqual(links.get("ISSUER:RMS"), expected)
            self.assertEqual(links.get("RMS.PA"), expected)
            self.assertEqual(links.get("RMS"), expected)
            for path_text in links.values():
                self.assertTrue(Path(path_text).is_absolute())
                self.assertTrue(Path(path_text).is_file())
                self.assertTrue(path_text.endswith(".html"))

    def test_identity_and_market_ticker_aliases_and_plan_symbol(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "analyses"
            analysis = _minimal_analysis(ticker="MSFT", name="Microsoft")
            analysis["identity"] = {"ticker": "MSFT", "tickers": ["MSFT", "MSFT.O"], "name": "Microsoft"}
            analysis["market"] = {"ticker": "MSFT.O"}
            links = write_company_research_reports(
                {"issuer:msft": analysis},
                analyses_root=root,
                plan={"issuers": [{"issuer_id": "issuer:msft", "ticker": "MSFT", "symbol": "MSFT-US"}]},
            )
            self.assertIn("MSFT", links)
            self.assertIn("MSFT.O", links)
            self.assertIn("ISSUER:MSFT", links)
            self.assertIn("MSFT-US", links)
            self.assertEqual(links["MSFT"], links["MSFT.O"])
            self.assertTrue((root / "portfolio_companies" / "msft.html").is_file())

    def test_filename_collisions_are_disambiguated_and_base_conflicts_omitted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "analyses"
            links = write_company_research_reports(
                {
                    "issuer:one": _minimal_analysis(ticker="RMS.PA"),
                    "issuer:two": _minimal_analysis(ticker="RMS.F"),
                },
                analyses_root=root,
            )
            # No base-symbol aliasing: "RMS" is never derived from RMS.PA/RMS.F.
            self.assertNotIn("RMS", links)
            self.assertIn("RMS.PA", links)
            self.assertIn("RMS.F", links)
            self.assertNotEqual(links["RMS.PA"], links["RMS.F"])
            managed = root / "portfolio_companies"
            self.assertEqual(len(list(managed.glob("*.html"))), 2)

            # Same sanitized ticker from two issuers: second file is
            # disambiguated, and the shared exact key "ABC" is ambiguous
            # (claimed by two different reports) so it is omitted.
            root2 = Path(tmp) / "analyses2"
            links2 = write_company_research_reports(
                {
                    "issuer:a": _minimal_analysis(ticker="ABC"),
                    "issuer:b": _minimal_analysis(ticker="abc"),
                },
                analyses_root=root2,
            )
            managed2 = root2 / "portfolio_companies"
            self.assertTrue((managed2 / "abc.html").is_file())
            self.assertTrue(any(path.name == "abc-issuer-b.html" for path in managed2.glob("*.html")))
            self.assertEqual(links2.get("ISSUER:A"), (managed2 / "abc.html").resolve().as_posix())
            self.assertNotIn("ABC", links2)

    def test_failure_is_isolated_and_existing_html_is_linked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "analyses"
            root.mkdir(parents=True)
            existing = root / "MSFT.html"
            existing.write_text("<html>existing research</html>", encoding="utf-8")

            links = write_company_research_reports(
                {
                    "issuer:good": _minimal_analysis(ticker="AAPL", name="Apple"),
                    "bad-value": "not-a-mapping",
                    "broken": {"ticker": "BAD", "as_of": "2026-12-25", "horizon_years": "not-a-number"},
                    "exploding": _ExplodingMapping({"ticker": "ZZZ"}),
                    "MSFT": _ExplodingMapping({"ticker": "MSFT"}),
                },
                analyses_root=root,
                plan={"issuers": [{"issuer_id": "issuer:missing", "ticker": "MSFT", "symbol": "MSFT"}]},
            )
            # The good analysis still generated.
            self.assertIn("AAPL", links)
            self.assertTrue(Path(links["AAPL"]).is_file())
            # Generation failure for MSFT falls back to the existing file (case-insensitive).
            self.assertEqual(links.get("MSFT"), existing.resolve().as_posix())
            # Broken values do not prevent the other reports and are not mapped to phantom files.
            for path_text in links.values():
                self.assertTrue(Path(path_text).is_file())

    def test_existing_html_linked_for_plan_row_without_analysis(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "analyses"
            root.mkdir(parents=True)
            existing = root / "aapl.html"
            existing.write_text("<html>old research</html>", encoding="utf-8")
            links = write_company_research_reports(
                {},
                analyses_root=root,
                plan={"issuers": [{"issuer_id": "issuer:aapl", "ticker": "AAPL", "symbol": "AAPL"}]},
            )
            self.assertEqual(links.get("AAPL"), existing.resolve().as_posix())
            self.assertEqual(links.get("ISSUER:AAPL"), existing.resolve().as_posix())

    def test_suffixed_tickers_sharing_base_do_not_cross_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "analyses"
            links = write_company_research_reports(
                {
                    "issuer:brk-a": _minimal_analysis(ticker="BRK.A"),
                    "issuer:brk-b": _minimal_analysis(ticker="BRK.B"),
                },
                analyses_root=root,
                plan={
                    "issuers": [
                        {"issuer_id": "issuer:brk-a", "ticker": "BRK.A", "symbol": "BRK.A"},
                        {"issuer_id": "issuer:brk-b", "ticker": "BRK.B", "symbol": "BRK.B"},
                    ]
                },
            )
            managed = root / "portfolio_companies"
            self.assertEqual(links.get("BRK.A"), (managed / "brk.a.html").resolve().as_posix())
            self.assertEqual(links.get("BRK.B"), (managed / "brk.b.html").resolve().as_posix())
            self.assertNotEqual(links["BRK.A"], links["BRK.B"])
            self.assertNotIn("BRK", links)

    def test_generation_preserves_manual_root_exports(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "analyses"
            root.mkdir(parents=True)
            manual_md = root / "rms.pa.md"
            manual_html = root / "rms.pa.html"
            manual_md.write_text("manual markdown export", encoding="utf-8")
            manual_html.write_text("<html>manual html export</html>", encoding="utf-8")
            links = write_company_research_reports(
                {"issuer:rms": _minimal_analysis()},
                analyses_root=root,
            )
            self.assertEqual(manual_md.read_text(encoding="utf-8"), "manual markdown export")
            self.assertEqual(manual_html.read_text(encoding="utf-8"), "<html>manual html export</html>")
            generated = root / "portfolio_companies" / "rms.pa.html"
            self.assertTrue(generated.is_file())
            self.assertEqual(links.get("RMS.PA"), generated.resolve().as_posix())

    def test_destination_symlink_is_replaced_not_followed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "analyses"
            managed = root / "portfolio_companies"
            managed.mkdir(parents=True)
            victim = Path(tmp) / "victim.html"
            victim.write_text("victim content", encoding="utf-8")
            link_path = managed / "rms.pa.html"
            link_path.symlink_to(victim)
            links = write_company_research_reports(
                {"issuer:rms": _minimal_analysis()},
                analyses_root=root,
            )
            self.assertEqual(victim.read_text(encoding="utf-8"), "victim content")
            self.assertFalse(link_path.is_symlink())
            self.assertTrue(link_path.is_file())
            self.assertNotEqual(link_path.read_text(encoding="utf-8"), "victim content")
            self.assertEqual(links.get("RMS.PA"), link_path.resolve().as_posix())

    def test_symlinked_managed_dir_escape_skips_generation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "analyses"
            root.mkdir(parents=True)
            outside = Path(tmp) / "outside"
            outside.mkdir()
            (root / "portfolio_companies").symlink_to(outside, target_is_directory=True)
            links = write_company_research_reports(
                {"issuer:rms": _minimal_analysis()},
                analyses_root=root,
            )
            self.assertEqual(list(outside.iterdir()), [])
            self.assertNotIn("RMS.PA", links)
            for path_text in links.values():
                self.assertTrue(Path(path_text).is_file())
                self.assertNotIn("outside", path_text)

    def test_generate_false_only_links_existing_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "analyses"
            managed = root / "portfolio_companies"
            managed.mkdir(parents=True)
            existing = managed / "msft.html"
            existing.write_text("<html>pre-existing managed research</html>", encoding="utf-8")
            links = write_company_research_reports(
                {"issuer:msft": _minimal_analysis(ticker="MSFT", name="Microsoft")},
                analyses_root=root,
                generate=False,
            )
            self.assertEqual(existing.read_text(encoding="utf-8"), "<html>pre-existing managed research</html>")
            self.assertEqual(links.get("MSFT"), existing.resolve().as_posix())
            self.assertFalse((managed / "msft.md").exists())

    def test_symlinked_managed_dir_to_root_skips_generation_and_preserves_manual(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "analyses"
            root.mkdir(parents=True)
            manual_html = root / "rms.pa.html"
            manual_html.write_text("<html>manual export</html>", encoding="utf-8")
            (root / "portfolio_companies").symlink_to(root, target_is_directory=True)
            links = write_company_research_reports(
                {"issuer:rms": _minimal_analysis()},
                analyses_root=root,
            )
            # No generation through the alias: the manual root export is
            # untouched and no new report files appear in the root.
            self.assertEqual(manual_html.read_text(encoding="utf-8"), "<html>manual export</html>")
            self.assertFalse((root / "rms.pa.md").exists())
            # The existing manual file is still linked (exact fallback).
            self.assertEqual(links.get("RMS.PA"), manual_html.resolve().as_posix())

    def test_generate_false_does_not_create_missing_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "missing-analyses"
            links = write_company_research_reports(
                {"issuer:msft": _minimal_analysis(ticker="MSFT", name="Microsoft")},
                analyses_root=root,
                generate=False,
            )
            self.assertFalse(root.exists())
            self.assertEqual(links, {})

    def test_contradictory_ticker_row_alias_rejected_for_fuzzy_basis(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "analyses"
            links = write_company_research_reports(
                {"issuer:brk": _minimal_analysis(ticker="BRK.A")},
                analyses_root=root,
                plan={
                    "issuers": [
                        {
                            "issuer_id": "issuer:brk",
                            "ticker": "BRK.B",
                            "symbol": "BRK.B",
                            "cache_match_basis": "name",
                        }
                    ]
                },
            )
            managed = root / "portfolio_companies"
            self.assertEqual(links.get("BRK.A"), (managed / "brk.a.html").resolve().as_posix())
            self.assertNotIn("BRK.B", links)

    def test_contradictory_ticker_row_alias_allowed_for_cik_basis(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "analyses"
            links = write_company_research_reports(
                {"issuer:goog": _minimal_analysis(ticker="GOOG", name="Alphabet")},
                analyses_root=root,
                plan={
                    "issuers": [
                        {
                            "issuer_id": "issuer:goog",
                            "ticker": "ABEC",
                            "symbol": "ABEC",
                            "cache_match_basis": "cik",
                        }
                    ]
                },
            )
            managed = root / "portfolio_companies"
            expected = (managed / "goog.html").resolve().as_posix()
            self.assertEqual(links.get("GOOG"), expected)
            self.assertEqual(links.get("ABEC"), expected)


if __name__ == "__main__":
    unittest.main()
