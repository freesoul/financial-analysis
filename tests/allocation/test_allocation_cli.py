"""End-to-end CLI wiring tests for Milestone 7.2 allocation commands (offline)."""

import json
import tempfile
import unittest
from pathlib import Path

try:
    from tests._helpers import run_cli, run_cli_subprocess
except ImportError:  # pragma: no cover - direct module execution
    from _helpers import run_cli, run_cli_subprocess


def _run_cli(args):
    return run_cli(args)


class AllocationCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.portfolio = Path(self.tmp.name) / "pf.json"
        self.portfolio.write_text(
            json.dumps(
                {
                    "schema_version": "1",
                    "portfolio_id": "t",
                    "base_currency": "EUR",
                    "imports": [],
                    "accounts": {},
                    "issuers": {},
                    "instruments": {},
                    "listings": {},
                    "lots": [],
                    "cash_positions": [],
                    "fx_rates": {},
                }
            )
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_policy_json(self):
        # One real subprocess smoke for the ``python -m invest`` entry point.
        result = run_cli_subprocess(["portfolio", "policy", "--portfolio", str(self.portfolio), "--format", "json"])
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["profile"]["currency_preference"], "EUR")

    def test_strategic_allocation_json(self):
        # Restrict to the reference method on the static covariance/default CMAs:
        # CLI parsing/serialisation is the behaviour under test here (the full
        # empirical-covariance, all-method solve is covered directly in
        # test_allocation.py), and the unrestricted form costs ~4s largely in
        # empirical-covariance acquisition.
        args = ["portfolio", "strategic-allocation", "--portfolio", str(self.portfolio), "--format", "json", "--preset", "growth"]
        result = _run_cli([*args, "--method", "reference", "--covariance", "static", "--cmas-source", "default"])
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertIn("methodologies", payload)
        self.assertIn("reference", payload["methodologies"])


if __name__ == "__main__":
    unittest.main()
