#!/usr/bin/env python
"""Measure the compact company-role prompt context against the pre-7.3.5 verbose/truncated representation.

Runs offline on frozen ``analyze`` reports (no network/AI). For each company it reconstructs the exact role
inputs via the production helper, then compares:

* ``old``: the previous ``_ai_prompt_context`` JSON truncated to 14,000 characters;
* ``compact``: the new compact shared context + per-role tail, with short evidence refs and a columnar
  benchmark-history/facts table.

It reports serialized chars, token estimates (chars//4 typical, chars//3+64 conservative), how many evidence
items reach the model, and whether facts/metrics/conditions are present at all.

Example:
    python scripts/measure_prompt_context.py --out-json docs/audit/m7_3_5_prompt_context_measurement.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from invest.analysis.research import company_role_inputs  # noqa: E402
from invest.company.analysis import _role_user_message  # noqa: E402
from invest.company.prompt_context import build_role_tail, build_shared_context, compact_conditions, compact_facts  # noqa: E402
from invest.dev.role_eval import estimate_tokens  # noqa: E402

OLD_CONTEXT_LIMIT = 14_000


def _old_serializer(company: dict, evidence: list[dict], facts: dict, metrics: dict, conditions: dict) -> dict:
    """The pre-7.3.5 verbose context structure (for the before/after measurement only)."""
    return {
        "company": {
            "id": company["company_id"],
            "name": company["name"],
            "region": company["region"],
            "sector_id": company["sector_id"],
        },
        "evidence": [
            {
                "evidence_id": e["evidence_id"],
                "kind": e["kind"],
                "text": e["text"],
                "locator": e.get("locator"),
                "source_url": e.get("source_url") or e.get("url"),
            }
            for e in evidence
        ],
        "facts": {k: v for k, v in facts.items() if k != "_evidence_ids"},
        "metrics": metrics,
        "guidance": company.get("guidance", []),
        "segments": company.get("segments", []),
        "conditions": conditions,
        "peer_discovery_candidates": company.get("_peer_candidate_context", []),
    }


def _result_from_report(path: Path, ticker: str | None) -> dict:
    report = json.loads(path.read_text(encoding="utf-8"))
    results = report.get("results") or []
    if ticker:
        results = [r for r in results if str(r.get("ticker", "")).upper() == ticker.upper()]
    if not results:
        raise ValueError(f"ticker {ticker!r} not found in {path}")
    return results[0]


def _inputs(result: dict):
    financial_package = result.get("financial_package") or {}
    company_inputs = financial_package.get("company_inputs") or {}
    history = company_inputs.get("history") or []
    fq = result.get("financial_data_quality") or financial_package.get("financial_data_quality") or {}
    return company_role_inputs(
        profile=result.get("profile") or {},
        company_inputs=company_inputs,
        history=history,
        evidence=result.get("evidence") or [],
        conditions_report=result.get("conditions_report") or {},
        market=result.get("market") or {},
        peers=result.get("peers") or {},
        financial_data_quality=fq,
    )


def measure_one(result: dict) -> dict:
    company, evidence, facts, metrics, conditions = _inputs(result)
    old_ctx = json.dumps(_old_serializer(company, evidence, facts, metrics, conditions), ensure_ascii=False)
    old_cut = old_ctx[:OLD_CONTEXT_LIMIT]
    old_summary = {
        "serialized_chars": len(old_cut),
        "full_context_chars": len(old_ctx),
        "evidence_items_in_prompt": old_cut.count('"evidence_id"'),
        "evidence_items_total": len(evidence),
        "contains_facts": '"facts"' in old_cut,
        "contains_metrics": '"metrics"' in old_cut,
        "contains_conditions": '"conditions"' in old_cut,
        "contains_guidance": '"guidance"' in old_cut,
    }
    shared = build_shared_context(company, evidence, facts, metrics, conditions)
    roles: dict[str, dict] = {}
    for role in ("business_model", "segments_and_moat", "financials_management_guidance", "red_flags", "peer_discovery", "news_and_conditions", "synthesis"):
        tail_json, _tail_map, _next = build_role_tail(role, shared["remaining"], start_index=len(shared["ref_to_id"]) + 1, doc_of=shared["doc_of"])
        user = _role_user_message(role, company.get("name") or "", schema={"role": role}, shared_json=shared["json"], role_tail_json=tail_json)
        system = "SYSTEM"  # same constant for all roles; size is small and role-independent
        tokens = estimate_tokens(system, user)
        roles[role] = {
            "user_chars": len(user),
            "shared_chars": len(shared["json"]),
            "tail_chars": len(tail_json or ""),
            "tail_evidence_items": (tail_json or "").count('"ref"'),
            "typical_tokens": tokens["typical_tokens"],
            "conservative_tokens": tokens["conservative_tokens"],
        }
    # Evidence represented in the shared context (+ unique role tails).
    shared_evidence = len(shared["context"]["evidence"])
    tail_evidence = max(r["tail_evidence_items"] for r in roles.values()) if roles else 0
    # Decomposition: verbose serialization of the SAME selected content vs compact serialization.
    by_id = {str(e.get("evidence_id")): e for e in evidence}
    selected_refs = [item["ref"] for item in shared["context"]["evidence"]]
    selected_records = [by_id[shared["ref_to_id"][ref]] for ref in selected_refs if ref in shared["ref_to_id"]]
    old_style_same = json.dumps(_old_serializer(company, selected_records, facts, metrics, conditions), ensure_ascii=False, separators=(",", ":"))
    old_items_meta = sum(
        len(json.dumps({"evidence_id": e.get("evidence_id"), "kind": e.get("kind"), "locator": e.get("locator"), "source_url": e.get("source_url") or e.get("url")}, ensure_ascii=False))
        for e in selected_records
    )
    compact_items_meta = sum(len(json.dumps({k: v for k, v in item.items() if k != "text"}, ensure_ascii=False, separators=(",", ":"))) for item in shared["context"]["evidence"])
    decomposition = {
        "evidence_items_compared": len(selected_records),
        "verbose_equivalent_chars": len(old_style_same),
        "compact_shared_chars": len(shared["json"]),
        "savings_pct": round((1 - len(shared["json"]) / max(1, len(old_style_same))) * 100, 1),
        "facts_verbose_chars": len(json.dumps(facts, ensure_ascii=False, separators=(",", ":"))),
        "facts_compact_chars": len(json.dumps(compact_facts(facts), ensure_ascii=False, separators=(",", ":"))),
        "conditions_verbose_chars": len(json.dumps(conditions, ensure_ascii=False, separators=(",", ":"))),
        "conditions_compact_chars": len(json.dumps(compact_conditions(conditions), ensure_ascii=False, separators=(",", ":"))),
        "evidence_meta_verbose_chars": old_items_meta,
        "evidence_meta_compact_chars": compact_items_meta,
    }
    return {
        "ticker": result.get("ticker"),
        "depth": result.get("research_depth"),
        "old": old_summary,
        "decomposition": decomposition,
        "compact": {
            "shared_chars": len(shared["json"]),
            "shared_evidence_items": shared_evidence,
            "max_role_tail_items": tail_evidence,
            "evidence_covered": shared_evidence + tail_evidence,
            "evidence_items_total": shared["total_evidence"],
            "contains_facts": '"facts"' in shared["json"],
            "contains_metrics": '"metrics"' in shared["json"],
            "contains_conditions": '"conditions"' in shared["json"],
            "contains_guidance": '"guidance"' in shared["json"],
            "roles": roles,
        },
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Measure old vs compact company-role prompt context (offline).")
    parser.add_argument("--nflx", default=str(ROOT / "docs" / "audit" / "m7_2g1_nflx_deep.json"))
    parser.add_argument("--adbe", default=str(ROOT / "docs" / "audit" / "m7_2g1_adbe_standard.json"))
    parser.add_argument("--diverse", default=str(ROOT / "docs" / "audit" / "generic_analysis_results_final.json"))
    parser.add_argument("--diverse-tickers", default="NVDA,V,ASML,NVO")
    parser.add_argument("--out-json", type=Path, default=None)
    args = parser.parse_args(argv)

    cases: list[dict] = []
    if Path(args.nflx).exists():
        cases.append(measure_one(_result_from_report(Path(args.nflx), "NFLX")))
    if Path(args.adbe).exists():
        cases.append(measure_one(_result_from_report(Path(args.adbe), "ADBE")))
    if Path(args.diverse).exists():
        for ticker in [t.strip() for t in args.diverse_tickers.split(",") if t.strip()]:
            try:
                cases.append(measure_one(_result_from_report(Path(args.diverse), ticker)))
            except ValueError:
                continue
    output = {"cases": cases}
    text = json.dumps(output, indent=2)
    if args.out_json:
        args.out_json.parent.mkdir(parents=True, exist_ok=True)
        args.out_json.write_text(text + "\n", encoding="utf-8")
        print(f"wrote {args.out_json}")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
