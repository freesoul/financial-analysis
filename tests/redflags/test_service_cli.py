"""7.2E-J service + CLI tests (offline)."""
# pylint: disable=missing-class-docstring, missing-function-docstring, import-outside-toplevel, unused-argument, redefined-outer-name

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from invest.redflags.service import render_markdown, render_text, run_portfolio_red_flags, run_red_flags

try:
    from tests._helpers import run_cli
except ImportError:  # pragma: no cover - direct module execution
    from _helpers import run_cli  # type: ignore[no-redef]


def _payload(**kw):
    base = {
        "issuer_id": "ACME",
        "industry": "industrials",
        "as_of": "2024-12-31",
        "period_end": "2024-12-31",
        "facts": {"revenue": 1000, "net_income": 50, "operating_cash_flow": 20, "total_assets": 800, "total_debt": 300, "equity": 400},
        "prior_facts": {"revenue": 900, "net_income": 60, "total_assets": 780},
        "capital": {"net_share_reduction": -0.10},
    }
    base.update(kw)
    return base


class ServiceTests(unittest.TestCase):
    # The base-payload service run is shared (read-only) across tests; the
    # filtered/ledger variants below still run the service with their own payloads.
    @classmethod
    def setUpClass(cls):
        cls.base_result = run_red_flags(_payload())

    def test_run_produces_findings_and_consequence(self):
        r = self.base_result
        self.assertGreater(r["summary"]["total"], 20)
        self.assertIn("by_cause", r["consequence"])
        self.assertTrue(any(f.rule_id == "ACC_CASH_CONVERSION" for f in r["findings"]))

    def test_category_filter(self):
        r = run_red_flags(_payload(), category_filter="capital_allocation")
        self.assertTrue(all(f.category == "capital_allocation" for f in r["findings"]))

    def test_markdown_and_text_render(self):
        r = self.base_result
        md = render_markdown(r)
        txt = render_text(r)
        self.assertIn("Red-flag report", md)
        self.assertIn("Purchase eligibility", md)
        self.assertIn("Red flags", txt)

    def test_ledger_included_when_commitments(self):
        commits = [
            {
                "commitment_id": f"g{i}",
                "metric": "revenue_growth",
                "period": "FY2025",
                "original": {"low": 0.1, "high": 0.15, "definition": "rev"},
                "actual": 0.02,
                "actual_period": "FY2025",
                "actual_definition": "rev",
            }
            for i in range(4)
        ]
        r = run_red_flags(_payload(guidance={"commitments": commits}))
        self.assertIsNotNone(r["ledger"])
        self.assertTrue(any(f.rule_id.startswith("GUIDE_") for f in r["findings"]))


class PortfolioTests(unittest.TestCase):
    def test_portfolio_summary_aggregates(self):
        holdings = [
            _payload(issuer_id="A", nav=100.0),
            _payload(
                issuer_id="B", nav=50.0, facts={"revenue": 100, "net_income": 9, "operating_cash_flow": 9, "total_assets": 100, "total_debt": 10, "equity": 80}, capital={"net_share_reduction": 0.02}
            ),
        ]
        s = run_portfolio_red_flags(holdings)
        self.assertEqual(s["total_nav"], 150.0)
        self.assertGreater(s["affected_nav"], 0.0)


class CliTests(unittest.TestCase):
    def test_red_flags_cli_json(self):
        with TemporaryDirectory() as d:
            ctx = Path(d) / "ctx.json"
            ctx.write_text(json.dumps(_payload()), encoding="utf-8")
            out = Path(d) / "out.json"
            rc = run_cli(["red-flags", "ACME", "--context", str(ctx), "--format", "json", "--output", str(out)]).returncode
            self.assertEqual(rc, 0)
            data = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(data["issuer_id"], "ACME")
            self.assertIn("findings_dict", data)

    def test_thesis_history_cli(self):
        from invest.redflags.thesis import create_thesis

        with TemporaryDirectory() as d:
            store = Path(d) / "thesis.json"
            create_thesis(store, {"issuer_id": "ACME", "origin": "user", "rationale": "moat", "as_of": "2024-01-01"})
            out = Path(d) / "o.txt"
            rc = run_cli(["thesis", "ACME", "--thesis-file", str(store), "--history", "--output", str(out)]).returncode
            self.assertEqual(rc, 0)
            self.assertIn("moat", out.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
