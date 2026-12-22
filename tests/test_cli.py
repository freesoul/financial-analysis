import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _run_cli(args, cache_dir):
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    return subprocess.run(
        [sys.executable, "-m", "invest", *args],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


class CliTests(unittest.TestCase):
    def test_cli_text_json_manifest_and_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = str(Path(tmp) / "cache")
            json_path = Path(tmp) / "report.json"

            json_run = _run_cli(
                ["offline-case", "--format", "json", "--cache-dir", cache_dir],
                cache_dir,
            )
            self.assertEqual(json_run.returncode, 0, json_run.stderr)
            report = json.loads(json_run.stdout)
            self.assertIn("manifest", report)
            self.assertIn("evidence", report)
            self.assertIn("diagnostics", report)
            self.assertEqual(report["cost_summary"]["paid_provider_calls"], 0)
            self.assertGreater(report["cost_summary"]["external_calls"], 0)
            self.assertEqual(
                report["manifest"]["fingerprint"],
                json.loads(json_run.stdout)["manifest"]["fingerprint"],
            )
            self.assertIn("formulas", report["manifest"])
            self.assertIn("model_identifiers", report["manifest"])
            self.assertIn("prompt_versions", report["manifest"])

            text_run = _run_cli(
                ["offline-case", "--format", "text", "--cache-dir", cache_dir],
                cache_dir,
            )
            self.assertEqual(text_run.returncode, 0, text_run.stderr)
            self.assertIn(report["run_id"], text_run.stdout)
            self.assertIn("per_share=6.761468", text_run.stdout)
            self.assertIn("duty-adjusted=", text_run.stdout)
            self.assertIn("Manifest: fingerprint=" + report["manifest"]["fingerprint"], text_run.stdout)

            second_json_run = _run_cli(
                ["offline-case", "--format", "json", "--cache-dir", cache_dir],
                cache_dir,
            )
            second_report = json.loads(second_json_run.stdout)
            self.assertEqual(second_report["cost_summary"]["external_calls"], 0)
            self.assertEqual(second_report["cost_summary"]["cache_hits"], 9)
            self.assertEqual(second_report["manifest"]["fingerprint"], report["manifest"]["fingerprint"])

            write_run = _run_cli(
                [
                    "offline-case",
                    "--format",
                    "json",
                    "--cache-dir",
                    cache_dir,
                    "--output",
                    str(json_path),
                ],
                cache_dir,
            )
            self.assertEqual(write_run.returncode, 0, write_run.stderr)
            replay_run = _run_cli(["replay", str(json_path), "--format", "json"], cache_dir)
            self.assertEqual(replay_run.returncode, 0, replay_run.stderr)
            replayed = json.loads(replay_run.stdout)
            self.assertEqual(replayed["manifest"]["fingerprint"], report["manifest"]["fingerprint"])
            self.assertEqual(replayed["cost_summary"]["external_calls"], 0)
            self.assertTrue(replayed["manifest"]["replay_verification"]["verified"])

    def test_cli_override_and_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = str(Path(tmp) / "cache")
            base = json.loads(
                _run_cli(
                    ["offline-case", "--format", "json", "--cache-dir", cache_dir],
                    cache_dir,
                ).stdout
            )
            changed = json.loads(
                _run_cli(
                    [
                        "offline-case",
                        "--format",
                        "json",
                        "--cache-dir",
                        cache_dir,
                        "--recovery-aurora",
                        "0.8",
                    ],
                    cache_dir,
                ).stdout
            )
            base_companies = {c["company_id"]: c for c in base["companies"]}
            changed_companies = {c["company_id"]: c for c in changed["companies"]}
            self.assertNotEqual(
                base_companies["aurora"]["duty_result"]["value_per_share"],
                changed_companies["aurora"]["duty_result"]["value_per_share"],
            )
            self.assertEqual(
                base_companies["borealis"]["duty_result"],
                changed_companies["borealis"]["duty_result"],
            )
            bad_date = _run_cli(
                ["offline-case", "--as-of", "2026-01-01", "--cache-dir", cache_dir],
                cache_dir,
            )
            self.assertEqual(bad_date.returncode, 2)
            self.assertIn("error:", bad_date.stderr)


if __name__ == "__main__":
    unittest.main()
