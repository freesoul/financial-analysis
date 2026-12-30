"""Tests for provider diagnostics, status labels and daily metrics."""

import json
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from invest.data.http import CachedHttpClient
from invest.data.policies import ProviderPolicy
from invest.data.provider_status import build_provider_status_report
from invest.reporting.render import render_provider_status_text, report_to_json


def _metrics_row(requests, cache_hits, errors=0, error_types=None):
    return {
        "requests": requests,
        "external_calls": requests,
        "retries": 0,
        "cache_hits": cache_hits,
        "fresh_cache_hits": cache_hits,
        "stale_cache_hits": 0,
        "negative_cache_hits": 0,
        "deduplicated_requests": 0,
        "stale_served": 0,
        "errors": errors,
        "errors_by_type": error_types or {},
        "latency_ms_total": 10.0,
        "quota_rejections": 0,
        "circuit_rejections": 0,
        "estimated_cost_eur": 0.0,
    }


class ProviderStatusTests(unittest.TestCase):
    """Tests for diagnostic provider state and usage reporting."""

    def test_status_table_example_with_metrics_and_credentials(self):
        now = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
        with tempfile.TemporaryDirectory() as tmp:
            http_dir = Path(tmp) / "http"
            http_dir.mkdir()
            (http_dir / "metrics.json").write_text(
                json.dumps(
                    {
                        "date": "2026-12-22",
                        "providers": {
                            "sec": _metrics_row(148, 135, 0),
                            "esef": _metrics_row(12, 9, 2, {"TransientProviderError": 2}),
                            "mops": _metrics_row(24, 21, 0),
                        },
                    }
                ),
                encoding="utf-8",
            )
            env = {
                "SEC_USER_AGENT_CONTACT": "analyst@example.org",
                "OPENFIGI_API_KEY": "set",
                "MARKETSTACK_API_KEY": "set",
                "FINNHUB_API_KEY": "set",
                "FMP_API_KEY": "set",
                "EODHD_API_KEY": "set",
                "OPENAI_API_KEY": "set",
            }
            report = build_provider_status_report(cache_dir=tmp, env_map=env, now=now)
            by_id = {row["provider_id"]: row for row in report["providers"]}
            self.assertEqual(by_id["sec"]["status"], "Healthy")
            self.assertEqual(by_id["sec"]["requests_today"], 148)
            self.assertAlmostEqual(by_id["sec"]["cache_hit_pct"], 135 / 148)
            self.assertEqual(by_id["sec"]["errors"], 0)
            self.assertEqual(by_id["esef"]["status"], "Degraded")
            self.assertEqual(by_id["esef"]["requests_today"], 12)
            self.assertAlmostEqual(by_id["esef"]["cache_hit_pct"], 0.75)
            self.assertEqual(by_id["esef"]["errors"], 2)
            self.assertEqual(by_id["mops"]["status"], "Healthy")
            self.assertEqual(by_id["mops"]["requests_today"], 24)
            self.assertAlmostEqual(by_id["mops"]["cache_hit_pct"], 21 / 24)
            self.assertEqual(by_id["fred"]["status"], "Missing key")
            self.assertEqual(by_id["edinet"]["status"], "Missing key")
            self.assertEqual(by_id["opendart"]["status"], "Missing key")
            self.assertEqual(by_id["openai"]["status"], "Healthy")
            self.assertEqual(by_id["openrouter"]["status"], "Missing key")
            self.assertEqual(by_id["openfigi"]["status"], "Healthy")
            self.assertEqual(by_id["equibles"]["status"], "Missing key")
            text = render_provider_status_text(report)
            self.assertIn("| Provider | Status | Requests today | Cache hit | Errors | Notes |", text)
            self.assertIn("| SEC EDGAR | Healthy | 148 | 91% | 0 |", text)
            self.assertIn("| ESEF | Degraded | 12 | 75% | 2 |", text)
            self.assertIn("| TWSE / MOPS | Healthy | 24 | 88% | 0 |", text)
            self.assertIn("| FRED | Missing key | 0 | - | - |", text)
            self.assertIn("| OpenAI | Healthy | 0 | - | 0 |", text)
            payload = json.loads(report_to_json(report))
            self.assertEqual(len(payload["providers"]), 20)

    def test_optional_key_missing_and_esef_recorded_degradation(self):
        now = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
        with tempfile.TemporaryDirectory() as tmp:
            env = {
                "SEC_USER_AGENT_CONTACT": "analyst@example.org",
                "MARKETSTACK_API_KEY": "set",
                "FINNHUB_API_KEY": "set",
                "FMP_API_KEY": "set",
                "EODHD_API_KEY": "set",
                "OPENDART_API_KEY": "set",
            }
            report = build_provider_status_report(cache_dir=tmp, env_map=env, now=now)
            by_id = {row["provider_id"]: row for row in report["providers"]}
            self.assertEqual(by_id["openfigi"]["status"], "Healthy")
            self.assertEqual(by_id["esef"]["status"], "Degraded")
            self.assertIn("TLS timeout", by_id["esef"]["notes"])
            self.assertEqual(by_id["opendart"]["status"], "Unconfigured")
            self.assertIn("not implemented", by_id["opendart"]["notes"])
            self.assertEqual(by_id["fred"]["status"], "Missing key")

    def test_quota_exhaustion_and_metrics_persistence(self):
        now = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
        with tempfile.TemporaryDirectory() as tmp:
            http_dir = Path(tmp) / "http"
            http_dir.mkdir()
            (http_dir / "quotas.json").write_text(
                json.dumps(
                    {
                        "mops": {
                            "day": "2026-12-22",
                            "day_count": 500,
                            "month": "2026-12",
                            "month_count": 500,
                        }
                    }
                ),
                encoding="utf-8",
            )
            env = {"SEC_USER_AGENT_CONTACT": "analyst@example.org"}
            report = build_provider_status_report(cache_dir=tmp, env_map=env, now=now)
            by_id = {row["provider_id"]: row for row in report["providers"]}
            self.assertEqual(by_id["mops"]["status"], "Degraded")
            self.assertEqual(by_id["mops"]["requests_today"], 500)
            self.assertIn("Daily quota reached", by_id["mops"]["notes"])

            policy = ProviderPolicy(
                provider="sec",
                display_name="SEC",
                min_interval_seconds=0,
                requests_per_minute=None,
                max_retries=0,
            )
            transport = _MemoryTransport()
            client = CachedHttpClient(
                transport=transport,
                cache_dir=http_dir,
                policies={"sec": policy},
                clock=lambda: now,
            )
            client.get("https://data.sec.gov/test.json", provider="sec")
            reloaded = CachedHttpClient(
                transport=transport,
                cache_dir=http_dir,
                policies={"sec": policy},
                clock=lambda: now,
            )
            row = reloaded.metrics()["providers"]["sec"]
            self.assertEqual(row["requests"], 1)
            self.assertEqual(row["external_calls"], 1)


class _MemoryTransport:
    """Minimal transport returning a successful JSON response."""

    def request(self, _method, _url, _headers, _body, _timeout):
        """Return a successful JSON response."""
        return 200, "application/json", b'{"ok": true}', {}


if __name__ == "__main__":
    unittest.main()
