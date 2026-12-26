#!/usr/bin/env python3
"""Run Milestone 7.5.6 component tests by work package and record sanitized results."""

from __future__ import annotations

import json
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / ".cache" / "rebuild" / "portfolio" / "m7_5_6" / "component_testing_results.json"
GROUPS = {
    "WP1_classification": [
        "tests.analysis.test_m7_5_6_classification",
        "tests.analysis.test_m7_5_6_classification_revalidation",
        "tests.analysis.test_classification",
        "tests.company.test_company_intelligence",
    ],
    "WP2_claims": [
        "tests.analysis.test_m7_5_6_claim_evidence",
        "tests.analysis.test_m7_5_6_revalidation_integration",
        "tests.analysis.test_m7_5_6_short_term_investments_absence",
        "tests.analysis.test_m7_5_2b_correctness",
        "tests.analysis.test_m7_5_2b_reconciliation_claims",
    ],
    "WP3_WP4_expected_returns": [
        "tests.portfolio.test_m7_5_6_expected_returns",
        "tests.analysis.test_m7_5_6_distributions",
        "tests.portfolio.test_m7_4_returns",
        "tests.dev.test_stages",
    ],
    "WP5_WP6_WP7_adversarial": [
        "tests.analysis.test_m7_5_6_adversarial_validation",
        "tests.analysis.test_m7_5_6_eligibility_explanations",
        "tests.portfolio.test_m7_5_6_explanations",
        "tests.analysis.test_generic_analysis",
        "tests.portfolio.test_m7_4_eligibility",
    ],
    "WP8_WP11_operating_conditions": [
        "tests.analysis.test_m7_5_6_operating_extraction",
        "tests.analysis.test_m7_5_6_operating_pipeline",
        "tests.analysis.test_m7_5_6_dependencies",
        "tests.analysis.test_m7_5_6_share_units",
        "tests.conditions.test_m7_5_6_conditions",
        "tests.conditions.test_conditions",
    ],
}


def main() -> int:
    results = {"schema": "m7_5_6_component_testing_v1", "generated_at_utc": datetime.now(UTC).isoformat(), "groups": {}}
    ok = True
    for group, modules in GROUPS.items():
        missing = [module for module in modules if not (ROOT / (module.replace(".", "/") + ".py")).exists() and not (ROOT / (module.replace(".", "/") / "__init__.py")).exists()]
        modules = [module for module in modules if module not in missing]
        started = time.monotonic()
        proc = subprocess.run(
            ["scripts/run-tests.sh", "uv", "run", "python", "-m", "unittest", *modules],
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=False,
        )
        elapsed = round(time.monotonic() - started, 2)
        tail = (proc.stderr or proc.stdout)[-2000:]
        results["groups"][group] = {
            "modules": modules,
            "missing_modules": missing,
            "returncode": proc.returncode,
            "elapsed_seconds": elapsed,
            "output_tail": tail,
        }
        ok = ok and proc.returncode == 0
        print(f"{group}: rc={proc.returncode} {elapsed}s {tail.strip().splitlines()[-1] if tail.strip() else ''}")
    # Benchmark evaluation script
    bench = subprocess.run([sys.executable, "docs/audit/m7_5_6_adversarial_benchmark.py"], cwd=ROOT, text=True, capture_output=True, check=False)
    results["adversarial_benchmark"] = {"returncode": bench.returncode, "output_tail": (bench.stdout or bench.stderr)[-1000:]}
    ok = ok and bench.returncode == 0
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(results, indent=2) + "\n")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
