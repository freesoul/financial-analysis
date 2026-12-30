"""Targeted single-AI-role evaluation against frozen real evidence (Milestone 7.3.5).

Lets a developer work on one role (e.g. ``classification_analyst`` or a company-research role) without running a
full analysis:

- assemble/inspect the exact prompt that production would send for that role,
- estimate tokens and cost,
- inject a recorded response for offline testing/validation (no network, no spend),
- optionally request ONE live evaluation (explicit ``live=True``) with a budget/call cap.

Frozen evidence comes from either (a) a recorded prompt artifact written by ``capture-prompts`` (the exact
requests from an offline pipeline replay), or (b) a frozen ``analyze`` report for roles whose prompt can be
rebuilt from it (``classification_analyst``).

This utility never represents a fixture injection as proof that a changed prompt preserves live AI quality.
"""

from __future__ import annotations

# Deferred imports keep invest.dev light and avoid import cycles; pylint: disable=import-outside-toplevel
import contextlib
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

from ..ai.pricing import compute_cost_usd, usd_to_eur
from ..ai.provider import (
    PROVIDER_DEFAULT_MODELS,
    SUPPORTED_AI_PROVIDERS,
    ai_api_key_env_var,
    configured_ai_api_key,
    global_ai_reasoning_effort,
    normalize_reasoning_effort,
    parse_ai_task_routes,
    resolve_ai_config,
    resolve_ai_provider,
    resolve_ai_task_config,
)
from ..company.ai import BudgetExceededError, OpenAIClient
from ..config import load_dotenv
from ..data.http import CachedHttpClient, OfflineViolation
from ..data.policies import DEFAULT_PROVIDER_POLICIES
from ..errors import AuthenticationError, ProviderError, ValidationError

COMPANY_ROLES = (
    "business_model",
    "segments_and_moat",
    "financials_management_guidance",
    "red_flags",
    "peer_discovery",
    "news_and_conditions",
    "synthesis",
)


def estimate_tokens(system: str, user: str) -> dict:
    """Return typical and conservative token estimates for a prompt (no tokenizer dependency)."""
    chars = len(system) + len(user)
    return {
        "chars": chars,
        "typical_tokens": max(1, chars // 4),
        "conservative_tokens": max(1, chars // 3 + 64),
    }


def estimate_cost(system: str, user: str, max_output_tokens: int, *, model: str | None = None, provider: str | None = None, cached: bool = False) -> dict:
    """Estimate cost if the prompt is billed at standard (or cached-input) rates with full output use."""
    model = resolve_ai_config(provider, model=model).model
    tokens = estimate_tokens(system, user)
    cached_tokens = tokens["conservative_tokens"] if cached else 0
    usd = compute_cost_usd(model, input_tokens=tokens["conservative_tokens"], cached_input_tokens=cached_tokens, output_tokens=max_output_tokens)
    return {**tokens, "max_output_tokens": max_output_tokens, "model": model, "cached_input": cached, "estimated_cost_usd": round(usd, 6), "estimated_cost_eur": round(usd_to_eur(usd), 6)}


def load_prompt_artifact(path: Path | str) -> dict:
    """Load a recorded prompt artifact (``{ticker, as_of, prompts: [...]}``)."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("prompts"), list):
        raise ValueError("prompt artifact must be a dict with a 'prompts' list")
    return data


def select_prompts(artifact: dict, role: str) -> list[dict]:
    """Return prompts in the artifact matching a role name or a ``role:`` prefix (e.g. forecast_planner)."""
    prompts = artifact.get("prompts") or []
    exact = [p for p in prompts if p.get("role") == role]
    if exact:
        return exact
    prefix = [p for p in prompts if str(p.get("role", "")).startswith(f"{role}:")]
    return prefix


def extract_evidence_ids(user: str) -> list[str]:
    """Extract evidence reference codes/ids present in a prompt (used to validate a recorded response)."""
    refs = set(re.findall(r'"ref"\s*:\s*"([^"]+)"', user))
    canonical = set(re.findall(r'"evidence_id"\s*:\s*"([^"]+)"', user))
    return sorted(refs | canonical)


def validate_recorded_response(role: str, user: str, payload: dict) -> dict:
    """Best-effort offline validation of a recorded response against the prompt's evidence ids."""
    from ..company.ai import validate_citations

    evidence_ids = extract_evidence_ids(user)
    result: dict = {"role": role, "valid": True, "errors": [], "evidence_ids_referenced": len(evidence_ids)}
    if not evidence_ids:
        return result
    try:
        validate_citations(payload, set(evidence_ids))
    except (ValidationError, ValueError, TypeError, KeyError, AttributeError) as exc:
        result["valid"] = False
        result["errors"].append(f"{type(exc).__name__}: {exc}")
    return result


def build_classification_prompt_from_report(report_path: Path | str, ticker: str | None = None) -> dict:
    """Build the classification prompt for a company from a frozen ``analyze`` report."""
    from ..analysis.classification import (
        CLASSIFICATION_MAX_OUTPUT_TOKENS,
        CLASSIFICATION_REASONING_EFFORT,
        build_classification_messages,
    )
    from ..analysis.orchestrator import _available_template_ids

    report = json.loads(Path(report_path).read_text(encoding="utf-8"))
    results = report.get("results") or []
    if ticker:
        results = [r for r in results if str(r.get("ticker", "")).upper() == ticker.upper()]
    if not results:
        raise ValueError(f"ticker {ticker!r} not found in {report_path}")
    result = results[0]
    market = result.get("market") or {}
    evidence = result.get("evidence") or []
    # Production passes the valuation-template registry ids as available templates (not the archetype vocab).
    system, user = build_classification_messages(market, evidence, available_templates=_available_template_ids())
    return {
        "ticker": result.get("ticker"),
        "role": "classification_analyst",
        "system": system,
        "user": user,
        "max_output_tokens": CLASSIFICATION_MAX_OUTPUT_TOKENS,
        "reasoning_effort": CLASSIFICATION_REASONING_EFFORT,
        "prompt_cache_key": None,
    }


def build_company_role_prompt_from_report(report_path: Path | str, role: str, ticker: str | None = None) -> dict:
    """Build a company-research role prompt from a frozen ``analyze`` report (offline, production-identical)."""
    from ..analysis.research import company_role_inputs
    from ..company.analysis import SYSTEM_PROMPT, _role_schema, _role_user_message
    from ..company.prompt_context import build_role_tail, build_shared_context

    report = json.loads(Path(report_path).read_text(encoding="utf-8"))
    results = report.get("results") or []
    if ticker:
        results = [r for r in results if str(r.get("ticker", "")).upper() == ticker.upper()]
    if not results:
        raise ValueError(f"ticker {ticker!r} not found in {report_path}")
    result = results[0]
    financial_package = result.get("financial_package") or {}
    company_inputs = financial_package.get("company_inputs") or {}
    company, evidence, facts, metrics, conditions = company_role_inputs(
        profile=result.get("profile") or {},
        company_inputs=company_inputs,
        history=company_inputs.get("history") or [],
        evidence=result.get("evidence") or [],
        conditions_report=result.get("conditions_report") or {},
        market=result.get("market") or {},
        peers=result.get("peers") or {},
        financial_data_quality=result.get("financial_data_quality") or financial_package.get("financial_data_quality") or {},
    )
    shared = build_shared_context(company, evidence, facts, metrics, conditions)
    tail_json, tail_map, _next = build_role_tail(
        role,
        shared["remaining"],
        start_index=len(shared["context"]["evidence"]) + 1,
        doc_of=shared["doc_of"],
    )
    user = _role_user_message(role, company.get("name") or "", _role_schema(role, company["company_id"]), shared_json=shared["json"], role_tail_json=tail_json)
    return {
        "ticker": result.get("ticker"),
        "role": role,
        "system": SYSTEM_PROMPT,
        "user": user,
        "max_output_tokens": 1800,
        "reasoning_effort": None,
        "prompt_cache_key": None,
        "ref_to_id": {**shared["ref_to_id"], **tail_map},
    }


def capture_prompts_in_process(
    *,
    tickers: list[str],
    cache_dir: Path | str,
    as_of: str,
    depth: str,
    budget_eur: float = 5.0,
    output: Path | str | None = None,
    provider: str | None = "openai",
    model: str | None = None,
    task_routes: str | None = None,
    reasoning_effort: str | None = None,
) -> dict:
    """Run the offline pipeline in-process and capture every assembled prompt for the roles.

    Offline replay only: the cache dir must already contain the recorded evidence and AI responses. Returns the
    artifact dict and optionally writes it to ``output``.

    Prompt capture independently pins the recorded OpenAI legacy fixtures by default
    (``provider="openai"``, Terra unless ``model`` overrides it; ambient task routes/reasoning
    cleared), regardless of ambient ``INVEST_AI_PROVIDER``/dotenv configuration; pass
    ``provider``/``model``/``task_routes``/``reasoning_effort`` to capture against other recorded
    fixtures reproducibly. The artifact records the actual provider/model/routes/effort.
    """
    from .. import cli as cli_module
    from ..company import ai as ai_module

    captured: list[dict] = []
    original = ai_module.OpenAIClient.chat_json

    def _hook(self, role, system, user, **kwargs):  # type: ignore[no-untyped-def]
        _effective = resolve_ai_task_config(
            str(role),
            getattr(self, "provider", None) or _config.provider,
            getattr(self, "model", None) or _config.model,
            baseline_reasoning_effort=getattr(self, "reasoning_effort", None),
            call_reasoning_effort=kwargs.get("reasoning_effort"),
        )
        captured.append(
            {
                "role": role,
                "system": system,
                "user": user,
                "provider": _effective.provider,
                "model": _effective.model,
                "reasoning_effort": _effective.reasoning_effort,
                "max_output_tokens": kwargs.get("max_output_tokens"),
                "prompt_cache_key": kwargs.get("prompt_cache_key") or getattr(self, "prompt_cache_key", None),
            }
        )
        return original(self, role, system, user, **kwargs)

    _pinned_provider = resolve_ai_provider(provider or "openai")
    _config = resolve_ai_config(_pinned_provider, model=model or PROVIDER_DEFAULT_MODELS[_pinned_provider])
    _routes_record: dict = {}
    _routes_value = ""
    if task_routes is not None:
        _routes_record = {key: route.to_dict() for key, route in sorted(parse_ai_task_routes(task_routes).items())}
        _routes_value = task_routes
    _reasoning_record = normalize_reasoning_effort(reasoning_effort, source="reasoning_effort") if reasoning_effort is not None else None
    pinned_env = {
        "INVEST_OFFLINE": "1",
        "INVEST_AI_PROVIDER": _config.provider,
        "INVEST_AI_MODEL": _config.model,
        "INVEST_AI_TASK_ROUTES": _routes_value,
        "INVEST_AI_REASONING_EFFORT": _reasoning_record or "",
    }
    previous_env = {key: os.environ.get(key) for key in pinned_env}
    os.environ.update(pinned_env)
    ai_module.OpenAIClient.chat_json = _hook
    artifact: dict[str, Any] = {
        "tickers": tickers,
        "as_of": as_of,
        "depth": depth,
        "provider": _config.provider,
        "model": _config.model,
        "task_routes": _routes_record,
        "reasoning_effort": _reasoning_record,
        "prompts": captured,
    }
    try:
        argv = ["analyze", ",".join(tickers), "--offline", "--cache-dir", str(cache_dir), "--as-of", as_of, "--research-depth", depth, "--budget", str(budget_eur), "--format", "json"]
        if output:
            argv += ["--output", str(output)]
        with contextlib.suppress(SystemExit):
            cli_module.main(argv)
    finally:
        ai_module.OpenAIClient.chat_json = original
        for key, previous in previous_env.items():
            if previous is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = previous
    artifact["prompt_count"] = len(captured)
    return artifact


def run_role(
    prompt: dict,
    *,
    live: bool = False,
    budget_eur: float = 0.05,
    max_output_tokens: int | None = None,
    model: str | None = None,
) -> dict:
    """Evaluate one role prompt: inspect/estimate, or perform ONE explicit live call (budget-capped).

    Dotenv is loaded for both inspect and live modes (no network either way), so configured
    providers/routes/defaults are reflected in the estimate; an omitted model is resolved only
    after dotenv is loaded.
    """
    system = prompt["system"]
    user = prompt["user"]
    max_out = int(max_output_tokens or prompt.get("max_output_tokens") or 700)
    load_dotenv()
    _baseline = resolve_ai_config(model=model)
    # Effective routing for this prompt's role (captured roles already carry any ``:ticker``
    # suffix; matching handles it without adding prefixes).
    _effective = resolve_ai_task_config(
        str(prompt.get("role") or "role_eval"),
        _baseline.provider,
        _baseline.model,
        baseline_reasoning_effort=global_ai_reasoning_effort(),
        call_reasoning_effort=prompt.get("reasoning_effort"),
    )
    report: dict[str, Any] = {
        "role": prompt.get("role"),
        "provider": _effective.provider,
        "model": _effective.model,
        "reasoning_effort": _effective.reasoning_effort,
        "task_route": _effective.matched_route,
        "prompt_chars": len(system) + len(user),
        "tokens": estimate_tokens(system, user),
        "cost_standard": estimate_cost(system, user, max_out, model=_effective.model, provider=_effective.provider),
        "cost_if_prompt_cached": estimate_cost(system, user, max_out, model=_effective.model, provider=_effective.provider, cached=True),
        "max_output_tokens": max_out,
        "live": False,
    }
    if not live:
        return report
    api_key = configured_ai_api_key(_effective.provider)
    if not api_key:
        report["live_error"] = f"{ai_api_key_env_var(_effective.provider)} is not configured"
        return report
    # Live is explicit opt-in: isolate the ambient offline default for THIS call only, restoring the exact
    # previous value afterwards (an unset variable stays unset).
    previous_offline = os.environ.get("INVEST_OFFLINE")
    os.environ.pop("INVEST_OFFLINE", None)
    try:
        with tempfile.TemporaryDirectory(prefix="invest_role_eval_") as tmp:
            http = CachedHttpClient(
                cache_dir=Path(tmp),
                user_agent="PersonalResearchInvest/0.1",
                policies={provider_id: DEFAULT_PROVIDER_POLICIES[provider_id] for provider_id in SUPPORTED_AI_PROVIDERS},
                min_interval_seconds=0,
            )
            client = OpenAIClient(
                api_key=api_key,
                provider=_effective.provider,
                budget_eur=budget_eur,
                http=http,
                cache_dir=Path(tmp),
                usage_root=Path(tmp),
                max_calls=1,
                model=_effective.model,
                reasoning_effort=_effective.reasoning_effort,
            )
            client.use_result_cache = False
            try:
                payload = client.chat_json(
                    str(prompt.get("role") or "role_eval"),
                    system,
                    user,
                    max_output_tokens=max_out,
                    reasoning_effort=prompt.get("reasoning_effort"),
                    prompt_cache_key=prompt.get("prompt_cache_key"),
                )
                report["live"] = True
                report["response_keys"] = sorted(payload.keys()) if isinstance(payload, dict) else None
                report["response_chars"] = len(json.dumps(payload))
            except (AuthenticationError, ProviderError, BudgetExceededError, OfflineViolation, ValidationError, ValueError, KeyError) as exc:
                report["live_error"] = f"{type(exc).__name__}: {exc}"
                report["live"] = True
            usage = client.usage_summary()
            report["usage"] = {
                "calls": usage.get("calls"),
                "input_tokens": usage.get("input_tokens"),
                "output_tokens": usage.get("output_tokens"),
                "cached_input_tokens": usage.get("cached_input_tokens"),
                "reasoning_tokens": usage.get("reasoning_tokens"),
                "estimated_cost_eur": usage.get("estimated_cost_eur"),
            }
    finally:
        if previous_offline is None:
            os.environ.pop("INVEST_OFFLINE", None)
        else:
            os.environ["INVEST_OFFLINE"] = previous_offline
    return report


__all__ = [
    "COMPANY_ROLES",
    "build_classification_prompt_from_report",
    "build_company_role_prompt_from_report",
    "capture_prompts_in_process",
    "estimate_cost",
    "estimate_tokens",
    "extract_evidence_ids",
    "load_prompt_artifact",
    "run_role",
    "select_prompts",
    "validate_recorded_response",
]
