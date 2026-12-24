#!/usr/bin/env python
"""Milestone 7.2E real-data demonstrations + acceptance report generator.

Produces the operational acceptance evidence required by the milestone, using *real* public
issuer evidence (SEC EDGAR + cached company research). Everything is private and gitignored:
the output directory defaults to ``.cache/redflags/acceptance``.

Sections
--------
1. ``promise-ledger`` — management promise ledger demonstrated on real issuers over multiple
   reporting periods (original guidance, revisions, comparable actuals, deviations, explanations).
2. ``thesis-chronology`` — chronological thesis update at two distinct historical cutoffs
   (point-in-time; no hindsight).
3. ``analyze-integration`` — a real company analysis in which the advanced red-flag service
   changes an investigation requirement / confidence / eligibility status.
4. ``portfolio`` — the real consolidated portfolio red-flag report (coverage by issuer and NAV).

Usage::

    PYTHONPATH=src uv run python scripts/run_redflag_acceptance.py [--section all] \\
        [--out .cache/redflags/acceptance] [--issuers AAPL,MSFT,KO] [--as-of 2026-12-20]

Network is used only for public issuer evidence (SEC/corporate research). No portfolio
quantities/balances/account identifiers are ever sent to any third party.
"""
# pylint: disable=too-many-locals,too-many-statements,too-many-branches,import-outside-toplevel

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

DEFAULT_ISSUERS = ("AAPL", "MSFT", "ASML")
DEFAULT_OUT = ROOT / ".cache" / "redflags" / "acceptance"
ANALYSES_DIR = ROOT / ".cache" / "reports" / "research"


def _load_env():
    try:
        from invest.config import load_dotenv

        load_dotenv()
    except Exception:  # pylint: disable=broad-except
        pass


def _write(out_dir: Path, name: str, payload) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / name
    if isinstance(payload, str):
        path.write_text(payload, encoding="utf-8")
    else:
        path.write_text(json.dumps(payload, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    return path


def _cached_analysis(ticker: str):
    path = ANALYSES_DIR / f"{ticker.lower()}.json"
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return None


# ---------------------------------------------------------------------------------------
# 1. promise ledger
# ---------------------------------------------------------------------------------------
def run_promise_ledger(issuers, out_dir, as_of):
    from pathlib import Path

    from invest.config import env, sec_user_agent
    from invest.data.http import CachedHttpClient
    from invest.redflags.context_builder import build_payload_from_analysis
    from invest.redflags.ledger import evaluate_commitments
    from invest.redflags.promise_ledger import _metrics_series_from_analysis, build_ledger_from_cik, build_ledger_inputs

    results = {}
    for ticker in issuers:
        analysis = _cached_analysis(ticker)
        if analysis is None:
            results[ticker] = {"status": "no_cached_analysis"}
            continue
        cik = (analysis.get("identity") or {}).get("cik")
        guidance = None
        if cik and env("SEC_USER_AGENT_CONTACT"):
            try:
                http = CachedHttpClient(cache_dir=Path(".cache") / "invest" / "analyze" / ticker.lower(), user_agent=sec_user_agent(), min_interval_seconds=0.12)
                series, cur = _metrics_series_from_analysis(analysis)
                guidance = build_ledger_from_cik(cik, http=http, as_of=as_of, metrics_series=series, currency=cur)
            except Exception as exc:  # pylint: disable=broad-except
                guidance = {"commitments": [], "sources": [], "limitations": [f"acquisition error: {type(exc).__name__}"], "releases_retrieved": 0}
        if guidance is None or not guidance.get("commitments"):
            guidance = build_ledger_inputs(analysis, as_of=as_of)
        payload = build_payload_from_analysis(analysis, guidance=guidance, as_of=as_of)
        ledger = evaluate_commitments(payload.get("guidance", {}).get("commitments") or [])
        results[ticker] = {
            "status": "ok" if ledger["counts"]["total"] else "no_quantitative_guidance_parsed",
            "as_of": as_of,
            "counts": ledger["counts"],
            "hit_rate": ledger["hit_rate"],
            "directional_accuracy": ledger["directional_accuracy"],
            "optimism_rate": ledger["optimism_rate"],
            "commitments": ledger["commitments"],
            "sources": guidance.get("sources"),
            "limitations": guidance.get("limitations"),
        }
    md = ["# Management promise ledger — real issuers", "", f"As of {as_of}. Point-in-time; repeated revisions count once.", ""]
    for ticker, row in results.items():
        md.append(f"## {ticker}")
        if row["status"] != "ok":
            md.append(f"- {row['status']} (limitations: {row.get('limitations')})")
            md.append("")
            continue
        md.append(f"- commitments evaluated {row['counts']['evaluated']}/{row['counts']['total']}; hit rate {row['hit_rate']}; optimism {row['optimism_rate']}")
        md.append("")
        md.append("| Metric | Period | Guidance | Actual | Hit | Revisions | Explanation |")
        md.append("|---|---|---|---|---|---|---|")
        for c in row["commitments"]:
            md.append(f"| {c['metric']} | {c['period']} | {c['hit']} | {c['midpoint_bias']} | {c['hit']} | {c['revision_count']} | {c.get('explanation') or ''} |")
        md.append("")
    _write(out_dir, "promise_ledger.json", results)
    _write(out_dir, "promise_ledger.md", "\n".join(md))
    return results


# ---------------------------------------------------------------------------------------
# 2. chronological thesis update at two cutoffs
# ---------------------------------------------------------------------------------------
def run_thesis_chronology(issuers, out_dir, cutoff1, cutoff2):
    from invest.redflags.analysis_inputs import analysis_at_cutoff
    from invest.redflags.context_builder import build_payload_from_analysis
    from invest.redflags.thesis_automation import auto_create_and_assess

    results = {}
    for ticker in issuers:
        analysis1 = analysis_at_cutoff(ticker, cutoff1, cache_root=ROOT / ".cache" / "invest" / "analyze" / ticker.lower())
        analysis2 = analysis_at_cutoff(ticker, cutoff2, cache_root=ROOT / ".cache" / "invest" / "analyze" / ticker.lower())
        if analysis1 is None or analysis2 is None:
            results[ticker] = {"status": "no_analysis_at_cutoff", "cutoff1": analysis1 is not None, "cutoff2": analysis2 is not None}
            continue
        store = out_dir / "thesis" / f"{ticker.lower()}_thesis.json"
        payload1 = build_payload_from_analysis(analysis1, as_of=cutoff1)
        # NOTE: historical prices are not reconstructed point-in-time here (market fallback
        # reuses the latest cached quote), so price-vs-fundamental classification is left
        # unset rather than computed from a non-point-in-time price. Fundamentals evolution is
        # the demonstrated signal; price semantics are covered by deterministic unit tests.
        payload1["price_at_cutoff"] = None
        first = auto_create_and_assess(store, payload1, payload1.get("findings") or [], as_of=cutoff1)
        payload2 = build_payload_from_analysis(analysis2, as_of=cutoff2)
        payload2["price_at_cutoff"] = None
        from invest.redflags.service import run_red_flags

        run2 = run_red_flags(payload2)
        second = auto_create_and_assess(store, payload2, run2["all_findings"], as_of=cutoff2, previous_evidence=first.get("evidence"))
        results[ticker] = {
            "status": "ok",
            "cutoffs": [cutoff1, cutoff2],
            "initial_created": first["created"],
            "original_as_of": second["original_as_of"],
            "evolution": (second.get("assessment") or {}).get("evolution"),
            "price_vs_fundamentals": (second.get("assessment") or {}).get("price_vs_fundamentals"),
            "material_changes": (second.get("assessment") or {}).get("material_changes"),
        }
    _write(out_dir, "thesis_chronology.json", results)
    md = ["# Thesis monitoring — chronological update at two historical cutoffs", "", f"Cutoffs: {cutoff1} -> {cutoff2}", ""]
    for ticker, row in results.items():
        md.append(f"## {ticker}: {row.get('status')}")
        if row.get("status") == "ok":
            md.append(f"- original thesis dated {row['original_as_of']}; evolution at second cutoff: **{row['evolution']}**")
            md.append(f"- price vs fundamentals: {row['price_vs_fundamentals']}")
            md.append(f"- material changes: {'; '.join(row.get('material_changes') or [])}")
        md.append("")
    _write(out_dir, "thesis_chronology.md", "\n".join(md))
    return results


# ---------------------------------------------------------------------------------------
# 3. analyze integration evidence
# ---------------------------------------------------------------------------------------
def run_analyze_integration(issuers, out_dir, as_of):
    from invest.redflags.context_builder import attach_redflags_to_analysis

    results = {}
    for ticker in issuers:
        analysis = _cached_analysis(ticker)
        if analysis is None:
            results[ticker] = {"status": "no_cached_analysis"}
            continue
        redflags = attach_redflags_to_analysis(analysis)
        results[ticker] = {
            "status": "ok",
            "purchase_eligibility": redflags["assessment"]["purchase_eligibility"],
            "coverage_overall": redflags["coverage"]["overall"],
            "highest_severity": redflags["summary"]["highest_severity"],
            "manual_review_causes": redflags["consequence"]["manual_review_causes"],
            "critical_causes": redflags["consequence"]["critical_causes"],
            "coverage_by_category": {k: v["state"] for k, v in redflags["coverage"]["categories"].items()},
        }
    _write(out_dir, "analyze_integration.json", results)
    return results


# ---------------------------------------------------------------------------------------
# 4. real portfolio (delegates to the CLI portfolio service when present)
# ---------------------------------------------------------------------------------------
def run_portfolio(out_dir, as_of):
    try:
        from invest.cli import main
    except Exception as exc:  # pylint: disable=broad-except
        return {"status": "cli_unavailable", "error": str(exc)}
    report = out_dir / "portfolio_red_flags.md"
    try:
        rc = main(["portfolio", "red-flags", "--latest", "--analyses-dir", str(ANALYSES_DIR), "--out-dir", str(out_dir), "--report", str(report), "--offline"])
        return {"status": "ok", "return_code": rc, "report": str(report)}
    except SystemExit as exc:  # pragma: no cover
        return {"status": "exited", "code": exc.code}
    except Exception as exc:  # pragma: no cover
        return {"status": "error", "error": str(exc)}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--section", default="all", choices=("all", "promise-ledger", "thesis-chronology", "analyze-integration", "portfolio"))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--issuers", default=",".join(DEFAULT_ISSUERS))
    parser.add_argument("--as-of", default=datetime.now(UTC).date().isoformat())
    parser.add_argument("--cutoff1", default="2024-12-31")
    parser.add_argument("--cutoff2", default="2026-06-30")
    args = parser.parse_args(argv)
    _load_env()
    out_dir = Path(args.out)
    issuers = [t.strip().upper() for t in args.issuers.split(",") if t.strip()]
    summary = {}
    if args.section in ("all", "promise-ledger"):
        summary["promise_ledger"] = run_promise_ledger(issuers, out_dir, args.as_of)
    if args.section in ("all", "thesis-chronology"):
        summary["thesis_chronology"] = run_thesis_chronology(issuers, out_dir, args.cutoff1, args.cutoff2)
    if args.section in ("all", "analyze-integration"):
        summary["analyze_integration"] = run_analyze_integration(issuers, out_dir, args.as_of)
    if args.section in ("all", "portfolio"):
        summary["portfolio"] = run_portfolio(out_dir, args.as_of)
    _write(out_dir, "acceptance_summary.json", summary)
    print(json.dumps({k: (v.get("status") if isinstance(v, dict) and "status" in v else "multi") for k, v in summary.items()}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
