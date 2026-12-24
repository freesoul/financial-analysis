"""Tests for coverage, combined data report and replay."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from invest.cases.data_case import build_data_case_report, replay_data_case_report
from invest.config import fixtures_dir
from invest.data.coverage import coverage_gaps, load_coverage_snapshot
from invest.errors import EvidenceError
from invest.reporting.render import report_to_json

ROOT = Path(__file__).resolve().parents[1] if (Path(__file__).resolve().parents[1] / "src" / "invest").is_dir() else Path(__file__).resolve().parents[2]


def _run_cli(args, env_extra=None, cwd=ROOT):
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    env.pop("SEC_USER_AGENT_CONTACT", None)
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [sys.executable, "-m", "invest", *args],
        cwd=cwd,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


class CoverageTests(unittest.TestCase):
    """Tests for the recorded pilot coverage scorecard."""

    @classmethod
    def setUpClass(cls):
        cls.snapshot = load_coverage_snapshot(fixtures_dir() / "pilot_coverage.json")

    def test_pilot_scorecard_covers_twelve_issuers_and_fields(self):
        self.assertEqual(len(self.snapshot["pilot"]), 12)
        self.assertEqual(self.snapshot["mode"], "live_probe_recorded")
        self.assertEqual(self.snapshot["cost_incurred_eur"], 0.0)
        rows = self.snapshot["scorecard"]
        self.assertEqual(len(rows), 96)
        fields = {row["field"] for row in rows}
        self.assertEqual(
            fields,
            {
                "legal_identity",
                "market_instrument",
                "filings",
                "financial_facts",
                "local_filings",
                "fx_rates",
                "prices_ohlcv",
                "analyst_views",
            },
        )
        for row in rows:
            for key in (
                "company_id",
                "company",
                "market",
                "field",
                "provider",
                "status",
                "value",
                "cost",
                "delay",
                "legal_use",
                "fallback",
                "limitation",
            ):
                self.assertIn(key, row)
            self.assertTrue(row["fallback"])
        summary = self.snapshot["summary"]
        self.assertEqual(summary["legal_identity"], {"verified": 12})
        self.assertEqual(summary["market_instrument"], {"verified": 12})
        self.assertEqual(summary["filings"]["verified"], 9)
        self.assertEqual(summary["filings"]["limited"], 2)
        self.assertEqual(summary["filings"]["missing"], 1)
        self.assertEqual(summary["financial_facts"]["missing"], 3)
        self.assertEqual(summary["prices_ohlcv"], {"verified": 10, "limited": 2})

    def test_real_gaps_and_special_cases_are_visible(self):
        gaps = coverage_gaps(self.snapshot)
        self.assertEqual(len(gaps), 36)
        by_company = {}
        for row in self.snapshot["scorecard"]:
            by_company.setdefault(row["company_id"], {})[row["field"]] = row
        self.assertEqual(by_company["microsoft"]["filings"]["status"], "verified")
        self.assertEqual(by_company["hermes"]["filings"]["status"], "limited")
        self.assertEqual(by_company["hermes"]["financial_facts"]["status"], "missing")
        self.assertEqual(by_company["samsung"]["filings"]["status"], "missing")
        self.assertEqual(by_company["tencent"]["filings"]["status"], "limited")
        self.assertEqual(by_company["samsung"]["local_filings"]["status"], "requires_credentials")
        self.assertEqual(by_company["tencent"]["local_filings"]["status"], "limited")
        self.assertEqual(by_company["bhp"]["financial_facts"]["status"], "verified")
        case_types = {case["case_type"] for case in self.snapshot["special_cases"]}
        self.assertEqual(
            case_types,
            {"depositary_receipt", "renamed", "delisted", "supplemental"},
        )
        dr = next(case for case in self.snapshot["special_cases"] if case["case_type"] == "depositary_receipt")
        self.assertEqual(dr["ordinary_shares_per_unit"], 5.0)
        self.assertEqual(dr["verification"], "verified_sec_20f_text")
        renamed = next(case for case in self.snapshot["special_cases"] if case["case_type"] == "renamed")
        self.assertIn("Facebook Inc", renamed["former_names"])
        delisted = next(case for case in self.snapshot["special_cases"] if case["case_type"] == "delisted")
        self.assertEqual(delisted["cik"], "0001418091")
        self.assertEqual(self.snapshot["fx_probe"]["status"], "verified")
        self.assertGreaterEqual(len(self.snapshot["fx_probe"]["rates"]), 2)


class DataCaseTests(unittest.TestCase):
    """Tests for the combined real-data report."""

    @classmethod
    def setUpClass(cls):
        cls.report = build_data_case_report()

    def test_data_case_combines_scorecard_pit_and_real_filing(self):
        report = self.report
        self.assertEqual(report["milestone"], "1")
        self.assertEqual(report["cost_summary"]["external_calls"], 0)
        self.assertEqual(report["cost_summary"]["paid_provider_calls"], 0)
        self.assertEqual(report["cost_summary"]["ai_calls"], 0)
        self.assertEqual(report["cost_summary"]["estimated_cost_eur"], 0.0)
        self.assertEqual(len(report["coverage"]["scorecard"]), 96)
        filing = report["sec_filing_case"]
        self.assertEqual(filing["filing"]["accession"], "0001193125-26-323660")
        self.assertEqual(filing["filing"]["form"], "10-K")
        self.assertAlmostEqual(filing["facts"]["revenue"]["value"], 331839.0)
        self.assertAlmostEqual(filing["facts"]["net_income"]["value"], 133749.0)
        self.assertAlmostEqual(filing["facts"]["assets"]["value"], 758376.0)
        self.assertTrue(filing["reconciliation"]["passed"])
        self.assertTrue(filing["primary_document"]["contains_registrant_name"])
        self.assertTrue(filing["primary_document"]["contains_reported_revenue_display"])
        self.assertEqual(
            filing["primary_document"]["full_document_sha256"],
            filing["source_digests"]["primary_document_sha256"],
        )
        self.assertEqual(
            filing["primary_document"]["excerpt_sha256_recomputed"],
            filing["primary_document"]["excerpt_sha256"],
        )
        self.assertEqual(
            report["manifest"]["verification"]["lots_prices"],
            "verified_eodhd_eod_2026-12-21",
        )
        self.assertGreaterEqual(report["manifest"]["verification"]["provider_response_files"], 10)

    def test_point_in_time_checks(self):
        checks = self.report["point_in_time_checks"]
        self.assertEqual(len(checks), 3)
        self.assertEqual(checks[0]["latest_annual_filing"]["accession"], "0000950170-25-100235")
        self.assertAlmostEqual(checks[0]["selected_revenue_fact"]["value"], 281724.0)
        self.assertFalse(checks[0]["fy2026_revenue_visible"])
        self.assertEqual(checks[1]["latest_annual_filing"]["accession"], "0000950170-25-100235")
        self.assertFalse(checks[1]["fy2026_revenue_visible"])
        self.assertEqual(checks[2]["latest_annual_filing"]["accession"], "0001193125-26-323660")
        self.assertAlmostEqual(checks[2]["selected_revenue_fact"]["value"], 331839.0)
        self.assertTrue(checks[2]["fy2026_revenue_visible"])

    def test_identity_dr_rename_delisting_and_lots(self):
        identities = self.report["identity_cases"]
        self.assertEqual(identities["microsoft_two_route_resolution"]["by_isin"]["status"], "resolved")
        ferrari = identities["two_listings_same_issuer_ferrari"]
        self.assertTrue(ferrari["same_security_two_currencies"])
        self.assertEqual(ferrari["ambiguous_ticker_without_mic"]["status"], "ambiguous")
        self.assertEqual(ferrari["ticker_with_mic"]["status"], "resolved")
        tsmc = identities["depositary_receipt_tsmc"]
        self.assertEqual(tsmc["ordinary"]["status"], "resolved")
        self.assertEqual(tsmc["adr"]["status"], "resolved")
        self.assertEqual(tsmc["adr_ratio_ordinary_shares_per_unit"], 5.0)
        self.assertTrue(tsmc["adr_ratio_verified_from_filing_text"])
        meta = identities["renamed_security_meta"]
        self.assertEqual(meta["old_ticker_fb_2022"]["status"], "resolved")
        self.assertEqual(meta["new_ticker_meta_2023"]["status"], "resolved")
        self.assertEqual(meta["old_ticker_after_change"]["status"], "rejected")
        self.assertEqual(meta["former_names"], ["Facebook Inc"])
        twitter = identities["delisted_security_twitter"]
        self.assertEqual(twitter["before_delisting"]["status"], "resolved")
        self.assertEqual(twitter["after_delisting"]["status"], "rejected")
        self.assertEqual(twitter["listing_status"], "delisted")
        self.assertEqual(identities["apple_split_arithmetic"]["adjusted_quantity"], 400.0)
        self.assertEqual(identities["apple_split_arithmetic"]["adjusted_price"], 120.0)
        lots = self.report["lots_case"]
        self.assertTrue(lots["one_issuer_two_currencies_lots_preserved"])
        self.assertEqual(lots["prices_verification"], "verified_eodhd_eod_2026-12-21")
        self.assertEqual(lots["price_sources"]["LST_TSMC_XTAI"]["provider"], "EODHD")
        issuer = lots["valuation"]["issuers"][0]
        self.assertEqual(len(lots["valuation"]["issuers"]), 1)
        self.assertEqual(len(issuer["lots"]), 2)
        self.assertAlmostEqual(issuer["ordinary_units"], 200.0)
        self.assertAlmostEqual(
            issuer["value_reporting"],
            219500.0 / 35.338001251221 + 7160.8 / 1.0707,
            places=5,
        )

    def test_report_fingerprint_reproducible_and_replay_verifies(self):
        second = build_data_case_report()
        self.assertEqual(second["manifest"]["fingerprint"], self.report["manifest"]["fingerprint"])
        self.assertEqual(second["run_id"], self.report["run_id"])
        round_tripped = json.loads(report_to_json(self.report))
        replayed = replay_data_case_report(round_tripped)
        self.assertEqual(replayed["manifest"]["fingerprint"], self.report["manifest"]["fingerprint"])
        self.assertEqual(replayed["coverage"]["scorecard"], self.report["coverage"]["scorecard"])
        self.assertEqual(replayed["sec_filing_case"], self.report["sec_filing_case"])
        self.assertEqual(replayed["identity_cases"], self.report["identity_cases"])
        self.assertEqual(replayed["lots_case"], self.report["lots_case"])
        self.assertTrue(replayed["manifest"]["replay_verification"]["verified"])
        self.assertEqual(replayed["cost_summary"]["external_calls"], 0)
        tampered = json.loads(report_to_json(self.report))
        tampered["manifest"]["input_digests"]["sec_msft_sha256"] = "0" * 64
        with self.assertRaises(EvidenceError):
            replay_data_case_report(tampered)

    def test_earlier_as_of_selects_earlier_real_filing(self):
        earlier = build_data_case_report(as_of=datetime(2025, 8, 15, tzinfo=UTC))
        self.assertEqual(
            earlier["sec_filing_case"]["filing"]["accession"],
            "0000950170-25-100235",
        )
        self.assertAlmostEqual(earlier["sec_filing_case"]["facts"]["revenue"]["value"], 281724.0)


class Milestone1CliTests(unittest.TestCase):
    """Tests for coverage, identity and data-case CLI commands."""

    def test_coverage_cli_offline_text_and_json(self):
        json_run = _run_cli(["coverage", "--format", "json"])
        self.assertEqual(json_run.returncode, 0, json_run.stderr)
        snapshot = json.loads(json_run.stdout)
        self.assertEqual(len(snapshot["pilot"]), 12)
        text_run = _run_cli(["coverage", "--format", "text"])
        self.assertEqual(text_run.returncode, 0, text_run.stderr)
        self.assertIn("Summary by field:", text_run.stdout)
        self.assertIn("Visible gaps:", text_run.stdout)

    def test_identity_cli_resolves_and_reports_ambiguity(self):
        resolved = _run_cli(["identity", "--isin", "NL0011585146", "--format", "json"])
        self.assertEqual(resolved.returncode, 0, resolved.stderr)
        payload = json.loads(resolved.stdout)
        self.assertEqual(payload["issuer"]["lei"], "549300RIVY5EX8RCON76")
        self.assertEqual(len(payload["active_listings"]), 2)
        ambiguous = _run_cli(["identity", "--ticker", "RACE"])
        self.assertEqual(ambiguous.returncode, 2)
        self.assertIn("ambiguous", ambiguous.stderr)
        with_mic = _run_cli(["identity", "--ticker", "RACE", "--mic", "XNYS", "--format", "json"])
        self.assertEqual(with_mic.returncode, 0, with_mic.stderr)
        self.assertEqual(json.loads(with_mic.stdout)["listing"]["currency"], "USD")

    def test_data_case_cli_and_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "m1.json"
            run = _run_cli(["data-case", "--format", "json", "--output", str(path)])
            self.assertEqual(run.returncode, 0, run.stderr)
            report = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(report["milestone"], "1")
            replay = _run_cli(["replay", str(path), "--format", "json"])
            self.assertEqual(replay.returncode, 0, replay.stderr)
            replayed = json.loads(replay.stdout)
            self.assertTrue(replayed["manifest"]["replay_verification"]["verified"])
            self.assertEqual(replayed["manifest"]["fingerprint"], report["manifest"]["fingerprint"])
            text_run = _run_cli(["data-case", "--format", "text"])
            self.assertEqual(text_run.returncode, 0, text_run.stderr)
            self.assertIn("Compact status matrix:", text_run.stdout)
            self.assertIn("Real SEC filing:", text_run.stdout)
            self.assertIn("Lots case:", text_run.stdout)

    def test_coverage_live_requires_sec_contact(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = _run_cli(["coverage", "--live"], cwd=tmp)
        self.assertEqual(result.returncode, 2)
        self.assertIn("SEC_USER_AGENT_CONTACT", result.stderr)

    def test_env_file_is_gitignored(self):
        result = subprocess.run(
            ["git", "check-ignore", ".env"],
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(".env", result.stdout)

    def test_fixtures_do_not_leak_api_keys_and_carry_provenance(self):
        fixtures = fixtures_dir()
        secret_patterns = [
            "api_token=",
            "access_key=",
            "apikey=",
            "token=",
        ]
        for path in fixtures.rglob("*.json"):
            text = path.read_text(encoding="utf-8")
            for pattern in secret_patterns:
                index = 0
                while True:
                    found = text.find(pattern, index)
                    if found == -1:
                        break
                    tail = text[found + len(pattern) : found + len(pattern) + 10]
                    self.assertTrue(
                        tail.startswith("REDACTED"),
                        f"unredacted secret pattern in {path}: {pattern}{tail}",
                    )
                    index = found + len(pattern)
        registry = json.loads((fixtures / "identity_registry.json").read_text(encoding="utf-8"))
        self.assertIn("provenance", registry)
        self.assertEqual(registry["snapshot_version"], 2)
        self.assertGreaterEqual(
            len(registry["provenance"]["generated_from_recorded_provider_responses"]),
            10,
        )
        for path in (fixtures / "provider_responses").glob("*.json"):
            self.assertGreater(path.stat().st_size, 100)


if __name__ == "__main__":
    unittest.main()


class StatementsCliTests(unittest.TestCase):
    """Tests for the statements-case CLI and replay dispatch."""

    def test_statements_case_cli_and_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "m2.json"
            run = _run_cli(["statements-case", "--format", "json", "--output", str(path)])
            self.assertEqual(run.returncode, 0, run.stderr)
            report = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(report["milestone"], "2")
            self.assertEqual(report["failed_checks"], [])
            replay = _run_cli(["replay", str(path), "--format", "json"])
            self.assertEqual(replay.returncode, 0, replay.stderr)
            replayed = json.loads(replay.stdout)
            self.assertEqual(
                replayed["manifest"]["fingerprint"],
                report["manifest"]["fingerprint"],
            )
            self.assertTrue(replayed["manifest"]["replay_verification"]["verified"])
            self.assertEqual(replayed["cost_summary"]["external_calls"], 0)
            text_run = _run_cli(["statements-case", "--format", "text"])
            self.assertEqual(text_run.returncode, 0, text_run.stderr)
            self.assertIn("Global statements and cash-flow model report", text_run.stdout)
            self.assertIn("Corrected release", text_run.stdout)
            self.assertIn("Initial consolidated FCFF model", text_run.stdout)


class ConditionsCliTests(unittest.TestCase):
    """Tests for the conditions-case CLI and replay dispatch."""

    def test_conditions_case_cli_and_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "m3.json"
            run = _run_cli(["conditions-case", "--format", "json", "--output", str(path)])
            self.assertEqual(run.returncode, 0, run.stderr)
            report = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(report["milestone"], "3")
            replay = _run_cli(["replay", str(path), "--format", "json"])
            self.assertEqual(replay.returncode, 0, replay.stderr)
            replayed = json.loads(replay.stdout)
            self.assertTrue(replayed["manifest"]["replay_verification"]["verified"])
            self.assertEqual(replayed["manifest"]["fingerprint"], report["manifest"]["fingerprint"])
            text_run = _run_cli(["conditions-case", "--format", "text"])
            self.assertEqual(text_run.returncode, 0, text_run.stderr)
            self.assertIn("Shared conditions report", text_run.stdout)
            self.assertIn("Event duration:", text_run.stdout)


class ProviderStatusCliTests(unittest.TestCase):
    """Tests for the providers status CLI command."""

    def test_providers_status_cli_text_and_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            http_dir = Path(tmp) / "http"
            http_dir.mkdir()
            today = datetime.now(UTC).date().isoformat()
            (http_dir / "metrics.json").write_text(
                json.dumps(
                    {
                        "date": today,
                        "providers": {
                            "sec": {"requests": 10, "cache_hits": 9, "errors": 0},
                        },
                    }
                ),
                encoding="utf-8",
            )
            # Deterministic: declare the SEC contact explicitly rather than relying on a developer
            # .env, so the "SEC EDGAR Healthy" branch is exercised hermetically (the real diagnostics
            # logic is still driven by the injected metrics below).
            sec_env = {"SEC_USER_AGENT_CONTACT": "research-test@example.org"}
            text_run = _run_cli(["providers", "status", "--format", "text", "--cache-dir", tmp], env_extra=sec_env)
            self.assertEqual(text_run.returncode, 0, text_run.stderr)
            self.assertIn("| Provider | Status | Requests today | Cache hit | Errors | Notes |", text_run.stdout)
            self.assertIn("| SEC EDGAR | Healthy | 10 | 90% | 0 |", text_run.stdout)
            self.assertIn("| FRED |", text_run.stdout)
            json_run = _run_cli(["providers", "status", "--format", "json", "--cache-dir", tmp], env_extra=sec_env)
            self.assertEqual(json_run.returncode, 0, json_run.stderr)
            payload = json.loads(json_run.stdout)
            self.assertEqual(len(payload["providers"]), 18)
            self.assertIn("summary", payload)
