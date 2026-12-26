#!/usr/bin/env python3
"""Milestone 7.5.5 WP21 — warm-cache incremental replay experiment.

Replays already-paid validated AI actions through the normal local result-cache
path and re-runs the frozen checkpoint-A portfolio report offline. No cache is
deleted; no external request or paid AI call is permitted (cache miss -> failure).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "docs" / "audit"))

import m7_5_5_common as common  # noqa: E402
import m7_5_5_research_actions as actions_lib  # noqa: E402

EXP = common.EXP
ACTIONS_DIR = EXP / "ai_actions"
OUT_PATH = EXP / "warm_cache.json"


def replay_actions() -> list[dict]:
    manifest = common.load_manifest()
    cutoff = manifest.get("analytical_cutoff_utc")
    from invest.company.ai import OpenAIClient  # local import
    from invest.dev.offline import offline_env, offline_http  # local import

    specs = {action["action_id"]: action for action in actions_lib.ACTION_SPECS}
    rows = []
    for path in sorted(ACTIONS_DIR.glob("*.json")):
        if path.name.startswith("checkpoint_"):
            continue
        record = common.read_json(path, {}) or {}
        action_id = record.get("action_id")
        if record.get("status") != "completed" or action_id not in specs:
            continue
        evidence = record.get("evidence_records") or []
        if not evidence:
            rows.append(
                {
                    "action_id": action_id,
                    "status": "skipped_no_evidence_snapshot",
                    "reason": "first-run evidence snapshot was not persisted; exact prompt cannot be reconstructed safely",
                    "warm_cost_eur": 0.0,
                }
            )
            continue
        spec = specs[action_id]
        prompt = actions_lib.action_prompt(spec, evidence)
        prompt_sha = actions_lib._sha(actions_lib.SYSTEM_PROMPT + "\n" + prompt)  # pylint: disable=protected-access
        if prompt_sha != record.get("prompt_sha256"):
            rows.append(
                {
                    "action_id": action_id,
                    "status": "skipped_prompt_changed",
                    "reason": "stored evidence + current prompt builder do not reproduce the first-run prompt hash",
                    "first_run_prompt_sha256": record.get("prompt_sha256"),
                    "reconstructed_prompt_sha256": prompt_sha,
                    "warm_cost_eur": 0.0,
                }
            )
            continue
        allowed = {item["evidence_id"] for item in evidence}
        cold_cost = float(record.get("cost_eur") or 0.0)
        call_records = ((record.get("usage") or {}).get("call_records")) or []
        cold_latency_ms = sum(float(item.get("latency_ms") or 0.0) for item in call_records) or None
        with offline_env():
            client = OpenAIClient(
                api_key="offline-placeholder",
                budget_eur=5.0,
                http=offline_http(ROOT / ".cache" / "invest" / "ai"),
                cache_dir=ROOT / ".cache" / "invest" / "ai",
                usage_root=EXP / "warm_usage",
                result_cache_root=ROOT / ".cache" / "invest",
                prompt_cache_key="m755_targeted_research",
            )
            client.as_of_cutoff = cutoff
            started = time.perf_counter()
            try:
                payload = client.chat_json(
                    actions_lib.ROLE,
                    actions_lib.SYSTEM_PROMPT,
                    prompt,
                    max_output_tokens=int(spec.get("max_output_tokens") or 6000),
                    prompt_version=actions_lib.PROMPT_VERSION,
                    validate=actions_lib.validator_for(allowed),
                    stage=f"m755:warm:{action_id}",
                    ticker=spec["ticker"],
                )
                elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
                usage = client.usage_summary()
                identical = payload == record.get("result")
                rows.append(
                    {
                        "action_id": action_id,
                        "ticker": spec["ticker"],
                        "status": "warm_replay_ok" if identical else "warm_replay_output_differs",
                        "prompt_sha256": prompt_sha,
                        "first_run_cost_eur": cold_cost,
                        "first_run_latency_ms": cold_latency_ms,
                        "warm_cost_eur": round(float(usage.get("estimated_cost_eur") or 0.0), 6),
                        "warm_latency_ms": elapsed_ms,
                        "cached_calls": usage.get("cached_calls"),
                        "local_cache_calls": usage.get("local_cache_calls"),
                        "provider_prompt_cache_calls": usage.get("provider_prompt_cache_calls"),
                        "cache_source": (usage.get("call_records") or [{}])[0].get("cache_source"),
                        "output_identical": identical,
                        "saving_eur": round(cold_cost - float(usage.get("estimated_cost_eur") or 0.0), 6),
                    }
                )
            except Exception as exc:  # pylint: disable=broad-except
                rows.append(
                    {
                        "action_id": action_id,
                        "ticker": spec["ticker"],
                        "status": "warm_replay_failed",
                        "error": f"{type(exc).__name__}: {exc}",
                        "warm_cost_eur": 0.0,
                    }
                )
    return rows


def replay_checkpoint_report() -> dict:
    out_dir = EXP / "checkpoints" / "A_warm"
    out_dir.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, INVEST_OFFLINE="1")
    command = [
        sys.executable,
        "-m",
        "invest",
        "portfolio",
        "analyze",
        "--offline",
        "--as-of",
        "2026-12-26",
        "--market-data",
        ".cache/reports/market_data.json",
        "--out-dir",
        str(out_dir),
        "--cache-dir",
        ".cache/invest/analyze",
        "--analyses-dir",
        ".cache/reports/research",
        "--format",
        "json",
        "--output",
        str(out_dir / "stdout.json"),
    ]
    started = time.perf_counter()
    proc = subprocess.run(command, cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, check=False, timeout=240)
    elapsed = round(time.perf_counter() - started, 2)
    initial = common.read_json(EXP / "checkpoints" / "A" / "portfolio-analyze.json", {}) or {}
    warm = common.read_json(out_dir / "portfolio-analyze.json", {}) or {}
    initial_summary = initial.get("summary") or {}
    warm_summary = warm.get("summary") or {}

    def _publishable(report: dict) -> int:
        return sum(1 for assessment in (report.get("security_assessments") or []) if (assessment.get("publication_evidence") or {}).get("publishable"))

    return {
        "status": "ok" if proc.returncode == 0 else "failed",
        "returncode": proc.returncode,
        "warm_wall_seconds": elapsed,
        "first_run_wall_seconds_approx": 24.0,
        "first_run_wall_seconds_note": "Approximate interval from manifest freeze to checkpoint-A report file timestamp; included prompt/tool overhead.",
        "ai_calls": 0,
        "incremental_ai_eur": 0.0,
        "summary_identical": initial_summary == warm_summary,
        "publishable_valuation_count": {"initial": _publishable(initial), "warm": _publishable(warm)},
        "output_initial_sha256": common.sha256_file(EXP / "checkpoints" / "A" / "portfolio-analyze.json") if (EXP / "checkpoints" / "A" / "portfolio-analyze.json").exists() else None,
        "output_warm_sha256": common.sha256_file(out_dir / "portfolio-analyze.json") if (out_dir / "portfolio-analyze.json").exists() else None,
        "stderr_tail": proc.stderr[-500:],
        "notes": "Byte-identical report hashes are not required because generated_at timestamps may change; summary and publishable counts are compared.",
    }


def main() -> int:
    started = time.perf_counter()
    actions = replay_actions()
    report_replay = replay_checkpoint_report()
    replayed = [row for row in actions if row.get("status") == "warm_replay_ok"]
    result = {
        "schema": "m7_5_5_warm_cache_v1",
        "generated_at_utc": common.now_utc(),
        "method": "Exact stored prompts replayed through OpenAIClient with offline HTTP transport and normal local AIConclusionCache (result cache); production checkpoint A report re-run offline on frozen inputs. No shared cache was deleted. Cache miss would raise OfflineViolation rather than call live.",
        "cache_layers": {
            "local_ai_result_cache": "Exact model/role/prompt_version/system/user/controls/cutoff hash; zero-cost hit independent of HTTP TTL; used in warm replay.",
            "local_http_body_cache": "Recorded provider HTTP bodies under .cache/invest/ai and .cache/invest/analyze; reused by production offline replay.",
            "provider_prompt_cache": "Provider-side prefix/token cache on billed live calls; not assumed in this experiment and distinct from local result cache.",
            "derived_caches": "Portfolio integrated report and analysis matrices; recomputed offline from frozen snapshot and cached documents at zero AI.",
        },
        "actions_replayed": len(actions),
        "actions_replayed_successfully": len(replayed),
        "actions_cost_eur_first_run": round(sum(float(row.get("first_run_cost_eur") or 0.0) for row in actions), 6),
        "incremental_ai_eur": round(sum(float(row.get("warm_cost_eur") or 0.0) for row in actions), 6),
        "cached_replay_saving_eur": round(sum(float(row.get("saving_eur") or 0.0) for row in replayed), 6),
        "local_cache_calls": sum(int(row.get("local_cache_calls") or 0) for row in actions),
        "provider_prompt_cache_calls": sum(int(row.get("provider_prompt_cache_calls") or 0) for row in actions),
        "all_outputs_identical": all(row.get("output_identical") for row in replayed) if replayed else False,
        "action_warm_latency_ms_total": round(sum(float(row.get("warm_latency_ms") or 0.0) for row in actions), 2),
        "action_first_run_latency_ms_total": round(sum(float(row.get("first_run_latency_ms") or 0.0) for row in actions), 2),
        "action_rows": actions,
        "production_report_warm_replay": report_replay,
        "elapsed_seconds": round(time.perf_counter() - started, 2),
    }
    common.write_json(OUT_PATH, result)
    print(json.dumps({k: v for k, v in result.items() if k not in {"action_rows", "method", "cache_layers", "production_report_warm_replay"}}, indent=2))
    print(json.dumps({"production_report": report_replay}, indent=2)[:1500])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
