#!/usr/bin/env python
"""Fast, economical development commands (Milestone 7.3.5 workflow addendum).

Examples
--------
    python scripts/dev.py test tests.ai.test_ai_accounting        # L1 targeted module (no network/AI)
    python scripts/dev.py report <frozen-report.json> --out r.md   # regenerate report, zero external calls
    python scripts/dev.py revalue <report.json> --ticker NFLX --set revenue_growth=0.04
    python scripts/dev.py redflags <report.json> --ticker NFLX     # rerun red-flag engine offline
    python scripts/dev.py offline-replay NFLX --cache-dir .cache/invest/dev/analyze --depth deep
    python scripts/dev.py timings                                  # measure L1-L3 tier timings
    python scripts/dev.py ai-cache-check                           # deterministic AI cache hit/miss demo
    python scripts/dev.py run-stage --ticker ASML --stage geography --offline

All commands run offline (INVEST_OFFLINE=1) unless a live experiment is explicitly requested; any unexpected
external request raises rather than silently going live. NEVER delete real caches to simulate cold starts —
use a dedicated experimental cache directory.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("INVEST_OFFLINE", "1")


def _parse_override(values: list[str]) -> dict[str, list[float]]:
    overrides: dict[str, list[float]] = {}
    for item in values or []:
        metric, _, raw = item.partition("=")
        if not metric or not raw:
            raise SystemExit(f"--set expects metric=v1,v2,... (got {item!r})")
        overrides[metric] = [float(part) for part in raw.split(",") if part.strip()]
    return overrides


def cmd_report(args) -> int:
    from invest.dev.replay import load_analysis_report, regenerate_report

    report = load_analysis_report(args.report)
    markdown = regenerate_report(report)
    if args.out:
        Path(args.out).write_text(markdown, encoding="utf-8")
        print(f"wrote {args.out} ({len(markdown)} chars)")
    else:
        print(markdown)
    return 0


def cmd_redflags(args) -> int:
    from invest.dev.replay import load_analysis_report, rerun_redflags

    report = load_analysis_report(args.report)
    result = rerun_redflags(report, ticker=args.ticker)
    findings = result.get("findings") or []
    summary = result.get("summary") or {}
    payload = {"ticker": args.ticker, "findings": len(findings), "summary": summary}
    print(json.dumps(payload, indent=2)[:4000])
    return 0


def cmd_revalue(args) -> int:
    from invest.dev.replay import load_analysis_report, recompute_valuation

    report = load_analysis_report(args.report)
    out = recompute_valuation(report, ticker=args.ticker, assumption_overrides=_parse_override(args.set))
    summary = {
        "ticker": out["ticker"],
        "base_value_per_share_before": out["base_value_per_share_before"],
        "base_value_per_share_after": out["base_value_per_share_after"],
        "overrides": out["overrides"],
    }
    print(json.dumps(summary, indent=2))
    return 0


def cmd_capture_prompts(args) -> int:
    """Run the offline pipeline in-process and save every assembled prompt for offline role work."""
    from invest.dev.role_eval import capture_prompts_in_process

    artifact = capture_prompts_in_process(
        tickers=[args.ticker],
        cache_dir=args.cache_dir,
        as_of=args.as_of,
        depth=args.depth,
    )
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(artifact, indent=2), encoding="utf-8")
    summary = {"ticker": args.ticker, "captured": artifact["prompt_count"], "out": str(out), "roles": sorted({p["role"] for p in artifact["prompts"]})}
    print(json.dumps(summary, indent=2))
    return 0


def cmd_eval_role(args) -> int:
    """Inspect/estimate a single role prompt; optionally validate a recorded response or run ONE live call."""
    from invest.dev import role_eval

    prompts: list[dict] = []
    if args.prompt_file:
        prompts = role_eval.select_prompts(role_eval.load_prompt_artifact(args.prompt_file), args.role)
    elif args.report and args.role == "classification_analyst":
        prompts = [role_eval.build_classification_prompt_from_report(args.report, ticker=args.ticker)]
    elif args.report and args.role in role_eval.COMPANY_ROLES:
        prompts = [role_eval.build_company_role_prompt_from_report(args.report, args.role, ticker=args.ticker)]
    elif args.ticker:
        artifact_path = Path(args.cache_dir) / f"{args.ticker.lower()}.prompts.json"
        prompts = role_eval.select_prompts(role_eval.load_prompt_artifact(artifact_path), args.role)
    if not prompts:
        print(json.dumps({"error": "no matching prompt — pass --prompt-file (see capture-prompts), or --report for classification_analyst"}))
        return 2
    index = min(max(0, args.index), len(prompts) - 1)
    prompt = prompts[index]
    if args.print_prompt:
        print(f"--- SYSTEM ---\n{prompt['system']}\n--- USER ---\n{prompt['user']}")
    out = {"role": prompt.get("role"), "matching_prompts": len(prompts), "index": index}
    # run_role handles the opt-in offline override itself and restores the exact previous env value.
    out.update(role_eval.run_role(prompt, live=args.live, budget_eur=args.budget, max_output_tokens=args.max_output_tokens, model=args.model))
    if args.recorded:
        payload = json.loads(Path(args.recorded).read_text(encoding="utf-8"))
        if isinstance(payload, dict) and "payload" in payload:
            payload = payload["payload"]
        out["recorded_validation"] = role_eval.validate_recorded_response(str(prompt.get("role")), prompt["user"], payload)
    print(json.dumps(out, indent=2))
    return 0


def cmd_test(args) -> int:
    modules = args.modules or ["tests.ai.test_ai_accounting"]
    env = dict(os.environ, INVEST_OFFLINE="1")
    cmd = [str(ROOT / "scripts" / "run-tests.sh"), "uv", "run", "python", "-m", "unittest", *modules]
    return subprocess.call(cmd, cwd=str(ROOT), env=env)


def cmd_offline_replay(args) -> int:
    """Run the real production analyze pipeline offline against a recorded cache (zero external calls)."""
    out = Path(args.out) if args.out else Path(args.cache_dir) / f"{args.ticker.lower()}_offline.json"
    env = dict(os.environ, INVEST_OFFLINE="1")
    cmd = [
        str(ROOT / "scripts" / "run-tests.sh"),
        "uv",
        "run",
        "python",
        "-m",
        "invest",
        "analyze",
        args.ticker,
        "--offline",
        "--cache-dir",
        str(args.cache_dir),
        "--research-depth",
        args.depth,
        "--budget",
        "5.0",
        "--format",
        "json",
        "--output",
        str(out),
    ]
    if args.as_of:
        cmd += ["--as-of", args.as_of]
    started = time.perf_counter()
    rc = subprocess.call(cmd, cwd=str(ROOT), env=env)
    elapsed = round(time.perf_counter() - started, 3)
    payload = {"ticker": args.ticker, "depth": args.depth, "exit_code": rc, "elapsed_seconds": elapsed, "output": str(out)}
    if out.exists():
        report = json.loads(out.read_text(encoding="utf-8"))
        result = (report.get("results") or [{}])[0]
        payload["base_value_per_share"] = (result.get("valuation") or {}).get("base_value_per_share")
        payload["analysis_status"] = (result.get("analysis_status") or {}).get("status")
        payload["ai_efficiency"] = report.get("ai_efficiency")
    print(json.dumps(payload, indent=2))
    return rc


def cmd_timings(_args) -> int:
    """Measure tier timings honestly (subprocess for L1 so interpreter startup is included)."""
    results: dict[str, float] = {}
    started = time.perf_counter()
    subprocess.call(
        [str(ROOT / "scripts" / "run-tests.sh"), "uv", "run", "python", "-m", "unittest", "tests.ai.test_ai_accounting"],
        cwd=str(ROOT),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    results["L1_targeted_module_seconds"] = round(time.perf_counter() - started, 3)
    frozen = ROOT / "docs" / "audit" / "m7_2g1_nflx_deep.json"
    if frozen.exists():
        from invest.dev.replay import load_analysis_report, recompute_valuation, regenerate_report, rerun_redflags

        report = load_analysis_report(frozen)
        for label, fn in (
            ("L2_report_regen_seconds", regenerate_report),
            ("L2_isolation_valuation_seconds", lambda rep: recompute_valuation(rep, assumption_overrides={"revenue_growth": [0.04]})),
            ("L2_redflags_seconds", rerun_redflags),
        ):
            t = time.perf_counter()
            fn(report)
            results[label] = round(time.perf_counter() - t, 3)
    print(json.dumps(results, indent=2))
    return 0


def cmd_ai_cache_check(_args) -> int:
    import tempfile

    from invest.ai.result_cache import AIConclusionCache
    from invest.dev.ai_substitutes import ScriptedAI

    # Deterministic demonstration: identical request -> cache hit; changed prompt -> miss.

    with tempfile.TemporaryDirectory() as tmp:
        cache = AIConclusionCache(tmp)
        ai = ScriptedAI({"forecast": {"ok": True}})
        base = dict(model="gpt-6.1-terra", role="forecast", prompt_version="v1", system="sys", user="evidence-A", max_output_tokens=500)
        key = cache.key(**base)
        first = ai.chat_json(**{"role": "forecast", "system": "sys", "user": "evidence-A"})
        cache.put(key, role="forecast", model="gpt-6.1-terra", prompt_version="v1", payload=first)
        hit = cache.get(key)
        changed_key = cache.key(**{**base, "user": "evidence-B"})
        print(
            json.dumps(
                {
                    "identical_request_hit": hit == first,
                    "changed_prompt_miss": cache.get(changed_key) is None,
                    "key_covers_output_limit": cache.key(**{**base, "max_output_tokens": 501}) != key,
                },
                indent=2,
            )
        )
    return 0


def cmd_acquire_financials(args) -> int:
    """Acquire lightweight issuer-level financial statements/documents without full company research."""
    from invest.analysis.financial_acquisition import acquire_financials  # pylint: disable=import-outside-toplevel

    if args.live:
        os.environ.pop("INVEST_OFFLINE", None)
    elif args.offline:
        os.environ["INVEST_OFFLINE"] = "1"
    ticker = str(args.ticker).strip()
    analyze_root = Path(".cache/invest/analyze")
    result_dir = Path(args.cache_dir) if args.cache_dir else analyze_root / ticker.lower()
    cache_dir = args.cache_dir
    if not cache_dir:
        from invest.analysis.financial_acquisition import resolve_financial_identity  # pylint: disable=import-outside-toplevel

        preliminary = resolve_financial_identity(ticker)
        existing = analyze_root / ticker.lower()
        esef_root = Path(".cache/invest/esef")
        if str(preliminary.get("route") or "").startswith("non_sec") and esef_root.exists():
            cache_dir = str(esef_root)
        elif existing.exists():
            cache_dir = str(existing)
        else:
            cache_dir = str(analyze_root / ticker.lower())
    result = acquire_financials(
        ticker,
        as_of=args.as_of,
        mode=args.mode,
        documents_only=args.documents_only,
        cache_dir=cache_dir,
    )
    cache_path = result_dir
    cache_path.mkdir(parents=True, exist_ok=True)
    (cache_path / "acquire_financials_result.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    package = result.get("package")
    if isinstance(package, dict) and package.get("company_inputs"):
        identity_result = result.get("identity") or {}
        canonical_ticker = identity_result.get("canonical_ticker") or ticker
        canonical_name = identity_result.get("canonical_name") or identity_result.get("legal_name") or ticker
        reporting_currency = package.get("reporting_currency") or identity_result.get("reporting_currency") or "USD"
        identity_doc = {
            "ticker": canonical_ticker,
            "tickers": [canonical_ticker],
            "cik": identity_result.get("canonical_cik"),
            "name": canonical_name,
            "exchange": identity_result.get("exchange"),
            "country": identity_result.get("country"),
            "instrument_kind": identity_result.get("instrument_kind"),
        }
        market_doc = {
            "ticker": canonical_ticker,
            "company_name": canonical_name,
            "currency": reporting_currency,
            "price_currency": reporting_currency,
            "price": None,
            "country": identity_result.get("country"),
            "sector": "unknown",
            "industry": "unknown",
            "acquisition_only_market_metadata": True,
        }
        analysis_doc = {
            "ticker": canonical_ticker,
            "mode": "statements_only",
            "as_of": result.get("as_of"),
            "point_in_time": {"as_of": result.get("as_of"), "source": "lightweight_financial_acquisition"},
            "identity": identity_doc,
            "market": market_doc,
            "research": {},
            "limitations": [
                "statements-only acquisition: no company AI research, forecasts, valuation or peer discovery",
                f"reporting form: {((package.get('company_inputs') or {}).get('annual_filing') or {}).get('form') or 'unknown'}",
            ],
            "financial_package": package,
            "financial_data_quality": package.get("financial_data_quality") or {},
            "translation_treatment": {
                "status": "not_assessed_at_acquisition",
                "note": "Statements-only acquisition does not assert listing valuation currency or FX conversion.",
            },
            "completeness": result.get("completeness"),
        }
        (cache_path / "analysis.json").write_text(json.dumps(analysis_doc) + "\n", encoding="utf-8")
    summary = {
        "query": ticker,
        "status": result.get("status"),
        "route": (result.get("identity") or {}).get("route"),
        "canonical_ticker": (result.get("identity") or {}).get("canonical_ticker"),
        "canonical_cik": (result.get("identity") or {}).get("canonical_cik"),
        "requested_mode": result.get("requested_mode"),
        "completeness": result.get("completeness"),
        "root_cause": result.get("root_cause"),
        "failure_classification": result.get("failure_classification"),
        "provider_requests": result.get("provider_requests"),
        "cache_hits": result.get("cache_hits"),
        "ai_calls": 0,
        "ai_eur": 0.0,
        "runtime_seconds": result.get("runtime_seconds"),
        "cache_dir": str(cache_path),
        "result_file": str(cache_path / "acquire_financials_result.json"),
    }
    if result.get("documents"):
        summary["documents"] = {
            "status": result["documents"].get("status"),
            "filing_count": result["documents"].get("filing_count"),
        }
    text = json.dumps(summary, indent=2)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(text)
    return 0 if result.get("status") not in {"unresolved_identity", "acquisition_failed", "offline_cache_miss"} else 1


def cmd_acquire_guidance(args) -> int:
    """Acquire lightweight point-in-time management guidance without full company research or AI."""
    from invest.config import load_dotenv, sec_user_agent
    from invest.dev.offline import offline_http
    from invest.redflags.promise_ledger import acquire_guidance_evidence, acquire_guidance_url

    ticker = str(args.ticker or "").lower()
    cache_dir = Path(args.cache_dir or (ROOT / ".cache" / "invest" / "analyze" / ticker))
    cache_dir.mkdir(parents=True, exist_ok=True)
    if args.live:
        load_dotenv()
        from invest.data.http import CachedHttpClient

        http = CachedHttpClient(cache_dir=cache_dir, user_agent=sec_user_agent(), min_interval_seconds=0.2)
    else:
        http = offline_http(cache_dir)
    as_of = args.as_of or "2026-12-25"
    disclosures = []
    evidence = []
    diagnostics = []
    limitations = []
    if args.url:
        if not args.published:
            raise SystemExit("--url acquisition requires --published YYYY-MM-DD for point-in-time safety")
        for url in args.url:
            result = acquire_guidance_url(url, http=http, published=args.published, as_of=as_of, company_id=ticker)
            disclosures.extend(result.get("disclosures") or [])
            evidence.extend(result.get("evidence") or [])
            diagnostics.append(result.get("diagnostics") or {})
            limitations.extend(result.get("limitations") or [])
    else:
        if not args.cik:
            raise SystemExit("--cik is required for SEC guidance acquisition unless --url is supplied")
        result = acquire_guidance_evidence(
            args.cik,
            http_client=http,
            as_of=as_of,
            max_releases=args.max_releases,
            max_documents=args.max_documents,
            company_id=ticker or args.cik,
            metrics_series={},
            currency=args.currency,
        )
        disclosures.extend(result.get("disclosures") or [])
        evidence.extend(result.get("evidence") or [])
        diagnostics.append(result.get("diagnostics") or {})
        limitations.extend(result.get("limitations") or [])
    summary = {
        "ticker": ticker or None,
        "mode": "ACQUIRE_LIVE" if args.live else "ACQUIRE_CACHE_ONLY",
        "cache_dir": str(cache_dir.relative_to(ROOT)) if cache_dir.is_relative_to(ROOT) else str(cache_dir),
        "as_of": as_of,
        "disclosure_count": len(disclosures),
        "evidence_count": len(evidence),
        "diagnostics": diagnostics,
        "limitations": limitations,
        "disclosures": [{"published": d.get("published"), "source_url": d.get("source_url"), "evidence_id": d.get("evidence_id"), "chars": len(d.get("text") or "")} for d in disclosures[:20]],
    }
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps({**summary, "disclosures_full": disclosures, "evidence": evidence}, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))
    return 0


def cmd_acquire_operating_documents(args) -> int:
    """Targeted public primary-document acquisition into the existing permitted HTTP cache only."""
    from invest.config import load_dotenv, sec_user_agent
    from invest.dev.offline import offline_http

    ticker = str(args.ticker or "").lower()
    cache_dir = Path(args.cache_dir or (ROOT / ".cache" / "invest" / "analyze" / ticker))
    cache_dir.mkdir(parents=True, exist_ok=True)
    if args.live:
        load_dotenv()
        from invest.data.http import CachedHttpClient

        http = CachedHttpClient(cache_dir=cache_dir, user_agent=sec_user_agent(), min_interval_seconds=0.2)
    else:
        http = offline_http(cache_dir)
    results = []
    for url in args.url or []:
        try:
            response = http.get(url)
            status = int(getattr(response, "status", 0) or 0)
            body = getattr(response, "body", b"") or b""
            results.append({"url": url, "status": status, "bytes": len(body), "ok": status == 200, "error": None})
        except Exception as exc:  # pylint: disable=broad-except
            results.append({"url": url, "status": None, "bytes": 0, "ok": False, "error": type(exc).__name__})
    summary = {
        "ticker": ticker or None,
        "mode": "ACQUIRE_LIVE" if args.live else "ACQUIRE_CACHE_ONLY",
        "cache_dir": str(cache_dir.relative_to(ROOT)) if cache_dir.is_relative_to(ROOT) else str(cache_dir),
        "requested_documents": len(args.url or []),
        "acquired_documents": sum(1 for row in results if row["ok"]),
        "results": results,
        "ai_calls": 0,
        "ai_cost_eur": 0.0,
        "note": "operating documents are acquired into the existing HTTP cache only; no research, classification, valuation, forecasting or AI is executed",
    }
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))
    return 0


def cmd_acquire_peers(args) -> int:
    """Discover and progressively acquire lightweight public peer financial information (no full research)."""
    from invest.analysis.financial_acquisition import acquire_financials  # pylint: disable=import-outside-toplevel
    from invest.analysis.peer_intelligence import run_peer_intelligence  # pylint: disable=import-outside-toplevel
    from invest.dev.stages import load_evidence  # pylint: disable=import-outside-toplevel

    if args.live:
        os.environ.pop("INVEST_OFFLINE", None)
    else:
        os.environ["INVEST_OFFLINE"] = "1"
    ticker = str(args.ticker).strip().upper()
    _path, document, _digest = load_evidence(ticker, args.evidence)
    limit = max(1, int(args.limit))
    cache_dir = Path(args.cache_dir) if args.cache_dir else Path(".cache/invest/peer_financials")
    config = {
        "max_candidates": limit,
        "financial_level": int(args.level),
        "offline": not args.live,
        "acquire_missing": bool(args.live),
        "business_acquisition_limit": limit if args.live else 0,
        "financial_acquisition_limit": limit,
    }
    result = run_peer_intelligence(
        document,
        config=config,
        cache_dir=cache_dir,
        acquire_fn=acquire_financials if args.live else None,
    )
    out_dir = Path(args.cache_dir) if args.cache_dir else Path(".cache/invest/analyze") / ticker.lower()
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "acquire_peers_result.json"
    out_path.write_text(json.dumps(result, indent=2, default=str) + "\n", encoding="utf-8")
    print(json.dumps({"ticker": ticker, "limit": limit, "level": int(args.level), "offline": not args.live, "result": str(out_path), "summary": result.get("summary")}, indent=2))
    return 0 if result.get("available") else 1


def cmd_run_stage(args) -> int:
    """Execute one production research component independently on frozen evidence (offline)."""
    from invest.dev.stages import run_stage

    payload = run_stage(
        args.stage,
        ticker=args.ticker,
        evidence=args.evidence,
        report=args.report,
        offline=True,
        mode=getattr(args, "mode", "recompute"),
    )
    text = json.dumps(payload, indent=2)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
        summary = {
            "stage": payload["stage"],
            "ticker": payload.get("ticker"),
            "validation_status": payload["validation"]["status"],
            "validation_failures": payload["validation"]["failures"],
            "elapsed_seconds": payload["elapsed_seconds"],
            "api_calls": payload["api_calls"],
            "ai_calls": payload["ai_calls"],
            "ai_eur": payload["ai_eur"],
            "out": str(out),
        }
        print(json.dumps(summary, indent=2))
    else:
        print(text)
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Fast development commands (offline by default).")
    sub = parser.add_subparsers(dest="command", required=True)

    p_test = sub.add_parser("test", help="Run targeted test modules via the locked runner.")
    p_test.add_argument("modules", nargs="*")
    p_test.set_defaults(func=cmd_test)

    p_report = sub.add_parser("report", help="Regenerate Markdown from a frozen report (zero external calls).")
    p_report.add_argument("report")
    p_report.add_argument("--out", default=None)
    p_report.set_defaults(func=cmd_report)

    p_red = sub.add_parser("redflags", help="Rerun the red-flag engine on a frozen report.")
    p_red.add_argument("report")
    p_red.add_argument("--ticker", default=None)
    p_red.set_defaults(func=cmd_redflags)

    p_rev = sub.add_parser("revalue", help="Recompute valuation from a frozen report with optional assumption overrides.")
    p_rev.add_argument("report")
    p_rev.add_argument("--ticker", default=None)
    p_rev.add_argument("--set", action="append", default=[], help="metric=v1,v2,...")
    p_rev.set_defaults(func=cmd_revalue)

    p_rep = sub.add_parser("offline-replay", help="Run the production analyze pipeline offline against a recorded cache.")
    p_rep.add_argument("ticker")
    p_rep.add_argument("--cache-dir", required=True)
    p_rep.add_argument("--depth", default="standard", choices=("quick", "standard", "deep"))
    p_rep.add_argument("--as-of", default=None)
    p_rep.add_argument("--out", default=None)
    p_rep.set_defaults(func=cmd_offline_replay)

    p_cap = sub.add_parser("capture-prompts", help="Capture assembled prompts from an offline pipeline replay.")
    p_cap.add_argument("ticker")
    p_cap.add_argument("--cache-dir", required=True)
    p_cap.add_argument("--as-of", default="2026-12-20T00:00:00Z")
    p_cap.add_argument("--depth", default="deep", choices=("quick", "standard", "deep"))
    p_cap.add_argument("--out", required=True)
    p_cap.set_defaults(func=cmd_capture_prompts)

    p_eval = sub.add_parser("eval-role", help="Inspect/estimate one AI role prompt; validate a recorded response; optional ONE live call.")
    p_eval.add_argument("role")
    p_eval.add_argument("--prompt-file", default=None, help="Prompt artifact from capture-prompts")
    p_eval.add_argument("--report", default=None, help="Frozen analyze report (classification_analyst or a company role)")
    p_eval.add_argument("--ticker", default=None, help="Ticker to find a captured prompt file under --cache-dir")
    p_eval.add_argument("--cache-dir", default=".cache/invest/dev/prompts")
    p_eval.add_argument("--index", type=int, default=0)
    p_eval.add_argument("--print-prompt", action="store_true")
    p_eval.add_argument("--recorded", default=None, help="Recorded response JSON to validate offline")
    p_eval.add_argument("--live", action="store_true", help="Explicitly request ONE live AI call (billable)")
    p_eval.add_argument("--budget", type=float, default=0.05)
    p_eval.add_argument("--max-output-tokens", type=int, default=None, dest="max_output_tokens")
    p_eval.add_argument("--model", default="gpt-6.1-terra")
    p_eval.set_defaults(func=cmd_eval_role)

    p_tim = sub.add_parser("timings", help="Measure tier timings (L1-L2, plus L3 if applicable).")
    p_tim.set_defaults(func=cmd_timings)

    p_ai = sub.add_parser("ai-cache-check", help="Deterministic AI cache hit/miss/invalidation demo.")
    p_ai.set_defaults(func=cmd_ai_cache_check)

    p_peers = sub.add_parser("acquire-peers", help="Discover and acquire lightweight public peer financial information without full research/AI.")
    p_peers.add_argument("--ticker", required=True)
    p_peers.add_argument("--evidence", default=None, help="Optional frozen company evidence JSON")
    p_peers.add_argument("--limit", type=int, default=8)
    p_peers.add_argument("--level", type=int, default=3, choices=range(0, 7), metavar="0..6")
    p_peers.add_argument("--cache-dir", default=None, help="Reusable peer financial package cache directory")
    p_peers.add_argument("--offline", action="store_true", help="Cache-only (default)")
    p_peers.add_argument("--live", action="store_true", help="Permit public HTTP acquisition; never launches research or AI")
    p_peers.set_defaults(func=cmd_acquire_peers)

    p_stage = sub.add_parser("run-stage", help="Execute one production component independently on frozen evidence (offline).")
    p_stage.add_argument("--stage", required=True, help="Component stage (see invest.dev.stages.STAGE_ALIASES)")
    p_stage.add_argument("--ticker", default=None, help="Company ticker (required for company stages)")
    p_stage.add_argument("--evidence", default=None, help="Explicit frozen analysis document (default: resolve cached/regression artifact)")
    p_stage.add_argument("--report", default=None, help="Frozen integrated portfolio report for portfolio_coverage")
    p_stage.add_argument(
        "--mode",
        default="recompute",
        choices=("inspect", "validate", "recompute", "acquire"),
        help="Execution mode: INSPECT frozen summary, VALIDATE checks, RECOMPUTE production calculation, ACQUIRE replay cached retrieval",
    )
    p_stage.add_argument("--offline", action="store_true", help="Offline-only mode (default; external calls are refused)")
    p_stage.add_argument("--out", default=None, help="Write the full JSON result to this path")
    p_stage.set_defaults(func=cmd_run_stage)

    p_oper = sub.add_parser("acquire-operating-documents", help="Targeted public operating-document acquisition into the existing HTTP cache (no research/AI).")
    p_oper.add_argument("--ticker", required=True)
    p_oper.add_argument("--cache-dir", default=None)
    p_oper.add_argument("--url", action="append", default=[], help="Public primary document URL (repeatable)")
    p_oper.add_argument("--offline", action="store_true", help="Cache-only replay (default)")
    p_oper.add_argument("--live", action="store_true", help="Explicitly permit live public HTTP acquisition into the permitted cache")
    p_oper.add_argument("--out", default=None)
    p_oper.set_defaults(func=cmd_acquire_operating_documents)

    p_guide = sub.add_parser("acquire-guidance", help="Acquire lightweight point-in-time management guidance documents without full research or AI.")
    p_guide.add_argument("--ticker", required=True)
    p_guide.add_argument("--cik", default=None)
    p_guide.add_argument("--as-of", default=None)
    p_guide.add_argument("--cache-dir", default=None)
    p_guide.add_argument("--max-releases", type=int, default=20)
    p_guide.add_argument("--max-documents", type=int, default=50)
    p_guide.add_argument("--currency", default=None)
    p_guide.add_argument("--url", action="append", default=None, help="Targeted public guidance document URL (repeatable); requires --published")
    p_guide.add_argument("--published", default=None, help="Publication date YYYY-MM-DD for --url documents")
    p_guide.add_argument("--offline", action="store_true", help="Cache-only replay (default)")
    p_guide.add_argument("--live", action="store_true", help="Explicitly permit live public document acquisition into the permitted cache")
    p_guide.add_argument("--out", default=None)
    p_guide.set_defaults(func=cmd_acquire_guidance)

    p_acq = sub.add_parser("acquire-financials", help="Acquire issuer-level financial statements/documents without full company research.")
    p_acq.add_argument("--ticker", required=True, help="Ticker, broker symbol/name, CIK or verified issuer identifier")
    p_acq.add_argument("--mode", default="statements", choices=("statements", "annual", "interim", "documents"), help="Requested statement/document scope")
    p_acq.add_argument("--documents-only", action="store_true", help="Acquire primary documents only without extracting statements")
    p_acq.add_argument("--as-of", default=None, help="Point-in-time cutoff (ISO date/datetime; default now)")
    p_acq.add_argument("--cache-dir", default=None, help="Permitted shared cache directory (default: .cache/invest/analyze/<ticker>)")
    p_acq.add_argument("--offline", action="store_true", help="Refuse external requests; use recorded cache only (default)")
    p_acq.add_argument("--live", action="store_true", help="Explicitly permit live public primary-source acquisition into the permitted cache")
    p_acq.add_argument("--out", default=None, help="Write the full acquisition result JSON to this path")
    p_acq.set_defaults(func=cmd_acquire_financials)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
