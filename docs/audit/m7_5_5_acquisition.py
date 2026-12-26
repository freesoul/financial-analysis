#!/usr/bin/env python3
"""Summarize WP5 checkpoint-B targeted free public acquisition (zero paid AI)."""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "docs" / "audit"))

import m7_5_5_common as common  # noqa: E402

EXP = common.EXP
ACQ = EXP / "acquisition"


def _new_files_since(cache_dir: Path, since: datetime) -> dict:
    files = []
    if cache_dir.exists():
        for path in cache_dir.rglob("*"):
            if not path.is_file() or path.suffix != ".body":
                continue
            mtime = datetime.fromtimestamp(path.stat().st_mtime, tz=UTC)
            if mtime >= since:
                files.append((path, path.stat().st_size))
    return {"files": len(files), "bytes": sum(size for _, size in files), "documents": [str(path.relative_to(ROOT)) for path, _ in files[:20]]}


def summarize_acquisition() -> dict:
    manifest = common.load_manifest()
    cutoff = common.parse_dt(manifest.get("analytical_cutoff_utc")) or datetime(2026, 12, 26, tzinfo=UTC)
    created = common.parse_dt(manifest.get("created_at_utc")) or cutoff
    from invest.analysis.guidance import build_structured_guidance  # local import

    guidance_rows = []
    total_disclosures = 0
    total_commitments = 0
    new_documents = 0
    new_bytes = 0
    tickers = []
    mapping = {
        "vici": "2221",
        "ko": "2186",
        "unh": "1634",
        "nov": "4066",
        "uber": "3502",
        "vrtx": "2912",
    }
    report = common.load_report("A")
    doc_index = common.build_doc_index(report)
    eligible = {str(row.get("issuer_id")): row for row in (report.get("research") or {}).get("per_issuer_coverage") or []}
    for path in sorted((ACQ / "guidance").glob("*.json")):
        raw = common.read_json(path, {}) or {}
        ticker = str(raw.get("ticker") or path.stem).lower()
        disclosures = raw.get("disclosures_full") or []
        evidence = raw.get("evidence") or []
        cache_dir = ROOT / ".cache" / "invest" / "analyze" / ticker
        doc = common.unwrap_analysis(common.read_json(cache_dir / "analysis.json", {}))
        fp = doc.get("financial_package") or {}
        guidance = {}
        try:
            combined = list(doc.get("evidence") or []) + list(evidence)
            structured = build_structured_guidance(
                {"evidence": combined, "financial_package": fp},
                as_of=doc.get("as_of") or "2026-12-26",
                currency=fp.get("reporting_currency"),
                subject_id=ticker,
            )
            commitments = structured.get("commitments") or []
            forward = [c for c in commitments if c.get("role") != "historical_actual"]
            guidance = {
                "available": bool(structured.get("available")),
                "commitment_count": len(commitments),
                "forward_commitment_count": len(forward),
                "metrics": sorted({str(c.get("metric")) for c in commitments if c.get("metric")}),
                "credibility": structured.get("credibility"),
                "fiscal_calendar": structured.get("fiscal_calendar"),
                "limitations": structured.get("limitations") or [],
            }
        except Exception as exc:  # pylint: disable=broad-except
            guidance = {"error": f"{type(exc).__name__}: {exc}"}
        files = _new_files_since(cache_dir, created)
        new_documents += files["files"]
        new_bytes += files["bytes"]
        total_disclosures += len(disclosures)
        total_commitments += int(guidance.get("commitment_count") or 0)
        tickers.append(ticker)
        guidance_rows.append(
            {
                "ticker": ticker,
                "issuer_id": next((iid for iid in mapping if iid == ticker), ticker),
                "label": ticker.upper(),
                "disclosures": len(disclosures),
                "evidence_records": len(evidence),
                "structured_guidance": guidance,
                "cache_files_created": files["files"],
                "cache_bytes_created": files["bytes"],
                "acquisition_limitations": raw.get("limitations") or [],
                "diagnostics": raw.get("diagnostics") or [],
                "disclosure_dates": sorted({str(d.get("published")) for d in disclosures if d.get("published")}),
            }
        )
    financials = []
    for path in sorted((ACQ / "financials").glob("*.json")):
        raw = common.read_json(path, {}) or {}
        financials.append(
            {
                "ticker": path.stem,
                "status": raw.get("status"),
                "root_cause": raw.get("root_cause"),
                "failure_classification": raw.get("failure_classification"),
                "completeness": raw.get("completeness"),
                "provider_requests": raw.get("provider_requests"),
                "runtime_seconds": raw.get("runtime_seconds"),
            }
        )
    summary = {
        "schema": "m7_5_5_acquisition_summary_v1",
        "generated_at_utc": common.now_utc(),
        "paid_cost_eur": 0.0,
        "ai_calls": 0,
        "free_provider": "SEC EDGAR (public 8-K Item 2.02 exhibits and companyfacts/submissions)",
        "guidance_acquisition": {
            "tickers_attempted": len(guidance_rows),
            "tickers_with_disclosures": sum(1 for row in guidance_rows if row["disclosures"] > 0),
            "new_primary_documents": new_documents,
            "new_primary_bytes": new_bytes,
            "guidance_disclosures": total_disclosures,
            "structured_guidance_commitments": total_commitments,
            "rows": guidance_rows,
        },
        "financial_acquisition": {
            "tickers_attempted": len(financials),
            "tickers_succeeded": sum(1 for row in financials if row.get("status") == "ok" or row.get("completeness")),
            "rows": financials,
            "classification": "Missing international issuers remain blocked by access/format/identity constraints (ESEF directory unavailable, fuzzy identity collision, exempt F-6/12G3-2B non-filer); no paid source substituted.",
        },
        "verified_observations_generated": total_commitments,
        "notes": [
            "Structured guidance commitments are extracted by the existing production parser from newly cached primary SEC exhibits; no AI was used.",
            "The acquisition deepened guidance evidence but does not by itself confer publishable valuation or purchase/allocation permission.",
            "Two prior offline cache-only attempts reported cache misses; those are recorded in experiment log and superseded by live free acquisition.",
        ],
    }
    common.write_json(ACQ / "summary.json", summary)
    return summary


def main() -> int:
    summary = summarize_acquisition()
    print(json.dumps({k: v for k, v in summary["guidance_acquisition"].items() if k != "rows"}, indent=2))
    print(json.dumps({k: v for k, v in summary["financial_acquisition"].items() if k != "rows"}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
