#!/usr/bin/env python3
"""Build the Milestone 7.5.6 integrated portfolio report offline and record a checkpoint summary."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "docs" / "audit"))

import m7_5_6_common as common  # noqa: E402

DEFAULT_SNAPSHOT = ROOT / ".cache" / "rebuild" / "portfolio" / "m7_5_6" / "baseline" / "portfolio_snapshot.json"
DEFAULT_MARKET = ROOT / ".cache" / "reports" / "market_data.json"
DEFAULT_OUT = ROOT / ".cache" / "reports" / "portfolio" / "7_5_6"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", default=str(DEFAULT_SNAPSHOT))
    parser.add_argument("--market-data", default=str(DEFAULT_MARKET))
    parser.add_argument("--out-dir", default=str(DEFAULT_OUT))
    parser.add_argument("--as-of", default="2026-12-26T19:20:00Z")
    parser.add_argument("--checkpoint", default="F")
    args = parser.parse_args()
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    command = [
        sys.executable,
        "-m",
        "invest",
        "portfolio",
        "analyze",
        "--portfolio",
        args.snapshot,
        "--market-data",
        args.market_data,
        "--offline",
        "--as-of",
        args.as_of,
        "--out-dir",
        str(out_dir),
        "--format",
        "text",
    ]
    env = {**os.environ, "INVEST_OFFLINE": "1"}
    proc = subprocess.run(command, cwd=ROOT, env=env, text=True, capture_output=True, check=False)
    if proc.returncode != 0:
        print(proc.stderr[-2000:])
        raise SystemExit(proc.returncode)
    report_path = out_dir / "portfolio-analyze.json"
    report = common.read_json(report_path, {})
    analysis = common.build_private_analysis(report, include_acquisition=True)
    matrix = analysis["readiness"]
    summary = matrix["summary"]
    valuations = analysis["valuations"]
    dependencies = analysis["dependencies"]
    checkpoint_dir = common.EXP / "checkpoints" / args.checkpoint
    checkpoint_dir.mkdir(parents=True, exist_ok=True)
    summary_payload = {
        "checkpoint": args.checkpoint,
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "report_sha256": hashlib.sha256(report_path.read_bytes()).hexdigest(),
        "report_dir": str(out_dir.relative_to(ROOT)),
        "metrics": {
            "documents": {
                "full_research": summary["documents_full_research"],
                "statements_only": summary["documents_statements_only"],
                "missing": summary["documents_missing"],
            },
            "research_eligible_issuers": summary["research_eligible_issuers"],
            "usable_financial_statements": summary["with_statements_usable"],
            "guidance_evidence_issuers": summary["with_guidance"],
            "independent_forecast_issuers": summary["with_independent_forecast"],
            "peer_comparison_issuers": summary["with_peers"],
            "publishable_valuations": valuations["publishable_count"],
            "publishable_valuation_nav_share": valuations["publishable_nav_share_research_eligible"],
            "allocation_eligible_issuers": valuations["allocation_eligibility_count"],
            "quantified_dependency_issuers": dependencies["with_quantified_dependencies"],
            "quantified_dependency_nav_share": dependencies["quantified_issuers_weight_share"],
            "classification_issue_count": len(summary["classification_issues"]),
            "root_cause_counts": summary["root_cause_counts"],
        },
    }
    common.write_json(checkpoint_dir / "summary.json", summary_payload)
    # Copy the private report outputs into the checkpoint directory for immutable comparison.
    for name in ("portfolio-analyze.json", "portfolio-analyze.md", "portfolio-analyze.xlsx"):
        source = out_dir / name
        if source.exists():
            (checkpoint_dir / name).write_bytes(source.read_bytes())
    # Build the private consolidated research dossier from the rebuilt report and cached documents.
    try:
        import json as _json

        from m7_5_6_build_dossier import build_dossier, render_markdown  # local audit helper

        dossier = build_dossier(report)
        (out_dir / "investment_research_dossier.json").write_text(_json.dumps(dossier, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        (out_dir / "investment_research_dossier.md").write_text(render_markdown(dossier), encoding="utf-8")
        summary_payload["dossier_company_count"] = dossier.get("company_count")
    except Exception as exc:  # pragma: no cover - dossier is supplementary private output
        summary_payload["dossier_error"] = f"{type(exc).__name__}: {exc}"
    common.write_json(checkpoint_dir / "summary.json", summary_payload)
    print(json.dumps(summary_payload["metrics"], indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
