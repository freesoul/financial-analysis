#!/usr/bin/env python3
"""Generate immutable per-checkpoint summaries (A–F) for Milestone 7.5.5."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "docs" / "audit"))

import m7_5_5_common as common  # noqa: E402

EXP = common.EXP
CHECKPOINTS = EXP / "checkpoints"


def _metrics_from_analysis(analysis: dict) -> dict:
    summary = analysis["readiness"]["summary"]
    eligible_rows = analysis["readiness"]["eligible_rows"]
    total_weight = sum(float(row.get("value_base_eur") or 0.0) for row in eligible_rows) or 1.0
    covered = {
        "financial_statements": [row for row in eligible_rows if row["statement_usable"]],
        "interim_ttm_usable": [row for row in eligible_rows if row["ttm_ready"] or row["interim_available"]],
        "company_research": [row for row in eligible_rows if row["mode"] == "full_research"],
        "business_model": [row for row in eligible_rows if row["business_model_present"]],
        "management_governance_evidence": [row for row in eligible_rows if row["management_evidence_present"]],
        "guidance_evidence": [row for row in eligible_rows if row["guidance_evidence_count"] > 0],
        "independent_forecast": [row for row in eligible_rows if row["independent_forecast_present"]],
        "peer_comparison": [row for row in eligible_rows if row["peer_count"] > 0],
        "independent_valuation": [row for row in eligible_rows if row["independent_valuation_present"]],
        "publishable_valuation": [row for row in eligible_rows if row["publication_evidence"]["publishable"]],
        "company_specific_expected_return": [row for row in eligible_rows if row["expected_return_company_specific"]],
        "allocation_eligibility": [row for row in eligible_rows if row["allocation_eligibility"] == "available"],
        "purchase_eligibility": [row for row in eligible_rows if row["purchase_eligibility"] == "available"],
        "quantified_dependencies": [row for row in eligible_rows if row["dependencies_quantitative_edges"] > 0],
    }
    coverage = {}
    for key, rows in covered.items():
        coverage[key] = {
            "issuers": len(rows),
            "share_of_eligible_issuers": len(rows) / len(eligible_rows) if eligible_rows else 0.0,
            "nav_share_of_research_eligible": sum(float(row.get("value_base_eur") or 0.0) for row in rows) / total_weight,
        }
    return {
        "research_eligible_issuers": summary["research_eligible_issuers"],
        "research_eligible_nav": summary["research_eligible_nav"],
        "documents": {
            "full_research": summary["documents_full_research"],
            "statements_only": summary["documents_statements_only"],
            "missing": summary["documents_missing"],
        },
        "coverage": coverage,
        "root_cause_counts": summary["root_cause_counts"],
        "publishable_valuation_count": analysis["valuations"]["publishable_count"],
        "publishable_valuation_nav_share": analysis["valuations"]["publishable_nav_share_research_eligible"],
        "allocation_eligibility_count": analysis["valuations"]["allocation_eligibility_count"],
        "valuation_high_gap_count_ge_40pct": analysis["valuations"]["high_gap_count_ge_40pct"],
        "valuation_currency_mismatch_count": analysis["valuations"]["valuation_currency_mismatch_count"],
        "quantified_dependencies_issuers": analysis["dependencies"]["with_quantified_dependencies"],
        "quantified_dependencies_weight_share": analysis["dependencies"]["quantified_issuers_weight_share"],
        "macro_status": analysis["macro"]["status"],
        "macro_as_of": analysis["macro"]["as_of"],
        "verified_observations_generated": 0,
        "verified_claims_resolved": 0,
        "conclusions_changed": 0,
        "caveats": [
            "Coverage counts instruments/issuers as classified by the production report; unsupported statements-only documents are not treated as research done.",
            "Publishable valuation permission is not allocation eligibility; all publishable issuers remain manual-review limited.",
        ],
    }


def _actions_for_checkpoint(letter: str) -> list[dict]:
    order = {"A": 0, "B": 1, "C": 2, "D": 3, "E": 4, "F": 5}
    rows = []
    actions_dir = EXP / "ai_actions"
    if not actions_dir.exists():
        return rows
    for path in sorted(actions_dir.glob("*.json")):
        if path.name.startswith("checkpoint_"):
            continue
        payload = common.read_json(path, {}) or {}
        cp = payload.get("checkpoint")
        if cp in order and order[cp] <= order[letter]:
            result = payload.get("result") or {}
            findings = result.get("findings") or []
            facts = [item for item in findings if isinstance(item, dict) and item.get("claim_type") == "fact"]
            inferences = [item for item in findings if isinstance(item, dict) and item.get("claim_type") == "inference"]
            unknowns = [item for item in findings if isinstance(item, dict) and item.get("claim_type") == "unknown"]
            rows.append(
                {
                    "action_id": payload.get("action_id"),
                    "checkpoint": cp,
                    "ticker": payload.get("ticker"),
                    "question": payload.get("question"),
                    "status": payload.get("status"),
                    "cost_eur": float(payload.get("cost_eur") or 0.0),
                    "findings_total": len(findings),
                    "verified_fact_findings": len(facts),
                    "inference_findings": len(inferences),
                    "unknown_findings": len(unknowns),
                    "supported_conclusions": result.get("supported_conclusions") or [],
                    "unresolved_questions": result.get("unresolved_questions") or [],
                    "contradicting_evidence": result.get("contradicting_evidence") or [],
                    "proposed_next_checks": result.get("proposed_next_checks") or [],
                    "materiality": result.get("materiality"),
                    "evidence_ids": payload.get("evidence_ids") or [],
                    "prompt_version": payload.get("prompt_version"),
                    "model": payload.get("model"),
                    "result": result,
                }
            )
    return rows


def _actual_ledger_costs_by_action() -> dict[str, float]:
    ledger = ROOT / ".cache" / "invest" / "ai" / "usage" / "ledger.jsonl"
    by_action: dict[str, float] = {}
    if not ledger.exists():
        return by_action
    for line in ledger.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        stage = str(row.get("stage") or "")
        if not stage.startswith("m755:"):
            continue
        parts = stage.split(":")
        action_id = parts[1] if len(parts) > 1 else ""
        if action_id:
            by_action[action_id] = by_action.get(action_id, 0.0) + float(row.get("cost_eur") or 0.0)
    return by_action


def build_summary(letter: str, *, report_path: Path | None = None, elapsed_seconds: float | None = None, notes: list[str] | None = None) -> dict:
    report = common.read_json(report_path, {}) if report_path else common.load_report(letter)
    analysis = common.build_private_analysis(report, include_acquisition=(letter != "A"))
    manifest = common.load_manifest()
    baseline = float(((manifest.get("budget") or {}).get("baseline_ledger") or {}).get("total_cost_eur_all_history") or 0.0)
    actions = _actions_for_checkpoint(letter)
    action_cost = round(sum(row["cost_eur"] for row in actions), 6)
    actual_by_action = _actual_ledger_costs_by_action()
    order_letters = ("A", "B", "C", "D", "E", "F")
    actual_incremental = round(
        sum(cost for action_id, cost in actual_by_action.items() if any(action_id == row["action_id"] and row["checkpoint"] == letter for row in actions)),
        6,
    )
    actual_cumulative = round(
        sum(cost for action_id, cost in actual_by_action.items() if any(action_id == row["action_id"] and order_letters.index(row["checkpoint"]) <= order_letters.index(letter) for row in actions)),
        6,
    )
    acquisition = common.read_json(EXP / "acquisition" / "summary.json", {}) or {}
    acquisition_cost = float(acquisition.get("paid_cost_eur") or 0.0)
    warm = common.read_json(EXP / "warm_cache.json", {}) or {}
    checkpoint_actions = [row for row in actions if row["checkpoint"] == letter]
    metrics = _metrics_from_analysis(analysis)
    metrics["verified_observations_generated"] = (
        int(acquisition.get("verified_observations_generated") or 0) if letter == "B" else (sum(row["verified_fact_findings"] for row in checkpoint_actions) if letter in {"C", "D", "E", "F"} else 0)
    )
    metrics["verified_claims_resolved"] = sum(len(row["supported_conclusions"]) for row in checkpoint_actions)
    metrics["conclusions_changed"] = sum(
        1
        for row in checkpoint_actions
        if any(
            keyword in " ".join(row["supported_conclusions"]).lower() for keyword in ("unsupported", "contradict", "revise", "reject", "insufficient", "cannot conclude", "overstated", "understated")
        )
    )
    summary = {
        "schema": "m7_5_5_checkpoint_summary_v1",
        "checkpoint": letter,
        "generated_at_utc": common.now_utc(),
        "analytical_cutoff_utc": manifest.get("analytical_cutoff_utc"),
        "cost": {
            "incremental_ai_eur": round(sum(row["cost_eur"] for row in actions if row["checkpoint"] == letter), 6),
            "cumulative_ai_eur": action_cost,
            "incremental_ai_actual_ledger_eur": actual_incremental,
            "cumulative_ai_actual_ledger_eur": actual_cumulative,
            "incremental_data_acquisition_eur": 0.0 if not acquisition else acquisition_cost if letter == "B" else 0.0,
            "cumulative_incremental_spend_eur": round(actual_cumulative + (acquisition_cost if letter in {"B", "C", "D", "E", "F"} else 0.0), 6),
            "cumulative_incremental_vs_baseline_eur": round(common.ledger_total() - baseline, 6),
            "baseline_ledger_eur": baseline,
            "warm_cache_incremental_ai_eur": warm.get("incremental_ai_eur"),
            "cache_hit_reduction": warm.get("cached_replay_saving_eur"),
            "note": "Action-recorded and actual-ledger costs differ where failed/truncated or replaced attempts were paid; both are retained transparently.",
        },
        "time": {
            "elapsed_seconds": elapsed_seconds,
            "note": "Wall-clock for the checkpoint step; individual action timings are recorded in usage call records.",
        },
        "metrics": metrics,
        "incremental_ai_actions": checkpoint_actions,
        "cumulative_ai_actions": actions,
        "acquisition": acquisition if letter in {"B", "C", "D", "E", "F"} else None,
        "notes": notes or [],
    }
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoint", choices=("A", "B", "C", "D", "E", "F"), required=True)
    parser.add_argument("--report", default=None)
    parser.add_argument("--elapsed", type=float, default=None)
    parser.add_argument("--note", action="append", default=None)
    args = parser.parse_args()
    started = time.monotonic()
    summary = build_summary(args.checkpoint, report_path=Path(args.report) if args.report else None, elapsed_seconds=args.elapsed, notes=args.note)
    path = CHECKPOINTS / args.checkpoint / "summary.json"
    common.write_json(path, summary)
    print(
        json.dumps(
            {
                "checkpoint": args.checkpoint,
                "summary": str(path),
                "elapsed_build_s": round(time.monotonic() - started, 2),
                "cost": summary["cost"],
                "coverage": {k: v["issuers"] for k, v in summary["metrics"]["coverage"].items()},
            },
            indent=2,
        )[:2500]
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
