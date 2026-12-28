#!/usr/bin/env python3
"""Parallel test runner (stdlib only).

Runs each ``tests/**.py`` test module in its own interpreter across N workers,
using a work-stealing thread pool (each thread only waits on a subprocess, so no
GIL contention). Every worker gets a private ``TMPDIR`` and ``INVEST_CACHE_DIR``
so modules that shell out to the real CLI never share the repo-relative cache.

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
    env["INVEST_CACHE_DIR"] = str(Path(worker_tmp) / "cache")  # isolate the shared cache dir
    env["INVEST_REPORT_DIR"] = str(Path(worker_tmp) / "reports")  # isolate persisted CLI report outputs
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

    parallel = [m for m, _ in discover(args.pattern) if not args.k or args.k in m]
    parallel.sort()

    wall = time.monotonic()
    ok = True
    with tempfile.TemporaryDirectory(prefix="invest-tests-") as base:
        temps = []
        for i in range(max(1, args.jobs)):
            path = Path(base) / f"w{i}"
            path.mkdir(parents=True, exist_ok=True)
            temps.append(str(path))

        with concurrent.futures.ThreadPoolExecutor(max_workers=max(2, args.jobs)) as pool:
            futures = [pool.submit(run_one, m, temps[i % len(temps)]) for i, m in enumerate(parallel)]
            for fut in concurrent.futures.as_completed(futures):
                ok = _report(fut.result()) and ok

    total = len(parallel)
    print(f"\nRan {total} modules in {time.monotonic() - wall:.1f}s with {args.jobs} workers — {'OK' if ok else 'FAILURES'}", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
