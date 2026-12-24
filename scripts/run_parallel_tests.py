#!/usr/bin/env python3
"""Parallel test runner (stdlib only).

Runs each ``tests/**.py`` test module in its own interpreter across N workers,
using a work-stealing thread pool (each thread only waits on a subprocess, so no
GIL contention). Modules that spawn the real CLI with ``cwd=ROOT`` and may touch
the repo-relative ``.cache/invest`` default are run one-at-a-time in a serial
phase to avoid shared-state collisions; everything else runs in parallel.

The outer ``scripts/run-tests.sh`` still holds the cross-agent ``flock`` — this
runner never takes its own lock, so a second launch simply waits for the first.

Usage:
    scripts/run-tests.sh .venv/bin/python scripts/run_parallel_tests.py -j 4
    .venv/bin/python scripts/run_parallel_tests.py -j 4 -k allocation
"""

from __future__ import annotations

import argparse
import concurrent.futures
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests"

# Modules that shell out to the real CLI with cwd=ROOT (and some use the repo-relative
# .cache/invest default), so they are serialized rather than run concurrently.
SERIAL = {
    "tests.cases.test_cli",
    "tests.cases.test_coverage_and_report",
    "tests.allocation.test_allocation_cli",
    "tests.portfolio.test_portfolio",
    "tests.dependencies.test_dependencies",
    "tests.dependencies.test_dependency_research",
    "tests.valuation.test_valuation_real_cases",
}


def discover(pattern: str) -> list[tuple[str, str]]:
    """Return (dotted_module, source_path) for every test module, including subfolders."""
    found = []
    for path in sorted(TESTS.rglob(pattern)):
        if path.name == "__init__.py" or "__pycache__" in path.parts:
            continue
        rel = path.relative_to(ROOT).with_suffix("")
        found.append((".".join(rel.parts), path))
    return found


def _env(worker_tmp: str) -> dict:
    env = os.environ.copy()
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(ROOT / "src") + (os.pathsep + existing if existing else "")
    env["PYTHONDONTWRITEBYTECODE"] = "1"  # no __pycache__ write races across workers
    env["TMPDIR"] = worker_tmp
    return env


def run_one(module: str, worker_tmp: str) -> tuple[str, int, float, str]:
    started = time.monotonic()
    proc = subprocess.run(
        [sys.executable, "-m", "unittest", module],
        cwd=ROOT,
        env=_env(worker_tmp),
        text=True,
        capture_output=True,
        check=False,
    )
    return module, proc.returncode, time.monotonic() - started, proc.stdout + proc.stderr


def _report(result: tuple[str, int, float, str]) -> bool:
    module, code, elapsed, output = result
    status = "ok" if code == 0 else "FAIL"
    print(f"[{status:4}] {elapsed:6.2f}s {module}", flush=True)
    if code != 0:
        print(output, flush=True)
    return code == 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-j", "--jobs", type=int, default=max(4, os.cpu_count() or 4), help="worker count (default: one per CPU, at least 4)")
    parser.add_argument("-k", default=None, help="only run modules whose dotted name contains this")
    parser.add_argument("-p", "--pattern", default="test_*.py")
    args = parser.parse_args()

    modules = [(m, p) for m, p in discover(args.pattern) if not args.k or args.k in m]
    serial = [m for m, _ in modules if m in SERIAL]
    parallel = [m for m, _ in modules if m not in SERIAL]
    # Longest-first scheduling improves balance; discovery order is fine within a tier.
    parallel.sort()

    wall = time.monotonic()
    ok = True
    with tempfile.TemporaryDirectory(prefix="invest-tests-") as base:
        temps = []
        for i in range(max(1, args.jobs)):
            path = Path(base) / f"w{i}"
            path.mkdir(parents=True, exist_ok=True)
            temps.append(str(path))

        # The CLI group (SERIAL) shares the repo-relative default cache, so its members run
        # one-at-a-time — but in their own lane, overlapped with the parallel lane so their
        # wall time hides behind the bulk of the suite instead of being tacked on the end.
        serial_tmp = str(Path(base) / "serial")
        Path(serial_tmp).mkdir(parents=True, exist_ok=True)

        def _run_serial_lane() -> bool:
            lane_ok = True
            for module in serial:
                lane_ok = _report(run_one(module, serial_tmp)) and lane_ok
            return lane_ok

        with concurrent.futures.ThreadPoolExecutor(max_workers=max(2, args.jobs)) as pool:
            serial_future = pool.submit(_run_serial_lane) if serial else None
            parallel_futures = [pool.submit(run_one, m, temps[i % len(temps)]) for i, m in enumerate(parallel)]
            for fut in concurrent.futures.as_completed(parallel_futures):
                ok = _report(fut.result()) and ok
            if serial_future is not None:
                ok = serial_future.result() and ok

    total = len(modules)
    print(f"\nRan {total} modules in {time.monotonic() - wall:.1f}s with {args.jobs} workers — {'OK' if ok else 'FAILURES'}", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
