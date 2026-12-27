"""Offline tests for the dated, locked briefing state store."""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
from pathlib import Path

from invest.briefing.state import BriefingStateStore, StateLockError, build_state_entry, content_fingerprint


def _report(briefing_id: str, *, as_of: str = "2026-12-27", generated: str = "2026-12-27T08:00:00Z", **overrides) -> dict:
    report = {
        "schema": "m7_6_daily_briefing_v1",
        "briefing_id": briefing_id,
        "generated_at_utc": generated,
        "as_of": as_of,
        "information_cutoff": f"{as_of}T07:00:00Z",
        "developments": [],
        "metrics": {"elapsed_seconds": 1.2},
        "state": {"persisted": False},
        "portfolio": {"snapshot_fingerprint": f"fp-{briefing_id}", "positions_count": 1},
        "state_payload": {
            "source_versions": {"macro": "v3"},
            "thesis_states": {"ACME": "unchanged"},
            "significant_events": [{"development_id": "DEV_1", "status": "newly_observed"}],
        },
    }
    report.update(overrides)
    return report


class PersistBaselineTests(unittest.TestCase):
    """First baseline, idempotency and non-advancing runs."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = BriefingStateStore(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_first_persist_commits_and_loads(self):
        result = self.store.persist(_report("B1"))
        self.assertTrue(result["persisted"])
        self.assertTrue(result["committed"])
        self.assertIsNone(result["previous_briefing_id"])
        self.assertEqual(result["history_count"], 1)
        latest = self.store.load_latest()
        self.assertEqual(latest["briefing_id"], "B1")
        self.assertTrue((self.root / "state" / "latest.json").is_file())
        self.assertTrue((self.root / "state" / "2026-12-27" / "B1.json").is_file())

    def test_repeated_identical_run_is_idempotent(self):
        first = _report("B1")
        second = _report("B1", generated="2026-12-27T09:30:00Z", metrics={"elapsed_seconds": 9.9})
        self.assertEqual(content_fingerprint(first), content_fingerprint(second))
        self.store.persist(first)
        again = self.store.persist(second)
        self.assertEqual(again["history_count"], 1)
        other_id_same_content = _report(
            "B-other",
            generated="2026-12-27T10:00:00Z",
            portfolio={"snapshot_fingerprint": "fp-B1", "positions_count": 1},
        )
        self.assertEqual(content_fingerprint(first), content_fingerprint(other_id_same_content))

    def test_failed_partial_plan_historical_do_not_advance_baseline(self):
        self.store.persist(_report("BASE"))
        cases = [
            ("FAIL", {"failed": True}),
            ("PART", {"partial": True}),
            ("PLAN", {"plan_only": True}),
            ("HIST", {"historical": True}),
            ("NOAUTH", {"authoritative": False}),
        ]
        for briefing_id, flags in cases:
            result = self.store.persist(_report(briefing_id), **flags)
            self.assertTrue(result["persisted"], briefing_id)
            self.assertFalse(result["committed"], briefing_id)
            self.assertIn("uncommitted", result["state_path"])
            self.assertTrue(Path(result["state_path"]).is_file())
            self.assertEqual(self.store.load_latest()["briefing_id"], "BASE")
        self.assertIsNotNone(self.store.load("FAIL"))
        self.assertFalse(self.store.load("FAIL")["commit"])

    def test_dry_run_writes_nothing(self):
        self.store.persist(_report("BASE"))
        result = self.store.persist(_report("DRY"), dry_run=True)
        self.assertFalse(result["persisted"])
        self.assertIsNone(result["state_path"])
        self.assertIsNone(self.store.load("DRY"))
        self.assertEqual(self.store.load_latest()["briefing_id"], "BASE")

    def test_second_commit_advances_latest_and_history(self):
        self.store.persist(_report("B1", as_of="2026-12-26", generated="2026-12-26T08:00:00Z"))
        result = self.store.persist(_report("B2"))
        self.assertEqual(result["previous_briefing_id"], "B1")
        self.assertEqual(self.store.load_latest()["briefing_id"], "B2")
        self.assertEqual([row["briefing_id"] for row in self.store.history()], ["B2", "B1"])


class RobustnessTests(unittest.TestCase):
    """Interrupted temps, malformed state and lock behaviour."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = BriefingStateStore(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_interrupted_temp_file_ignored_and_cleaned(self):
        (self.root / "state").mkdir(parents=True)
        stray = self.root / "state" / ".latest.json.interrupted.tmp"
        stray.write_text("{partial json", encoding="utf-8")
        result = self.store.persist(_report("B1"))
        self.assertTrue(result["persisted"])
        self.assertFalse(stray.exists())
        self.assertEqual(self.store.load_latest()["briefing_id"], "B1")

    def test_malformed_latest_pointer_falls_back_to_history(self):
        self.store.persist(_report("B1"))
        (self.root / "state" / "latest.json").write_text("{broken", encoding="utf-8")
        latest = self.store.load_latest()
        self.assertIsNotNone(latest)
        self.assertEqual(latest["briefing_id"], "B1")
        self.assertTrue(self.store.warnings)

    def test_malformed_history_index_degrades_to_empty(self):
        self.store.persist(_report("B1"))
        (self.root / "state" / "history.json").write_text("[oops", encoding="utf-8")
        self.assertEqual(self.store.history(), [])
        self.assertIsNone(self.store.load_previous())
        self.assertTrue(self.store.warnings)

    def test_lock_timeout_raises_state_lock_error(self):
        errors: list[Exception] = []
        with BriefingStateStore(self.root).lock():
            blocker = BriefingStateStore(self.root)

            def acquire():
                try:
                    with blocker.lock(timeout=0.3):
                        errors.append(AssertionError("lock acquired while held"))
                except StateLockError as exc:
                    errors.append(exc)

            thread = threading.Thread(target=acquire)
            thread.start()
            thread.join(timeout=5)
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], StateLockError)

    def test_concurrent_persists_serialize_without_corruption(self):
        failures: list[Exception] = []

        def persist_one(index: int) -> None:
            try:
                store = BriefingStateStore(self.root)
                result = store.persist(_report(f"T{index}"))
                if not result["persisted"]:
                    failures.append(AssertionError(f"persist failed: {result}"))
            except Exception as exc:
                failures.append(exc)

        threads = [threading.Thread(target=persist_one, args=(index,)) for index in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
        self.assertEqual(failures, [])
        history = self.store.history(limit=50)
        self.assertEqual(len(history), 8)
        latest = self.store.load_latest()
        self.assertIn(latest["briefing_id"], {f"T{index}" for index in range(8)})
        for entry in history:
            loaded = self.store.load(entry["briefing_id"])
            self.assertEqual(loaded["briefing_id"], entry["briefing_id"])
            json.dumps(loaded)


class PointInTimeTests(unittest.TestCase):
    """load_previous refuses future state and resolves since selectors."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = BriefingStateStore(self.root)
        for briefing_id, day in (("D18", "2026-12-18"), ("D20", "2026-12-20"), ("D26", "2026-12-26")):
            result = self.store.persist(_report(briefing_id, as_of=day, generated=f"{day}T08:00:00Z"))
            self.assertTrue(result["committed"])

    def tearDown(self):
        self.tmp.cleanup()

    def test_latest_previous_by_default(self):
        self.assertEqual(self.store.load_previous(as_of="2026-12-27")["briefing_id"], "D26")

    def test_future_state_refused_point_in_time(self):
        self.assertEqual(self.store.load_previous(as_of="2026-12-21")["briefing_id"], "D20")
        self.assertEqual(self.store.load_previous(as_of="2026-12-19")["briefing_id"], "D18")
        self.assertIsNone(self.store.load_previous(as_of="2026-12-17"))

    def test_since_yesterday_and_7d_selection(self):
        self.assertEqual(self.store.load_previous(as_of="2026-12-27", since="yesterday")["briefing_id"], "D26")
        self.assertEqual(self.store.load_previous(as_of="2026-12-27", since="7d")["briefing_id"], "D20")

    def test_since_explicit_date_and_trading_session(self):
        self.assertEqual(self.store.load_previous(as_of="2026-12-27", since="2026-12-19")["briefing_id"], "D18")
        self.assertEqual(self.store.load_previous(as_of="2026-12-26", since="previous_trading_session")["briefing_id"], "D20")

    def test_uncommitted_excluded_unless_requested(self):
        self.store.persist(_report("D27FAIL", as_of="2026-12-27"), failed=True)
        self.assertEqual(self.store.load_previous(as_of="2026-12-27")["briefing_id"], "D26")
        self.assertEqual(self.store.load_previous(as_of="2026-12-27", include_uncommitted=True)["briefing_id"], "D27FAIL")

    def test_unknown_since_selector_rejected(self):
        with self.assertRaises(ValueError):
            self.store.load_previous(as_of="2026-12-27", since="lastfullmoon")


class EntryShapeTests(unittest.TestCase):
    """build_state_entry stays compact and credential-free."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = BriefingStateStore(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_entry_is_compact_and_scrubbed(self):
        report = _report(
            "BX",
            developments=[{"development_id": f"DEV_{i}", "payload": {"blob": "x" * 50}} for i in range(50)],
            state_payload={
                "source_versions": {"macro": "v3"},
                "api_key": "do-not-store",
                "nested": {"password": "hunter2", "keep": 1},
                "significant_events": [{"development_id": "DEV_1"}],
            },
        )
        entry = build_state_entry(report)
        self.assertEqual(entry["schema"], "m7_6_briefing_state_v1")
        self.assertEqual(entry["analytical_cutoff"], "2026-12-27")
        self.assertEqual(entry["source_versions"], {"macro": "v3"})
        self.assertNotIn("api_key", entry["state_payload"])
        self.assertNotIn("password", entry["state_payload"]["nested"])
        self.assertEqual(entry["state_payload"]["nested"]["keep"], 1)
        self.assertNotIn("developments", entry)
        self.assertEqual(entry["significant_events"], [{"development_id": "DEV_1"}])
        self.assertEqual(entry["content_fingerprint"], content_fingerprint(report))


if __name__ == "__main__":
    unittest.main()
