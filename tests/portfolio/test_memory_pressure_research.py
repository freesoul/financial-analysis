"""Memory-pressure admission tests for portfolio research execution (offline, fake samples)."""

# pylint: disable=missing-class-docstring,missing-function-docstring

from __future__ import annotations

import json
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from unittest import mock

from invest.portfolio.memory_probe import MemorySample, sample_memory
from invest.portfolio.research_orchestration import build_research_plan, execute_research_plan

AS_OF = "2026-03-31"
FRESH = "2026-03-01T00:00:00Z"
_GIB = 1 << 30
_TOTAL_GIB = 16


def _sample(available_gib: float) -> MemorySample:
    available = int(available_gib * _GIB)
    return MemorySample(
        mem_total_bytes=_TOTAL_GIB * _GIB,
        mem_available_bytes=available,
        effective_available_bytes=available,
        reference_total_bytes=_TOTAL_GIB * _GIB,
        source="fake",
    )


def _healthy() -> MemorySample:
    return _sample(12)


def _issuer(identifier: str, weight: float = 1.0) -> dict:
    return {
        "issuer_id": identifier,
        "ticker": identifier,
        "symbol": identifier,
        "name": f"{identifier} Co",
        "issuer_name": f"{identifier} Co",
        "asset_class": "equity",
        "research_eligible": True,
        "nav_weight": weight,
    }


def _analysis(ticker: str, name: str | None = None) -> dict:
    name = name or f"{ticker} Co"
    return {
        "ticker": ticker,
        "as_of": FRESH,
        "identity": {"ticker": ticker, "tickers": [ticker], "name": name, "cik": "123", "company_id": f"{ticker.lower()}_inc"},
        "market": {"ticker": ticker, "company_name": name, "cik": "123"},
        "financial_package": {"company_inputs": {"ticker": ticker, "entity_name": name, "actuals": {"revenue": 1}}},
        "research": {
            "business": {"summary": "operating company"},
            "red_flags": {"status": "assessed", "items": []},
            "management_and_governance": {"present": True},
            "management_guidance_and_accuracy": {"present": True},
        },
        "valuation": {"value": 1, "base_value_per_share": 1.0},
        "peers": [{"present": True}],
        "dependencies": [{"present": True}],
        "red_flags": {"items": []},
        "research_depth": "standard",
        "eligibility": {"point_estimate_publishable": True, "eligible_for_valuation_driven_allocation": True},
        "publication": {"point_estimate_publishable": True},
    }


class MemoryProbeTests(unittest.TestCase):
    def _write(self, path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_meminfo_and_finite_cgroup_ancestor_binding_swap_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            meminfo = root / "meminfo"
            kib = _GIB // 1024
            self._write(meminfo, f"MemTotal: {16 * kib} kB\nMemAvailable: {12 * kib} kB\nSwapFree: {900 * kib} kB\n")
            proc_cgroup = root / "cgroup"
            self._write(proc_cgroup, "12:memory:/init.scope\n0::/user.slice/invest.scope\n")
            cgroup_root = root / "sys"
            self._write(cgroup_root / "memory.max", "max\n")
            self._write(cgroup_root / "memory.current", f"{2 * _GIB}\n")
            self._write(cgroup_root / "user.slice" / "memory.max", f"{10 * _GIB}\n")
            self._write(cgroup_root / "user.slice" / "memory.current", f"{4 * _GIB}\n")
            self._write(cgroup_root / "user.slice" / "invest.scope" / "memory.max", f"{6 * _GIB}\n")
            self._write(cgroup_root / "user.slice" / "invest.scope" / "memory.current", f"{5 * _GIB}\n")

            sample = sample_memory(meminfo_path=meminfo, cgroup_root=cgroup_root, proc_cgroup_path=proc_cgroup)

            self.assertTrue(sample.supported)
            self.assertEqual(sample.mem_available_bytes, 12 * _GIB)
            self.assertEqual(sample.cgroup_limit_bytes, 6 * _GIB)
            self.assertEqual(sample.cgroup_current_bytes, 5 * _GIB)
            self.assertEqual(sample.cgroup_headroom_bytes, 1 * _GIB)
            self.assertEqual(sample.effective_available_bytes, 1 * _GIB)
            # Binding denominator: cgroup headroom (1 GiB) binds over host
            # MemAvailable (12 GiB), so the reference is the 6 GiB cgroup limit.
            self.assertEqual(sample.reference_total_bytes, 6 * _GIB)
            self.assertEqual(sample.source, "meminfo+cgroup_v2")
            self.assertEqual(sample.cgroup_kind, "v2")
            self.assertEqual(sample.cgroup_inactive_file_bytes, 0)
            self.assertEqual(sample.cgroup_adjusted_current_bytes, 5 * _GIB)

    def test_missing_sources_are_unsupported_not_raising(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sample = sample_memory(
                meminfo_path=root / "missing-meminfo",
                cgroup_root=root / "missing-cgroup",
                proc_cgroup_path=root / "missing-cgroup-proc",
            )
        self.assertFalse(sample.supported)
        self.assertIsNone(sample.effective_available_bytes)
        self.assertEqual(sample.source, "unavailable")

    def test_finite_limit_without_current_is_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            meminfo = root / "meminfo"
            kib = _GIB // 1024
            self._write(meminfo, f"MemTotal: {16 * kib} kB\nMemAvailable: {9 * kib} kB\n")
            proc_cgroup = root / "cgroup"
            self._write(proc_cgroup, "0::/invest.scope\n")
            cgroup_root = root / "sys"
            self._write(cgroup_root / "invest.scope" / "memory.max", f"{4 * _GIB}\n")
            # No memory.current at the finite level: headroom cannot be computed there.
            sample = sample_memory(meminfo_path=meminfo, cgroup_root=cgroup_root, proc_cgroup_path=proc_cgroup)
        self.assertEqual(sample.effective_available_bytes, 9 * _GIB)
        self.assertEqual(sample.source, "meminfo")

    def _meminfo(self, root: Path, total_gib: int, available_gib: int) -> Path:
        meminfo = root / "meminfo"
        kib = _GIB // 1024
        self._write(meminfo, f"MemTotal: {total_gib * kib} kB\nMemAvailable: {available_gib * kib} kB\n")
        return meminfo

    def test_binding_cgroup_denominator_scales_small_container_thresholds(self):
        from invest.portfolio.research_orchestration import _classify_memory_sample

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proc_cgroup = root / "cgroup"
            self._write(proc_cgroup, "0::/invest.scope\n")
            cgroup_root = root / "sys"
            self._write(cgroup_root / "invest.scope" / "memory.max", f"{4 * _GIB}\n")
            self._write(cgroup_root / "invest.scope" / "memory.current", f"{1 * _GIB}\n")
            sample = sample_memory(
                meminfo_path=self._meminfo(root, 64, 60),
                cgroup_root=cgroup_root,
                proc_cgroup_path=proc_cgroup,
                mountinfo_path=root / "missing-mountinfo",
            )
        self.assertEqual(sample.effective_available_bytes, 3 * _GIB)
        self.assertEqual(sample.reference_total_bytes, 4 * _GIB)
        tier, _cap, _reason, fraction = _classify_memory_sample(sample, 8)
        self.assertEqual(tier, "healthy")
        self.assertAlmostEqual(fraction or 0.0, 0.75)

    def test_cgroup_inactive_file_reclaim_credit_is_conservative(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proc_cgroup = root / "cgroup"
            self._write(proc_cgroup, "0::/invest.scope\n")
            cgroup_root = root / "sys"
            scope = cgroup_root / "invest.scope"
            self._write(scope / "memory.max", f"{6 * _GIB}\n")
            self._write(scope / "memory.current", f"{5 * _GIB}\n")
            self._write(scope / "memory.stat", f"inactive_file {3 * _GIB}\ninactive_anon {99 * _GIB}\nactive_file {1 * _GIB}\n")
            sample = sample_memory(
                meminfo_path=self._meminfo(root, 16, 12),
                cgroup_root=cgroup_root,
                proc_cgroup_path=proc_cgroup,
                mountinfo_path=root / "missing-mountinfo",
            )
            self.assertEqual(sample.cgroup_inactive_file_bytes, 3 * _GIB)
            self.assertEqual(sample.cgroup_adjusted_current_bytes, 2 * _GIB)
            self.assertEqual(sample.cgroup_headroom_bytes, 4 * _GIB)
            # Credit is capped at the charged bytes: stat cannot invent headroom.
            self._write(scope / "memory.stat", f"inactive_file {99 * _GIB}\n")
            capped = sample_memory(
                meminfo_path=self._meminfo(root, 16, 12),
                cgroup_root=cgroup_root,
                proc_cgroup_path=proc_cgroup,
                mountinfo_path=root / "missing-mountinfo",
            )
            self.assertEqual(capped.cgroup_adjusted_current_bytes, 0)
            self.assertEqual(capped.cgroup_headroom_bytes, 6 * _GIB)

    def test_hybrid_unified_v2_mount_is_discovered(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proc_cgroup = root / "cgroup"
            self._write(proc_cgroup, "5:memory:/user.slice/invest.scope\n0::/user.slice/invest.scope\n")
            cgroup_root = root / "sys"
            unified_scope = cgroup_root / "unified" / "user.slice" / "invest.scope"
            self._write(unified_scope / "memory.max", f"{8 * _GIB}\n")
            self._write(unified_scope / "memory.current", f"{7 * _GIB}\n")
            sample = sample_memory(
                meminfo_path=self._meminfo(root, 16, 12),
                cgroup_root=cgroup_root,
                proc_cgroup_path=proc_cgroup,
                mountinfo_path=root / "missing-mountinfo",
            )
        self.assertEqual(sample.cgroup_kind, "v2")
        self.assertEqual(sample.cgroup_limit_bytes, 8 * _GIB)
        self.assertEqual(sample.cgroup_headroom_bytes, 1 * _GIB)
        self.assertEqual(sample.reference_total_bytes, 8 * _GIB)
        self.assertEqual(sample.source, "meminfo+cgroup_v2")

    def test_hybrid_v1_memory_mount_and_unlimited_sentinel(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proc_cgroup = root / "cgroup"
            self._write(proc_cgroup, "5:memory:/user.slice/invest.scope\n0::/user.slice/invest.scope\n")
            cgroup_root = root / "sys"
            v1_scope = cgroup_root / "memory" / "user.slice" / "invest.scope"
            self._write(v1_scope / "memory.limit_in_bytes", f"{8 * _GIB}\n")
            self._write(v1_scope / "memory.usage_in_bytes", f"{7 * _GIB}\n")
            self._write(v1_scope / "memory.stat", f"inactive_file {2 * _GIB}\n")
            sample = sample_memory(
                meminfo_path=self._meminfo(root, 16, 12),
                cgroup_root=cgroup_root,
                proc_cgroup_path=proc_cgroup,
                mountinfo_path=root / "missing-mountinfo",
            )
            self.assertEqual(sample.cgroup_kind, "v1")
            self.assertEqual(sample.cgroup_headroom_bytes, 3 * _GIB)
            self.assertEqual(sample.source, "meminfo+cgroup_v1")
            self._write(v1_scope / "memory.limit_in_bytes", "9223372036854771712\n")
            unlimited = sample_memory(
                meminfo_path=self._meminfo(root, 16, 12),
                cgroup_root=cgroup_root,
                proc_cgroup_path=proc_cgroup,
                mountinfo_path=root / "missing-mountinfo",
            )
            self.assertIsNone(unlimited.cgroup_limit_bytes)
            self.assertEqual(unlimited.source, "meminfo")
            self.assertEqual(unlimited.reference_total_bytes, 16 * _GIB)

    def test_mountinfo_discovered_custom_unified_mount(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proc_cgroup = root / "cgroup"
            self._write(proc_cgroup, "0::/invest.scope\n")
            cgroup_root = root / "sys"
            custom = cgroup_root / "custom-unified"
            self._write(custom / "invest.scope" / "memory.max", f"{5 * _GIB}\n")
            self._write(custom / "invest.scope" / "memory.current", f"{4 * _GIB}\n")
            mountinfo = root / "mountinfo"
            self._write(mountinfo, f"36 25 0:31 / {custom} rw,relatime - cgroup2 cgroup rw\n")
            sample = sample_memory(
                meminfo_path=self._meminfo(root, 16, 12),
                cgroup_root=cgroup_root,
                proc_cgroup_path=proc_cgroup,
                mountinfo_path=mountinfo,
            )
        self.assertEqual(sample.cgroup_limit_bytes, 5 * _GIB)
        self.assertEqual(sample.cgroup_headroom_bytes, 1 * _GIB)
        self.assertEqual(sample.cgroup_kind, "v2")


class MemoryPressureExecutionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.analyses = self.root / "analyses"
        self.cache = self.root / "cache" / "analyze"
        self.analyses.mkdir(parents=True)
        self.cache.mkdir(parents=True)

    def _plan(self, identifiers: list[str], *, budget: float = 100.0):
        return build_research_plan(
            [_issuer(identifier, 1.0 / len(identifiers)) for identifier in identifiers],
            analyses_dir=self.analyses,
            cache_root=self.cache,
            as_of=AS_OF,
            mode="standard",
            base_currency="EUR",
            budget_eur=budget,
        )

    def _execute(self, plan, acquire, *, workers: int, sampler, budget: float = 100.0, interval: float = 0.01):
        stderr = StringIO()
        with (
            mock.patch("invest.portfolio.research_orchestration._MEMORY_SAMPLE_INTERVAL_SECONDS", interval),
            redirect_stderr(stderr),
        ):
            result = execute_research_plan(
                plan,
                offline=False,
                acquire_fn=acquire,
                cache_root=self.cache,
                analyses_dir=self.analyses,
                as_of=AS_OF,
                budget_eur=budget,
                max_workers=workers,
                memory_sampler=sampler,
            )
        return result, stderr.getvalue()

    @staticmethod
    def _rows_by_ticker(result: dict) -> dict:
        return {row["ticker"]: row for row in result["issuers"]}

    def test_startup_one_until_a_completion_earns_additional_slots(self):
        plan = self._plan([f"S{index}" for index in range(8)])
        lock = threading.Lock()
        active = 0
        completed = 0
        starts: list[tuple[str, int, int]] = []

        def acquire(stub):
            nonlocal active, completed
            with lock:
                active += 1
                starts.append((stub["ticker"], completed, active))
                start_index = len(starts)
            if start_index == 2:
                time.sleep(0.4)
            elif start_index == 3:
                time.sleep(0.8)
            elif start_index in {4, 5}:
                time.sleep(0.3)
            with lock:
                active -= 1
                completed += 1
            return {"analysis": _analysis(stub["ticker"]), "source": "live_analysis", "auto_analyzed": True, "actual_cost_eur": 0.0}

        result, stderr_text = self._execute(plan, acquire, workers=8, sampler=_healthy)

        self.assertEqual(result["status"], "complete")
        self.assertTrue(all(row["status"] == "researched" for row in result["issuers"]))
        parallel = result["parallelization"]
        self.assertEqual(parallel["requested_workers"], 8)
        self.assertEqual(parallel["initial_workers"], 1)
        self.assertEqual(parallel["startup_workers"], 1)
        # Second launch only after the first completion earned the slot (credit
        # then reset); the pair ran concurrently. Launch #4 reused the freed
        # pair slot after #2 finished; a third slot needed two completions
        # since the increase (#2 and #4), which let #5/#6 join #3. Samples
        # alone earned nothing.
        self.assertEqual(starts[1][1], 1)
        self.assertEqual(starts[2][1], 1)
        self.assertEqual(starts[2][2], 2)
        self.assertEqual(starts[3][1], 2)
        self.assertEqual(starts[3][2], 2)
        self.assertGreaterEqual(parallel["peak_effective_workers"], 3)
        self.assertEqual(parallel["memory"]["tier"], "healthy")
        self.assertNotIn("memory pressure:", stderr_text)

    def test_healthy_ramp_reaches_higher_concurrency_after_earned_completions(self):
        plan = self._plan([f"H{index}" for index in range(6)])
        lock = threading.Lock()
        active = 0
        max_active = 0
        starts: list[str] = []
        reached_three = threading.Event()

        def acquire(stub):
            nonlocal active, max_active
            with lock:
                active += 1
                max_active = max(max_active, active)
                starts.append(stub["ticker"])
                start_index = len(starts)
                if active >= 3:
                    reached_three.set()
            if start_index == 2:
                time.sleep(0.3)
            elif start_index == 3:
                time.sleep(0.6)
            elif start_index >= 4:
                reached_three.wait(timeout=5.0)
            with lock:
                active -= 1
            return {"analysis": _analysis(stub["ticker"]), "source": "live_analysis", "auto_analyzed": True, "actual_cost_eur": 0.0}

        result, _stderr = self._execute(plan, acquire, workers=4, sampler=_healthy)

        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["parallelization"]["initial_workers"], 1)
        self.assertEqual(max_active, 3)
        self.assertGreaterEqual(result["parallelization"]["peak_effective_workers"], 3)

    def test_banked_rapid_completions_earn_at_most_one_slot(self):
        plan = self._plan([f"B{index}" for index in range(8)])
        lock = threading.Lock()
        active = 0
        completed = 0
        max_active = 0
        starts: list[tuple[str, int, int]] = []

        def acquire(stub):
            nonlocal active, completed, max_active
            with lock:
                active += 1
                max_active = max(max_active, active)
                starts.append((stub["ticker"], completed, active))
                start_index = len(starts)
            if 5 <= start_index <= 7:
                time.sleep(0.7)
            with lock:
                active -= 1
                completed += 1
            return {"analysis": _analysis(stub["ticker"]), "source": "live_analysis", "auto_analyzed": True, "actual_cost_eur": 0.0}

        # A long sample interval lets the first four instant jobs complete and
        # bank credit before the first ramp tick. Resetting credit after that
        # one increase means the banked completions cannot buy further slots
        # on later ticks: launch #7 waits for a blocker completion instead of
        # joining at the next tick as a third concurrent job.
        result, _stderr = self._execute(plan, acquire, workers=8, sampler=_healthy, interval=0.3)

        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["parallelization"]["initial_workers"], 1)
        self.assertEqual(max_active, 2)
        self.assertGreaterEqual(starts[6][1], 5)
        self.assertLessEqual(starts[6][2], 2)

    def test_reduced_tier_earns_slots_up_to_half_cap(self):
        plan = self._plan([f"E{index}" for index in range(6)])
        lock = threading.Lock()
        active = 0
        completed = 0
        max_active = 0
        starts: list[tuple[str, int, int]] = []
        release_second = threading.Event()

        def acquire(stub):
            nonlocal active, completed, max_active
            with lock:
                active += 1
                max_active = max(max_active, active)
                starts.append((stub["ticker"], completed, active))
                start_index = len(starts)
                if start_index >= 3:
                    release_second.set()
            if start_index == 2:
                release_second.wait(timeout=5.0)
            with lock:
                active -= 1
                completed += 1
            return {"analysis": _analysis(stub["ticker"]), "source": "live_analysis", "auto_analyzed": True, "actual_cost_eur": 0.0}

        # 5 GiB of 16 GiB is the reduced tier for 4 requested workers (cap 2):
        # the first completion under reduced telemetry plus a fresh reduced
        # sample earns the second slot, and no third slot is ever earned.
        result, _stderr = self._execute(plan, acquire, workers=4, sampler=lambda: _sample(5.0))

        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["parallelization"]["initial_workers"], 1)
        self.assertEqual(starts[1][1], 1)
        self.assertEqual(starts[1][2], 1)
        self.assertEqual(starts[2][1], 1)
        self.assertEqual(starts[2][2], 2)
        self.assertEqual(max_active, 2)
        memory = result["parallelization"]["memory"]
        self.assertEqual(memory["tier"], "reduced")
        self.assertEqual(memory["memory_cap"], 2)
        self.assertEqual(result["parallelization"]["effective_workers"], 2)
        self.assertEqual(result["parallelization"]["peak_effective_workers"], 2)

    def test_pressure_with_running_work_blocks_further_dispatch_and_warns_once(self):
        plan = self._plan([f"P{index}" for index in range(6)])
        phase = {"pressure": False}

        def sampler():
            return _sample(2.0) if phase["pressure"] else _healthy()

        lock = threading.Lock()
        active = 0
        completed = 0
        starts: list[tuple[str, int, int]] = []

        def acquire(stub):
            nonlocal active, completed
            with lock:
                active += 1
                starts.append((stub["ticker"], completed, active))
                start_index = len(starts)
            if start_index == 2:
                time.sleep(0.2)
            elif start_index == 3:
                phase["pressure"] = True
                time.sleep(0.6)
            with lock:
                active -= 1
                completed += 1
            return {"analysis": _analysis(stub["ticker"]), "source": "live_analysis", "auto_analyzed": True, "actual_cost_eur": 0.0}

        result, stderr_text = self._execute(plan, acquire, workers=4, sampler=sampler)

        self.assertEqual([row["status"] for row in result["issuers"]], ["researched"] * 6)
        # Jobs 2+3 were the earned pair running when pressure flipped; no
        # fourth launch until both finished, and every later launch ran alone
        # under the pressure cap of 1.
        self.assertEqual(starts[2][1], 1)
        self.assertEqual(starts[2][2], 2)
        self.assertEqual(starts[3][1], 3)
        self.assertTrue(all(active_at_start == 1 for _ticker, _done, active_at_start in starts[3:]))
        self.assertEqual(stderr_text.count("[invest] memory pressure:"), 1)
        self.assertIn("requested_workers=4", stderr_text)
        self.assertIn("effective_workers=1", stderr_text)
        self.assertIn("no memory protection", stderr_text)
        parallel = result["parallelization"]
        self.assertEqual(parallel["memory"]["tier"], "pressure")
        self.assertGreaterEqual(parallel["memory_pressure_events"], 1)
        self.assertIn("low_memory_pressure", parallel["low_memory_reason"] or "")
        self.assertEqual(parallel["memory_deferred"], 0)
        self.assertEqual(result["summary"]["deferred_memory"], 0)

    def test_critical_before_any_launch_defers_live_and_preserves_cached(self):
        hit_dir = self.cache / "hit"
        hit_dir.mkdir(parents=True)
        (hit_dir / "analysis.json").write_text(json.dumps(_analysis("HIT", "Hit Co")), encoding="utf-8")
        plan = self._plan(["HIT", "L1", "L2", "L3"])
        called: list[str] = []

        def acquire(stub):
            called.append(stub["ticker"])
            return {"analysis": _analysis(stub["ticker"]), "source": "live_analysis", "auto_analyzed": True, "actual_cost_eur": 0.0}

        result, stderr_text = self._execute(plan, acquire, workers=4, sampler=lambda: _sample(0.5))

        self.assertEqual(called, [])
        rows = self._rows_by_ticker(result)
        self.assertEqual(rows["HIT"]["status"], "cached")
        for ticker in ("L1", "L2", "L3"):
            self.assertEqual(rows[ticker]["status"], "deferred_memory")
            self.assertEqual(rows[ticker]["budget_status"], "deferred_memory")
            self.assertEqual(rows[ticker]["limitation_kind"], "memory_pressure")
            self.assertEqual(rows[ticker]["cost_basis"], "memory_denied_no_spend")
            self.assertEqual(rows[ticker]["actual_cost_eur"], 0.0)
            self.assertIn("critical_low_memory", rows[ticker]["limitation"])
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["stop_reason"], "low_memory")
        self.assertEqual(result["summary"]["deferred_memory"], 3)
        self.assertEqual(result["summary"]["no_spend"]["memory_denied"], 3)
        parallel = result["parallelization"]
        self.assertEqual(parallel["requested_workers"], 4)
        self.assertEqual(parallel["initial_workers"], 0)
        self.assertEqual(parallel["effective_workers"], 0)
        self.assertIn("critical_low_memory", parallel["low_memory_reason"] or "")
        self.assertIn("may exhaust RAM", parallel["memory"]["guarantee"])
        self.assertFalse(parallel["memory"]["inflight_protected"])
        queue = result["resume_state"]["queue"]
        self.assertEqual({queue[ticker]["reason"] for ticker in ("L1", "L2", "L3")}, {"deferred_memory"})
        self.assertIn("critical_low_memory", stderr_text)

    def test_critical_after_running_work_finishes_defers_remaining(self):
        plan = self._plan([f"D{index}" for index in range(6)])
        phase = {"critical": False}

        def sampler():
            return _sample(0.5) if phase["critical"] else _healthy()

        lock = threading.Lock()
        starts: list[str] = []

        def acquire(stub):
            with lock:
                starts.append(stub["ticker"])
                start_index = len(starts)
            if start_index == 2:
                time.sleep(0.2)
            elif start_index == 3:
                phase["critical"] = True
                time.sleep(0.6)
            return {"analysis": _analysis(stub["ticker"]), "source": "live_analysis", "auto_analyzed": True, "actual_cost_eur": 0.0}

        result, stderr_text = self._execute(plan, acquire, workers=4, sampler=sampler)

        # First instant job plus the earned pair were already running when
        # critical flipped; all three finish, nothing else ever starts.
        self.assertEqual(len(starts), 3)
        rows = self._rows_by_ticker(result)
        for ticker in starts:
            self.assertEqual(rows[ticker]["status"], "researched")
        for row in result["issuers"]:
            if row["ticker"] not in starts:
                self.assertEqual(row["status"], "deferred_memory")
                self.assertIn("critical_low_memory", row["limitation"])
                self.assertIn("no memory protection", row["limitation"])
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["stop_reason"], "low_memory")
        self.assertEqual(result["summary"]["deferred_memory"], 3)
        self.assertEqual(stderr_text.count("[invest] memory pressure:"), 1)
        self.assertEqual(result["parallelization"]["memory"]["tier"], "critical")
        self.assertEqual(result["parallelization"]["effective_workers"], 0)

    def test_pressure_resets_ramp_and_recovery_reearns_slots_without_burst(self):
        plan = self._plan([f"R{index}" for index in range(6)])
        phase = {"pressure": False}

        def sampler():
            return _sample(2.0) if phase["pressure"] else _healthy()

        lock = threading.Lock()
        active = 0
        completed = 0
        starts: list[tuple[str, int, int]] = []

        def acquire(stub):
            nonlocal active, completed
            with lock:
                active += 1
                starts.append((stub["ticker"], completed, active))
                start_index = len(starts)
            if start_index == 2:
                time.sleep(0.2)
            elif start_index == 3:
                phase["pressure"] = True
                time.sleep(0.6)
                phase["pressure"] = False
                # Stay running long enough for fresh healthy samples to be
                # observed before this completion is finalized.
                time.sleep(0.05)
            elif start_index == 5:
                time.sleep(0.4)
            with lock:
                active -= 1
                completed += 1
            return {"analysis": _analysis(stub["ticker"]), "source": "live_analysis", "auto_analyzed": True, "actual_cost_eur": 0.0}

        result, _stderr = self._execute(plan, acquire, workers=4, sampler=sampler)

        self.assertEqual([row["status"] for row in result["issuers"]], ["researched"] * 6)
        # Earned pair (starts 2,3) ran when pressure flipped and reset the
        # ramp to the startup cap. Recovery re-earns slots one completion at
        # a time: #4 only starts after #3's post-recovery completion, and #6
        # waits for #4's completion. A stale high-water ramp would have burst
        # #4+#5+#6 together at recovery.
        self.assertEqual(starts[3][1], 3)
        self.assertEqual(starts[5][1], 4)
        self.assertEqual(starts[5][2], 2)
        self.assertTrue(all(active_at_start <= 2 for _ticker, _done, active_at_start in starts[3:]))
        reductions = result["parallelization"]["memory"]["reductions"]
        self.assertTrue(any(item["to"] == 1 for item in reductions))

    def test_budget_plus_memory_reports_low_memory_top_level(self):
        plan = self._plan(["A", "B", "C", "D", "E"])
        costs = {"A": 1.0, "B": 100.0, "C": 1.0, "D": 1.0, "E": 1.0}
        for rank, row in enumerate(plan["issuers"], start=1):
            row["priority_rank"] = rank
            estimated = row.get("estimated") or {}
            estimated["cost_eur"] = costs[row["ticker"]]
            estimated["predicted_cost_eur"] = costs[row["ticker"]]
            row["estimated"] = estimated
        phase = {"mode": "healthy"}

        def sampler():
            if phase["mode"] == "critical":
                return _sample(0.5)
            if phase["mode"] == "pressure":
                return _sample(2.0)
            return _healthy()

        def acquire(stub):
            if stub["ticker"] == "A":
                # Pressure during A caps admission at 1 (no earned slot), so B
                # is budget-deferred and C is then dispatched alone.
                phase["mode"] = "pressure"
                time.sleep(0.2)
            elif stub["ticker"] == "C":
                phase["mode"] = "critical"
                time.sleep(0.3)
            return {"analysis": _analysis(stub["ticker"]), "source": "live_analysis", "auto_analyzed": True, "actual_cost_eur": 0.0}

        result, _stderr = self._execute(plan, acquire, workers=4, sampler=sampler, budget=10.0)

        rows = self._rows_by_ticker(result)
        self.assertEqual(rows["A"]["status"], "researched")
        self.assertEqual(rows["B"]["status"], "deferred_budget")
        self.assertEqual(rows["C"]["status"], "researched")
        self.assertEqual(rows["D"]["status"], "deferred_memory")
        self.assertEqual(rows["E"]["status"], "deferred_memory")
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["stop_reason"], "low_memory")

    def test_dict_sampler_coercion_takes_cgroup_minimum(self):
        def acquire(stub):
            return {"analysis": _analysis(stub["ticker"]), "source": "live_analysis", "auto_analyzed": True, "actual_cost_eur": 0.0}

        def sampler():
            return {
                "mem_total_bytes": 16 * _GIB,
                "mem_available_bytes": 12 * _GIB,
                "cgroup_headroom_bytes": 1 * _GIB,
                "cgroup_limit_bytes": 6 * _GIB,
            }
        result, _stderr = self._execute(self._plan(["M1", "M2"]), acquire, workers=4, sampler=sampler)

        self.assertEqual([row["status"] for row in result["issuers"]], ["researched"] * 2)
        memory = result["parallelization"]["memory"]
        self.assertEqual(memory["effective_available_bytes"], 1 * _GIB)
        self.assertEqual(memory["reference_total_bytes"], 6 * _GIB)
        self.assertEqual(memory["tier"], "pressure")

    def test_sparse_admission_progress_reports_admitted_and_actual_workers(self):
        from invest import progress as progress_module

        plan = self._plan([f"G{index}" for index in range(4)])
        lock = threading.Lock()
        starts: list[str] = []
        release_second = threading.Event()

        def acquire(stub):
            with lock:
                starts.append(stub["ticker"])
                start_index = len(starts)
                if start_index >= 3:
                    release_second.set()
            if start_index == 2:
                release_second.wait(timeout=5.0)
            return {"analysis": _analysis(stub["ticker"]), "source": "live_analysis", "auto_analyzed": True, "actual_cost_eur": 0.0}

        stream = StringIO()
        reporter = progress_module.ProgressReporter(stream, enabled=True, heartbeat_seconds=3600.0)
        with (
            mock.patch("invest.portfolio.research_orchestration._MEMORY_SAMPLE_INTERVAL_SECONDS", 0.01),
            progress_module.use_reporter(reporter),
            progress_module.task("research"),
        ):
            result = execute_research_plan(
                plan,
                offline=False,
                acquire_fn=acquire,
                cache_root=self.cache,
                analyses_dir=self.analyses,
                as_of=AS_OF,
                budget_eur=100.0,
                max_workers=4,
                memory_sampler=_healthy,
            )

        self.assertEqual(result["status"], "complete")
        text = stream.getvalue()
        admission_lines = [line for line in text.splitlines() if "research admission:" in line]
        self.assertTrue(any("admitted=1/4" in line and "actual_workers=1" in line for line in admission_lines), text)
        self.assertTrue(any("actual_workers=2" in line for line in admission_lines), text)
        self.assertTrue(any("admitted=4/4" in line for line in admission_lines), text)
        self.assertLessEqual(len(admission_lines), 8)

    def test_no_telemetry_fallback_completes_without_memory_deferral(self):
        def acquire(stub):
            return {"analysis": _analysis(stub["ticker"]), "source": "live_analysis", "auto_analyzed": True, "actual_cost_eur": 0.0}

        result, stderr_text = self._execute(self._plan([f"N{index}" for index in range(4)]), acquire, workers=8, sampler=lambda: None)
        self.assertEqual([row["status"] for row in result["issuers"]], ["researched"] * 4)
        self.assertEqual(result["summary"]["deferred_memory"], 0)
        self.assertFalse(result["parallelization"]["memory"]["supported"])
        self.assertEqual(result["parallelization"]["memory"]["tier"], "unknown")
        self.assertIsNone(result["parallelization"]["low_memory_reason"])
        self.assertNotIn("memory pressure:", stderr_text)

        def exploding_sampler():
            raise RuntimeError("no telemetry")

        serial_result, serial_stderr = self._execute(
            self._plan(["N9", "N10"]), acquire, workers=1, sampler=exploding_sampler
        )
        self.assertEqual([row["status"] for row in serial_result["issuers"]], ["researched"] * 2)
        self.assertNotIn("memory pressure:", serial_stderr)

    def test_serial_path_critical_defers_without_launching_and_pressure_proceeds(self):
        called: list[str] = []

        def acquire(stub):
            called.append(stub["ticker"])
            return {"analysis": _analysis(stub["ticker"]), "source": "live_analysis", "auto_analyzed": True, "actual_cost_eur": 0.0}

        critical_result, _stderr = self._execute(self._plan(["C1", "C2"]), acquire, workers=1, sampler=lambda: _sample(0.5))
        self.assertEqual(called, [])
        self.assertEqual([row["status"] for row in critical_result["issuers"]], ["deferred_memory"] * 2)
        self.assertEqual(critical_result["parallelization"]["requested_workers"], 1)
        self.assertEqual(critical_result["parallelization"]["effective_workers"], 0)

        pressure_result, _stderr2 = self._execute(self._plan(["C3", "C4"]), acquire, workers=1, sampler=lambda: _sample(2.0))
        self.assertEqual(len(called), 2)
        self.assertEqual([row["status"] for row in pressure_result["issuers"]], ["researched"] * 2)


if __name__ == "__main__":
    unittest.main()
