"""Tests for CLI progress reporting infrastructure (stderr-only step visibility)."""

from __future__ import annotations

import io
import os
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from invest import progress
from invest.briefing.inputs import _StageTimer
from invest.cli import main


class ProgressReporterTests(unittest.TestCase):
    def test_disabled_reporter_emits_nothing(self) -> None:
        stream = io.StringIO()
        reporter = progress.ProgressReporter(stream, enabled=False, heartbeat_seconds=0)
        with progress.use_reporter(reporter):
            with progress.task("analyze", detail="ADBE") as task:
                progress.step("1/2 identity")
                task.info("detail")
            progress.step("ignored")
        self.assertEqual(stream.getvalue(), "")

    def test_task_steps_completion_and_nested_tasks(self) -> None:
        stream = io.StringIO()
        reporter = progress.ProgressReporter(stream, enabled=True, heartbeat_seconds=0)
        with progress.use_reporter(reporter), progress.task("analyze"):
            progress.info("starting runtime")
            progress.step("1/2 identity")
            with progress.task("ADBE (1/1)", detail="refresh"):
                progress.step("2/2 financial statements")
            progress.step("writing outputs")
        text = stream.getvalue()
        lines = text.splitlines()
        self.assertIn("[invest] analyze > starting", lines[0])
        self.assertTrue(any("[1] 1/2 identity ..." in line for line in lines))
        self.assertTrue(any("identity — done" in line for line in lines))
        self.assertTrue(any("[invest] ADBE (1/1) (refresh) > starting" in line for line in lines))
        self.assertTrue(any("2/2 financial statements ..." in line for line in lines))
        self.assertTrue(any("[invest] ADBE (1/1) (refresh) > done" in line for line in lines))
        self.assertTrue(any("writing outputs — done" in line for line in lines))
        self.assertEqual(lines[-1], "[invest] analyze > done (" + lines[-1].split("> done (")[-1])
        self.assertNotIn("still running", text)

    def test_task_failure_marks_failed_and_reraises(self) -> None:
        stream = io.StringIO()
        reporter = progress.ProgressReporter(stream, enabled=True, heartbeat_seconds=0)
        with progress.use_reporter(reporter), self.assertRaises(ValueError), progress.task("portfolio analyze"):
            progress.step("loading inputs")
            raise ValueError("boom")
        text = stream.getvalue()
        self.assertTrue(any("[invest] portfolio analyze > failed (" in line for line in text.splitlines()))
        self.assertNotIn("> done (", text)

    def test_manual_fail_keeps_exception_handled(self) -> None:
        stream = io.StringIO()
        reporter = progress.ProgressReporter(stream, enabled=True, heartbeat_seconds=0)
        with progress.use_reporter(reporter), progress.task("ticker") as task:
            task.fail(OSError("hidden"))
            # context exit still prints failed for manual fail
        self.assertIn("failed", stream.getvalue())
        self.assertIn("OSError", stream.getvalue())

    def test_heartbeat_reports_long_running_step(self) -> None:
        stream = io.StringIO()
        reporter = progress.ProgressReporter(stream, enabled=True, heartbeat_seconds=0.02)
        with progress.use_reporter(reporter), progress.task("analyze"):
            progress.step("long valuation")
            time.sleep(0.07)
        self.assertIn("long valuation ... still running", stream.getvalue())

    def test_env_configuration_modes(self) -> None:
        previous = progress.get_reporter()
        try:
            with mock.patch.dict(os.environ, {"INVEST_PROGRESS": "always", "INVEST_QUIET": ""}, clear=False):
                stream = io.StringIO()
                reporter = progress.configure_from_env(stream)
                self.assertTrue(reporter.enabled)
            with mock.patch.dict(os.environ, {"INVEST_PROGRESS": "never", "INVEST_QUIET": ""}, clear=False):
                stream = io.StringIO()
                reporter = progress.configure_from_env(stream)
                self.assertFalse(reporter.enabled)
            with mock.patch.dict(os.environ, {"INVEST_PROGRESS": "auto", "INVEST_QUIET": ""}, clear=False):
                stream = io.StringIO()
                stream.isatty = lambda: False  # type: ignore[attr-defined]
                reporter = progress.configure_from_env(stream)
                self.assertFalse(reporter.enabled)
                stream.isatty = lambda: True  # type: ignore[attr-defined]
                reporter = progress.configure_from_env(stream)
                self.assertTrue(reporter.enabled)
            with mock.patch.dict(os.environ, {"INVEST_PROGRESS": "always", "INVEST_QUIET": "1"}, clear=False):
                reporter = progress.configure_from_env(io.StringIO())
                self.assertFalse(reporter.enabled)
        finally:
            progress.set_reporter(previous)

    def test_stage_timer_emits_human_steps(self) -> None:
        stream = io.StringIO()
        reporter = progress.ProgressReporter(stream, enabled=True, heartbeat_seconds=0)
        with progress.use_reporter(reporter), progress.task("briefing"):
            timer = _StageTimer()
            timer.start("portfolio_snapshot")
            timer.stop("portfolio_snapshot")
            timer.start("risk")
            timer.stop("risk")
        text = stream.getvalue()
        self.assertIn("[1] loading portfolio snapshot ...", text)
        self.assertIn("[2] portfolio risk ...", text)

    def test_cli_main_shows_command_task_and_keeps_stdout_clean(self) -> None:
        previous = progress.get_reporter()
        try:
            with mock.patch.dict(os.environ, {"INVEST_PROGRESS": "always", "INVEST_QUIET": ""}, clear=False):
                out, err = io.StringIO(), io.StringIO()
                with redirect_stdout(out), redirect_stderr(err):
                    code = main(["providers", "status"])
            self.assertEqual(code, 0)
            self.assertIn("[invest] providers status > starting", err.getvalue())
            self.assertIn("[invest] providers status > done (", err.getvalue())
            self.assertNotIn("[invest]", out.getvalue())
        finally:
            progress.set_reporter(previous)

    def test_cli_analyze_ticker_task_progress_and_failure(self) -> None:
        previous = progress.get_reporter()
        try:
            with (
                tempfile.TemporaryDirectory() as tmp,
                mock.patch.dict(os.environ, {"INVEST_PROGRESS": "always", "INVEST_QUIET": ""}, clear=False),
                mock.patch("invest.cli.analyze_ticker", side_effect=ValueError("simulated failure")),
            ):
                out, err = io.StringIO(), io.StringIO()
                with redirect_stdout(out), redirect_stderr(err):
                    code = main(
                        [
                            "analyze",
                            "ASML",
                            "--offline",
                            "--budget",
                            "0",
                            "--research-depth",
                            "quick",
                            "--cache-dir",
                            str(Path(tmp) / "cache"),
                        ]
                    )
            self.assertEqual(code, 2)
            stderr = err.getvalue()
            self.assertIn("[invest] analyze > starting", stderr)
            self.assertIn("[invest] ASML (1/1) > starting", stderr)
            self.assertIn("[invest] ASML (1/1) > failed (", stderr)
            self.assertIn("simulated failure", out.getvalue())
            self.assertNotIn("[invest]", out.getvalue())
        finally:
            progress.set_reporter(previous)


if __name__ == "__main__":
    unittest.main()
