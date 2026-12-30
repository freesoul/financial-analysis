#!/usr/bin/env python
"""Fast, economical development commands (Milestone 7.3.5 workflow addendum).

Examples
--------
    python scripts/dev.py test tests.ai.test_ai_accounting        # L1 targeted module (no network/AI)
    python scripts/dev.py report <frozen-report.json> --out r.md --html-out r.html   # regenerate reports, zero external calls
    python scripts/dev.py revalue <report.json> --ticker NFLX --set revenue_growth=0.04
    python scripts/dev.py redflags <report.json> --ticker NFLX     # rerun red-flag engine offline
    python scripts/dev.py offline-replay NFLX --cache-dir .cache/invest/dev/analyze --depth deep
    python scripts/dev.py timings                                  # measure L1-L3 tier timings
    python scripts/dev.py ai-cache-check                           # deterministic AI cache hit/miss demo
    python scripts/dev.py run-stage --ticker ASML --stage geography --offline
    python scripts/dev.py eval-paired --baseline base.json --candidate cand.json --labels labels.json --baseline-kind measured --candidate-kind measured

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


def _default_eval_model() -> str | None:
    """Provider-aware default model for eval-role (defers fail-closed resolution to run_role)."""
    try:
        from invest.ai.provider import argparse_default_ai_model

        return argparse_default_ai_model()
    except Exception:  # pylint: disable=broad-exception-caught
        return None


def _parse_override(values: list[str]) -> dict[str, list[float]]:
    overrides: dict[str, list[float]] = {}
    for item in values or []:
        metric, _, raw = item.partition("=")
        if not metric or not raw:
            raise SystemExit(f"--set expects metric=v1,v2,... (got {item!r})")
        overrides[metric] = [float(part) for part in raw.split(",") if part.strip()]
    return overrides


def cmd_report(args) -> int:
    from invest.dev.replay import load_analysis_report, regenerate_html, regenerate_report

    report = load_analysis_report(args.report)
    if args.out or not args.html_out:
        markdown = regenerate_report(report)
        if args.out:
            out_path = Path(args.out)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(markdown, encoding="utf-8")
            print(f"wrote {args.out} ({len(markdown)} chars)")
        else:
            print(markdown)
    if args.html_out:
        html_payload = regenerate_html(report)
        html_path = Path(args.html_out)
        html_path.parent.mkdir(parents=True, exist_ok=True)
        html_path.write_text(html_payload, encoding="utf-8")
        print(f"wrote {args.html_out} ({len(html_payload)} chars)")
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
        provider=getattr(args, "provider", None) or "openai",
        model=getattr(args, "model", None),
        task_routes=getattr(args, "task_routes", None),
        reasoning_effort=getattr(args, "reasoning_effort", None),
    )
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(artifact, indent=2), encoding="utf-8")
    summary = {
        "ticker": args.ticker,
        "provider": artifact.get("provider"),
        "model": artifact.get("model"),
        "task_routes": artifact.get("task_routes"),
        "reasoning_effort": artifact.get("reasoning_effort"),
        "captured": artifact["prompt_count"],
        "out": str(out),
        "roles": sorted({p["role"] for p in artifact["prompts"]}),
    }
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


def cmd_eval_paired(args) -> int:
    """Compare frozen baseline vs candidate issuers against explicit material-finding labels (offline).

    Reports p50/p95 issuer runtime, cost per accepted evidence item, and labels-relative missed
    material findings. The baseline is never treated as ground truth. No live AI call is made;
    ``--live-role`` (explicit user selection; default: none) only formats the existing capped
    ``eval-role --live`` hint (one call per run); only ``classification_analyst`` is default-suggested.
    """
    from invest.dev.paired_eval import PairedEvalError, compare_paired, load_labels, load_run_artifact

    try:
        labels = load_labels(args.labels)
        baseline = load_run_artifact(args.baseline, kind=args.baseline_kind, label=args.baseline_label)
        candidate = load_run_artifact(args.candidate, kind=args.candidate_kind, label=args.candidate_label)
        result = compare_paired(
            baseline,
            candidate,
            labels,
            allow_unpaired=args.allow_unpaired,
            allow_mixed_kinds=args.allow_mixed_kinds,
            live_role=args.live_role,
            live_report=args.live_report,
            live_budget_eur=args.live_budget,
        )
    except PairedEvalError as exc:
        print(json.dumps({"error": str(exc)}, indent=2))
        return 2
    text = json.dumps(result, indent=2)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


def cmd_test(args) -> int:
    modules = args.modules or ["tests.ai.test_ai_accounting"]
    env = dict(os.environ, INVEST_OFFLINE="1")
    cmd = [str(ROOT / "scripts" / "run-tests.sh"), "uv", "run", "python", "-m", "unittest", *modules]
    return subprocess.call(cmd, cwd=str(ROOT), env=env)


def cmd_offline_replay(args) -> int:
    """Run the real production analyze pipeline offline against a recorded cache (zero external calls).

    Independently pins the recorded OpenAI legacy fixtures by default (provider/model env for the
    subprocess), regardless of ambient dotenv config; ``--provider``/``--model`` override.
    """
    from invest.dev.offline import replay_provider_env

    out = Path(args.out) if args.out else Path(args.cache_dir) / f"{args.ticker.lower()}_offline.json"
    pinned = replay_provider_env(
        getattr(args, "provider", None) or "openai",
        getattr(args, "model", None),
        task_routes=getattr(args, "task_routes", None),
        reasoning_effort=getattr(args, "reasoning_effort", None),
    )
    env = dict(os.environ, INVEST_OFFLINE="1", **pinned)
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
    payload = {
        "ticker": args.ticker,
        "provider": pinned["INVEST_AI_PROVIDER"],
        "model": pinned["INVEST_AI_MODEL"],
        "task_routes": pinned["INVEST_AI_TASK_ROUTES"] or None,
        "reasoning_effort": pinned["INVEST_AI_REASONING_EFFORT"] or None,
        "depth": args.depth,
        "exit_code": rc,
        "elapsed_seconds": elapsed,
        "output": str(out),
    }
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
    frozen = ROOT / "fixtures" / "real" / "research" / "m7_2g1_nflx_deep.json"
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
        demo_model = _default_eval_model() or "gpt-6.1-terra"
        base = dict(model=demo_model, role="forecast", prompt_version="v1", system="sys", user="evidence-A", max_output_tokens=500)
        key = cache.key(**base)
        first = ai.chat_json(**{"role": "forecast", "system": "sys", "user": "evidence-A"})
        cache.put(key, role="forecast", model=demo_model, prompt_version="v1", payload=first)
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


def _resolve_event_cik(ticker: str | None, evidence: str | None = None) -> str | None:
    if not ticker:
        return None
    candidates = []
    if evidence:
        candidates.append(Path(evidence))
    lower = str(ticker).lower()
    candidates.extend(
        [
            ROOT / ".cache" / "invest" / "analyze" / lower / "analysis.json",
            ROOT / ".cache" / "reports" / "research" / f"{lower}.json",
        ]
    )
    for path in candidates:
        if not path.exists():
            continue
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except Exception:  # pylint: disable=broad-except
            continue
        if isinstance(doc, dict) and isinstance(doc.get("results"), list) and doc["results"]:
            doc = doc["results"][0]
        identity = doc.get("identity") if isinstance(doc.get("identity"), dict) else {}
        cik = identity.get("cik") or identity.get("canonical_cik") or doc.get("cik")
        if cik:
            return str(cik).lstrip("0") or str(cik)
    return None


def _event_acquisition_requests(args, *, cik: str | None = None) -> list[dict]:
    ticker = (getattr(args, "ticker", None) or "").strip().upper()
    queries = [str(query).strip() for query in (getattr(args, "query", None) or []) if str(query).strip()]
    if not queries:
        queries = [f'{ticker} OR "{ticker}" regulators OR tariffs OR export controls OR supply OR competitors'.strip() if ticker else "export controls OR tariffs OR central bank OR supply chain"]
    sources = [str(source).strip().lower() for source in (getattr(args, "source", None) or []) if str(source).strip()]
    if not sources:
        sources = ["gdelt", "google_news_rss", "federal_register", "federal_reserve", "ecb"]
        if ticker:
            sources.append("finnhub")
        if cik:
            sources.append("sec_edgar")
        if getattr(args, "series", None):
            sources.append("fred")
    days = int(getattr(args, "days", 30) or 30)
    as_of = getattr(args, "as_of", None) or "2026-12-25"
    max_records = int(getattr(args, "max_records", 25) or 25)
    requests: list[dict] = []
    for source in dict.fromkeys(sources):
        if source == "gdelt":
            for query in queries[:3]:
                requests.append({"source_id": "gdelt", "query": query, "days": days, "max_records": max_records})
        elif source == "google_news_rss":
            for query in queries[:2]:
                requests.append({"source_id": "google_news_rss", "query": query, "max_items": min(max_records, 20)})
        elif source == "federal_register":
            for query in queries[:2]:
                requests.append({"source_id": "federal_register", "query": query, "days": max(days, 30), "per_page": min(max_records, 20)})
        elif source == "federal_reserve":
            requests.append({"source_id": "federal_reserve", "limit": 20})
        elif source == "ecb":
            requests.append({"source_id": "ecb", "limit": 20})
        elif source == "sec_edgar":
            if cik:
                requests.append({"source_id": "sec_edgar", "cik": cik, "days": max(days, 90), "max_filings": min(max_records, 20)})
        elif source == "finnhub":
            if ticker:
                from datetime import date, timedelta

                to_date = str(as_of)[:10]
                start = (date.fromisoformat(to_date) - timedelta(days=days)).isoformat()
                requests.append({"source_id": "finnhub", "symbol": ticker, "from_date": start, "to_date": to_date})
        elif source == "fred":
            for series_id in (getattr(args, "series", None) or [])[:3]:
                requests.append({"source_id": "fred", "series_id": series_id, "limit": 60})
    return requests


def _event_http_and_cache(args):
    from invest.config import env, load_dotenv
    from invest.data.policies import DEFAULT_PROVIDER_POLICIES
    from invest.dev.offline import offline_http

    cache_dir = Path(args.cache_dir) if getattr(args, "cache_dir", None) else (ROOT / ".cache" / "invest" / "events")
    cache_dir.mkdir(parents=True, exist_ok=True)
    if getattr(args, "live", False):
        os.environ.pop("INVEST_OFFLINE", None)
        load_dotenv()
        from invest.data.http import CachedHttpClient

        contact = env("SEC_USER_AGENT_CONTACT")
        user_agent = f"PersonalResearchInvest/0.1 (contact: {contact})" if contact and "@" in contact else "PersonalResearchInvest/0.1"
        return CachedHttpClient(cache_dir=cache_dir, user_agent=user_agent, min_interval_seconds=0.2, policies=DEFAULT_PROVIDER_POLICIES), cache_dir, "ACQUIRE_LIVE"
    return offline_http(cache_dir, policies=DEFAULT_PROVIDER_POLICIES), cache_dir, "ACQUIRE_CACHE_ONLY"


def cmd_acquire_news(args) -> int:
    """Acquire routed event/news metadata into the permitted shared HTTP cache without full analysis or AI."""
    from invest.analysis.event_sources import acquire_source_bundle, probe_source_entitlements

    http, cache_dir, mode = _event_http_and_cache(args)
    cik = getattr(args, "cik", None) or _resolve_event_cik(getattr(args, "ticker", None), getattr(args, "evidence", None))
    as_of = getattr(args, "as_of", None) or "2026-12-25"
    entitlement = probe_source_entitlements(http=http, as_of=as_of) if getattr(args, "probe", False) else None
    requests = _event_acquisition_requests(args, cik=cik) if not getattr(args, "probe_only", False) else []
    empty_bundle = {
        "schema": "m7_5_4b_source_acquisition_v1",
        "as_of": as_of,
        "requests": 0,
        "results": [],
        "items": [],
        "summary": {
            "providers_attempted": 0,
            "providers_operational": 0,
            "provider_errors": 0,
            "http_attempts": 0,
            "http_successes": 0,
            "unique_items": 0,
            "discovery_only_items": 0,
            "primary_items": 0,
        },
    }
    offline_refusal = None
    if requests:
        try:
            bundle = acquire_source_bundle(http=http, requests=requests, as_of=as_of)
        except Exception as exc:  # pylint: disable=broad-except
            if type(exc).__name__ != "OfflineViolation":
                raise
            offline_refusal = {"status": "offline_cache_miss", "detail": f"cache-only mode: {exc}", "requests": len(requests)}
            offline_rows = [
                {"source_id": req["source_id"], "status": "offline_cache_miss", "http_attempts": 0, "http_successes": 0, "items": [], "error": "no cached response for offline mode"}
                for req in requests
            ]
            bundle = {**empty_bundle, "results": offline_rows}
    else:
        bundle = empty_bundle
    payload = {
        "schema": "m7_5_4b_news_acquisition_command_v1",
        "mode": mode,
        "ticker": (getattr(args, "ticker", None) or "").upper() or None,
        "cik": cik,
        "as_of": as_of,
        "cache_dir": str(cache_dir),
        "requests": requests,
        "source_acquisition": bundle,
        "entitlement_probe": entitlement,
        "offline_cache_miss": offline_refusal is not None,
        "offline_refusal": offline_refusal,
        "ai_calls": 0,
        "ai_eur": 0.0,
        "note": "acquisition only: no research, classification, valuation, forecasting or AI is executed",
    }
    out_path = Path(args.out) if getattr(args, "out", None) else (cache_dir / (f"{str(getattr(args, 'ticker', '') or 'global').lower()}_news_acquisition.json"))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2, default=str) + "\n", encoding="utf-8")
    summary = {
        "mode": mode,
        "ticker": payload["ticker"],
        "cik": cik,
        "as_of": as_of,
        "requests": len(requests),
        "summary": bundle.get("summary") or {},
        "provider_statuses": {row.get("source_id"): row.get("status") for row in bundle.get("results") or []},
        "entitlement_summary": (entitlement or {}).get("summary"),
        "offline_cache_miss": offline_refusal is not None,
        "out": str(out_path),
        "ai_calls": 0,
        "ai_eur": 0.0,
    }
    print(json.dumps(summary, indent=2))
    return 2 if offline_refusal is not None else 0


def cmd_acquire_events(args) -> int:
    """Acquire event evidence (live if requested), deduplicate into the shared registry and persist events.

    Scope is event ingestion only: no full analysis, forecast, valuation or AI execution.
    """
    from invest.analysis.event_pipeline import _items_from_document
    from invest.analysis.event_registry import EventRegistry
    from invest.analysis.event_sources import acquire_source_bundle
    from invest.dev.stages import load_evidence

    ticker = str(args.ticker or "").strip().upper()
    evidence_path = args.evidence
    document = {}
    if evidence_path or ticker:
        if evidence_path:
            document = json.loads(Path(evidence_path).read_text(encoding="utf-8"))
            if isinstance(document, dict) and isinstance(document.get("results"), list) and document["results"]:
                document = document["results"][0]
        else:
            try:
                _path, document, _digest = load_evidence(ticker, None)
            except FileNotFoundError:
                cached_probe = Path(args.cache_dir) / f"{ticker.lower()}_news_acquisition.json" if getattr(args, "cache_dir", None) else None
                if cached_probe and cached_probe.exists():
                    document = {"ticker": ticker}
                else:
                    raise
    http, cache_dir, mode = _event_http_and_cache(args)
    as_of = getattr(args, "as_of", None) or document.get("as_of") or "2026-12-25"
    if getattr(args, "live", False):
        cik = args.cik or _resolve_event_cik(ticker, evidence_path)
        requests = _event_acquisition_requests(args, cik=cik)
        bundle = acquire_source_bundle(http=http, requests=requests, as_of=as_of)
        items = bundle.get("items") or []
    else:
        bundle = None
        # Offline: reuse cached/frozen acquisition bundle if present, else frozen document news/evidence items.
        cached_acquisition = cache_dir / f"{ticker.lower()}_news_acquisition.json" if ticker else None
        if cached_acquisition and cached_acquisition.exists():
            try:
                cached_payload = json.loads(cached_acquisition.read_text(encoding="utf-8"))
                bundle = cached_payload.get("source_acquisition")
            except Exception:  # pylint: disable=broad-except
                bundle = None
        items = (bundle or {}).get("items") or _items_from_document(document, as_of=as_of)
    registry = EventRegistry(cache_dir)
    ingest = registry.ingest_claims(items, discovered_at=as_of)
    touched_ids = sorted({*(ingest.get("created_event_ids") or []), *[row.get("event_id") for row in ingest.get("updated_events") or [] if row.get("event_id")]})
    touched_events = [registry.get(event_id) for event_id in touched_ids if registry.get(event_id) is not None]
    events_path = cache_dir / (f"{ticker.lower()}_events.json" if ticker else "events_result.json")
    result = {
        "schema": "m7_5_4b_events_command_v1",
        "mode": mode,
        "ticker": ticker or None,
        "as_of": as_of,
        "cache_dir": str(cache_dir),
        "acquired_items": len(items),
        "acquisition_summary": (bundle or {}).get("summary"),
        "ingest": ingest,
        "events": touched_events,
        "total_registry_events": len(registry.list_events()),
        "ai_calls": 0,
        "ai_eur": 0.0,
        "source_acquisition": bundle,
    }
    out_path = Path(args.out) if getattr(args, "out", None) else events_path
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, indent=2, default=str) + "\n", encoding="utf-8")
    summary = {
        "mode": mode,
        "ticker": ticker or None,
        "as_of": as_of,
        "acquired_items": len(items),
        "ingest_summary": ingest.get("summary"),
        "events": len(result["events"]),
        "out": str(out_path),
        "ai_calls": 0,
        "ai_eur": 0.0,
    }
    print(json.dumps(summary, indent=2))
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Fast development commands (offline by default).")
    sub = parser.add_subparsers(dest="command", required=True)

    p_test = sub.add_parser("test", help="Run targeted test modules via the locked runner.")
    p_test.add_argument("modules", nargs="*")
    p_test.set_defaults(func=cmd_test)

    p_report = sub.add_parser("report", help="Regenerate Markdown/HTML from a frozen report (zero external calls).")
    p_report.add_argument("report")
    p_report.add_argument("--out", default=None, help="Write regenerated Markdown to this path")
    p_report.add_argument("--html-out", default=None, help="Write regenerated interactive HTML to this path")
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
    p_rep.add_argument("--provider", default="openai", choices=("openai", "openrouter"), help="Replay provider (default: openai legacy fixtures)")
    p_rep.add_argument("--model", default=None, help="Replay model override (default: provider default)")
    p_rep.add_argument("--task-routes", default=None, help="Recorded INVEST_AI_TASK_ROUTES JSON override (default: cleared)")
    p_rep.add_argument("--reasoning-effort", default=None, help="Recorded global reasoning effort override (default: cleared)")
    p_rep.set_defaults(func=cmd_offline_replay)

    p_cap = sub.add_parser("capture-prompts", help="Capture assembled prompts from an offline pipeline replay.")
    p_cap.add_argument("ticker")
    p_cap.add_argument("--cache-dir", required=True)
    p_cap.add_argument("--as-of", default="2026-12-20T00:00:00Z")
    p_cap.add_argument("--depth", default="deep", choices=("quick", "standard", "deep"))
    p_cap.add_argument("--out", required=True)
    p_cap.add_argument("--provider", default="openai", choices=("openai", "openrouter"), help="Capture provider (default: openai legacy fixtures)")
    p_cap.add_argument("--model", default=None, help="Capture model override (default: provider default)")
    p_cap.add_argument("--task-routes", default=None, help="Recorded INVEST_AI_TASK_ROUTES JSON override (default: cleared)")
    p_cap.add_argument("--reasoning-effort", default=None, help="Recorded global reasoning effort override (default: cleared)")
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
    # Omitted model defers to run_role resolution (after dotenv for live calls); inspect resolves from env.
    p_eval.add_argument("--model", default=None, help="Model override (default: resolved provider model)")
    p_eval.set_defaults(func=cmd_eval_role)

    p_paired = sub.add_parser(
        "eval-paired",
        help="Compare frozen baseline vs candidate issuers (p50/p95 runtime, cost/accepted item, missed material findings vs explicit labels). Offline; no live calls.",
    )
    p_paired.add_argument("--baseline", required=True, help="Baseline run manifest or frozen analyze report JSON")
    p_paired.add_argument("--candidate", required=True, help="Candidate run manifest or frozen analyze report JSON")
    p_paired.add_argument("--labels", required=True, help="Explicit material-finding labels artifact (paired_eval_labels_v1); never derived from the baseline")
    p_paired.add_argument("--baseline-kind", default=None, choices=("measured", "synthetic"), help="Kind of baseline values (required for frozen reports; manifests must declare it)")
    p_paired.add_argument("--candidate-kind", default=None, choices=("measured", "synthetic"), help="Kind of candidate values (required for frozen reports; manifests must declare it)")
    p_paired.add_argument("--baseline-label", default=None, help="Display label for the baseline side")
    p_paired.add_argument("--candidate-label", default=None, help="Display label for the candidate side")
    p_paired.add_argument("--allow-unpaired", action="store_true", help="Compare over the ticker intersection only (unpaired issuers are reported)")
    p_paired.add_argument("--allow-mixed-kinds", action="store_true", help="Explicitly allow measured-vs-synthetic comparison (flagged in output)")
    p_paired.add_argument("--live-role", default=None, help="Explicit user-selected role for a capped eval-role hint (default: none; only classification_analyst default-suggested)")
    p_paired.add_argument("--live-report", default=None, help="Frozen report path embedded in the live-comparison hint command")
    p_paired.add_argument("--live-budget", type=float, default=0.05, help="EUR budget cap shown in the live-comparison hint (default: 0.05, matching eval-role)")
    p_paired.add_argument("--out", default=None, help="Also write the full JSON result to this path")
    p_paired.set_defaults(func=cmd_eval_paired)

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

    p_news = sub.add_parser("acquire-news", help="Acquire routed news/event metadata and probe source entitlements (no full analysis/AI).")
    p_news.add_argument("--ticker", default=None)
    p_news.add_argument("--query", action="append", default=[], help="Research query (repeatable)")
    p_news.add_argument("--source", action="append", default=[], help="Source id from invest.analysis.event_sources.SOURCE_CATALOG")
    p_news.add_argument("--cik", default=None, help="SEC CIK for SEC filings (identity must be verified, never guessed)")
    p_news.add_argument("--series", action="append", default=[], help="FRED/ALFRED series_id for macro vintages")
    p_news.add_argument("--evidence", default=None, help="Frozen analysis/event document used only to resolve a verified CIK")
    p_news.add_argument("--as-of", default=None)
    p_news.add_argument("--days", type=int, default=30)
    p_news.add_argument("--max-records", type=int, default=25, dest="max_records")
    p_news.add_argument("--probe", action="store_true", help="Probe source entitlements (bounded) in addition to acquisition")
    p_news.add_argument("--probe-only", action="store_true", dest="probe_only")
    p_news.add_argument("--cache-dir", default=None, help="Shared permitted cache directory (default .cache/invest/events)")
    p_news.add_argument("--offline", action="store_true", help="Cache-only (default)")
    p_news.add_argument("--live", action="store_true", help="Explicitly permit live public HTTP acquisition")
    p_news.add_argument("--out", default=None)
    p_news.set_defaults(func=cmd_acquire_news)

    p_events = sub.add_parser("acquire-events", help="Ingest acquired/frozen event evidence into the shared canonical event registry (no full analysis/AI).")
    p_events.add_argument("--ticker", default=None)
    p_events.add_argument("--evidence", default=None, help="Frozen analysis document or event bundle JSON")
    p_events.add_argument("--query", action="append", default=[])
    p_events.add_argument("--source", action="append", default=[])
    p_events.add_argument("--cik", default=None)
    p_events.add_argument("--series", action="append", default=[])
    p_events.add_argument("--as-of", default=None)
    p_events.add_argument("--days", type=int, default=30)
    p_events.add_argument("--max-records", type=int, default=25, dest="max_records")
    p_events.add_argument("--cache-dir", default=None)
    p_events.add_argument("--offline", action="store_true", help="Cache/frozen-only (default)")
    p_events.add_argument("--live", action="store_true", help="Explicitly permit live event acquisition before ingestion")
    p_events.add_argument("--out", default=None)
    p_events.set_defaults(func=cmd_acquire_events)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
