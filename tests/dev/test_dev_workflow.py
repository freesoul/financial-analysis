"""Hermetic tests for the Milestone 7.3.5 development workflow utilities (no network, no AI)."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

from invest.data.http import CachedHttpClient, OfflineTransport, OfflineViolation
from invest.data.policies import ProviderPolicy
from invest.dev.ai_substitutes import ScriptedAI, StrictReplayAI
from invest.dev.offline import offline_ai_client, offline_http
from invest.dev.replay import (
    CheckpointError,
    canonical_fingerprint,
    load_analysis_report,
    load_checkpoint,
    recompute_valuation,
    regenerate_html,
    regenerate_report,
    rerun_redflags,
    save_checkpoint,
    select_result,
)
from invest.errors import AuthenticationError, ProviderError

FROZEN_NFLX = Path(__file__).resolve().parents[2] / "fixtures" / "real" / "research" / "m7_2g1_nflx_deep.json"


class OfflineTransportTests(unittest.TestCase):
    def test_blocked_request_redacts_provider_credentials(self):
        with self.assertRaises(OfflineViolation) as raised:
            OfflineTransport().request("GET", "https://example.invalid/x?api_token=private-test-value", {}, None, None)
        self.assertNotIn("private-test-value", str(raised.exception))

    def test_offline_client_serves_cached_and_refuses_miss(self):
        with self.assertRaises(OfflineViolation):
            OfflineTransport().request("GET", "https://example.invalid/x", {}, None, None)

        class _Transport:
            def request(self, method, url, headers, body, timeout):
                return 200, "application/json", b'{"ok": true}', {}

        with tempfile.TemporaryDirectory() as tmp:
            warm = CachedHttpClient(cache_dir=Path(tmp) / "c", transport=_Transport(), policies={"fmp": ProviderPolicy(provider="fmp", display_name="FMP")}, min_interval_seconds=0)
            response = warm.get_json("https://example.test/api?x=1", provider="fmp")
            self.assertEqual(response, {"ok": True})

            cold = offline_http(Path(tmp) / "c", policies={"fmp": ProviderPolicy(provider="fmp", display_name="FMP")})
            cached = cold.get_json("https://example.test/api?x=1", provider="fmp")
            self.assertEqual(cached, {"ok": True})
            with self.assertRaises(OfflineViolation):
                cold.get_json("https://example.test/api?x=2", provider="fmp")

    def test_offline_ai_client_serves_from_result_cache_without_network(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = offline_ai_client(Path(tmp))
            # No cache entry: would require the provider -> OfflineViolation, never a live call.
            with self.assertRaises(OfflineViolation):
                client.chat_json("forecast", "system", "user")
            # Budget reservation must be released even when the transport refuses (no leak).
            self.assertLessEqual(client.spent_eur + client._reserved_eur, client.budget_eur + 1e-9)  # pylint: disable=protected-access


class CheckpointTests(unittest.TestCase):
    def test_roundtrip_and_provenance_guards(self):
        with tempfile.TemporaryDirectory() as tmp:
            fp = canonical_fingerprint({"inputs": [1, 2]})
            save_checkpoint(tmp, "classification", {"archetype": "operating company"}, inputs_fingerprint=fp, config={"model": "gpt-6.1-terra"})
            loaded = load_checkpoint(tmp, "classification", expect_inputs_fingerprint=fp)
            self.assertEqual(loaded.payload["archetype"], "operating company")
            self.assertEqual(loaded.config["model"], "gpt-6.1-terra")
            self.assertEqual(loaded.output_fingerprint, canonical_fingerprint(loaded.payload))
            # Incompatible inputs are refused (never silently reused).
            with self.assertRaises(CheckpointError):
                load_checkpoint(tmp, "classification", expect_inputs_fingerprint="deadbeef")
            with self.assertRaises(CheckpointError):
                load_checkpoint(tmp, "classification", expect_schema_version=999)
            with self.assertRaises(CheckpointError):
                load_checkpoint(tmp, "missing_stage")

    def test_tampered_payload_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            fp = canonical_fingerprint({"x": 1})
            path = save_checkpoint(tmp, "stage", {"value": 1}, inputs_fingerprint=fp)
            raw = path.read_text(encoding="utf-8").replace('"value": 1', '"value": 99')
            path.write_text(raw, encoding="utf-8")
            with self.assertRaises(CheckpointError):
                load_checkpoint(tmp, "stage", expect_inputs_fingerprint=fp)

    def test_company_cache_result_can_be_selected_for_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "analysis.json"
            company = {"ticker": "EXAMPLE", "as_of": "2026-01-02", "financial_package": {}}
            path.write_text(json.dumps(company), encoding="utf-8")
            report = load_analysis_report(path)
            self.assertEqual(select_result(report, "example"), company)
            self.assertEqual(report["as_of"], company["as_of"])

    def test_empty_export_is_not_mistaken_for_a_company_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "analysis.json"
            report = {"results": [], "errors": [{"ticker": "EXAMPLE"}]}
            path.write_text(json.dumps(report), encoding="utf-8")
            self.assertEqual(load_analysis_report(path), report)
            with self.assertRaises(CheckpointError):
                select_result(load_analysis_report(path))


class ScriptedAITests(unittest.TestCase):
    def test_ok_and_failure_modes(self):
        ok = ScriptedAI({"forecast": {"ok": True}})
        self.assertEqual(ok.chat_json("forecast", "s", "u"), {"ok": True})
        self.assertEqual(len(ok.calls), 1)

        with self.assertRaises(ValueError):
            ScriptedAI(mode="malformed").chat_json("forecast", "s", "u")
        with self.assertRaises(ProviderError):
            ScriptedAI(mode="timeout").chat_json("forecast", "s", "u")
        with self.assertRaises(AuthenticationError):
            ScriptedAI(mode="auth").chat_json("forecast", "s", "u")
        refusal = ScriptedAI(mode="refusal").chat_json("forecast", "s", "u")
        self.assertTrue(refusal["refusal"])
        quota = ScriptedAI(mode="quota")
        with self.assertRaises(Exception):  # noqa: B017 - BudgetExceededError-like
            quota.chat_json("forecast", "s", "u")


class StrictReplayTests(unittest.TestCase):
    def test_recorded_request_replays_and_unknown_fails(self):
        recorded = {("forecast", "sys", "user"): {"payload": {"ok": 1}}}
        ai = StrictReplayAI(recorded)
        self.assertEqual(ai.chat_json("forecast", "sys", "user"), {"ok": 1})
        with self.assertRaises(OfflineViolation):
            ai.chat_json("forecast", "sys", "changed prompt")


@unittest.skipUnless(FROZEN_NFLX.exists(), "frozen NFLX report fixture not present")
class FrozenReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = load_analysis_report(FROZEN_NFLX)

    def test_report_regeneration(self):
        markdown = regenerate_report(self.report)
        self.assertGreater(len(markdown), 1000)

    def test_interactive_html_regeneration(self):
        html = regenerate_html(self.report)
        self.assertTrue(html.startswith("<!DOCTYPE html>"))
        self.assertGreater(len(html), 1000)
        self.assertIn('<html lang="en">', html)
        self.assertIn("<title>", html)

    def test_redflags_rerun_offline(self):
        result = rerun_redflags(self.report)
        self.assertIn("findings", result)
        self.assertGreater(len(result.get("findings") or []), 0)

    def test_valuation_override_changes_value_without_upstream(self):
        base = recompute_valuation(self.report)
        self.assertAlmostEqual(base["base_value_per_share_before"], base["base_value_per_share_after"], places=6)
        changed = recompute_valuation(self.report, assumption_overrides={"revenue_growth": [0.04]})
        self.assertLess(changed["base_value_per_share_after"], changed["base_value_per_share_before"])
        self.assertEqual(changed["overrides"]["revenue_growth"], [0.04] * len(changed["overrides"]["revenue_growth"]))


class DevReportCommandTests(unittest.TestCase):
    def _load_dev_script(self):
        path = Path(__file__).resolve().parents[2] / "scripts" / "dev.py"
        spec = importlib.util.spec_from_file_location("invest_dev_script", path)
        module = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        # scripts/dev.py sets INVEST_OFFLINE=1 at import time (its runtime offline default).
        # Isolate that side effect so it cannot leak into later in-process stub-client tests.
        had_offline = "INVEST_OFFLINE" in os.environ
        previous_offline = os.environ.get("INVEST_OFFLINE", "")
        try:
            spec.loader.exec_module(module)
        finally:
            if had_offline:
                os.environ["INVEST_OFFLINE"] = previous_offline
            else:
                os.environ.pop("INVEST_OFFLINE", None)
        return module

    def test_html_only_report_does_not_require_markdown_renderer(self):
        dev = self._load_dev_script()
        with tempfile.TemporaryDirectory() as tmp:
            report_path = Path(tmp) / "report.json"
            html_path = Path(tmp) / "out" / "report.html"
            report_path.write_text('{"results": [], "errors": []}', encoding="utf-8")
            args = argparse.Namespace(report=str(report_path), out=None, html_out=str(html_path))
            with mock.patch("invest.dev.replay.regenerate_report", side_effect=AssertionError("Markdown must not be rendered")), redirect_stdout(StringIO()):
                self.assertEqual(dev.cmd_report(args), 0)
            self.assertTrue(html_path.is_file())
            self.assertIn("<!DOCTYPE html>", html_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
