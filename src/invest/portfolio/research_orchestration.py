# pylint: disable=missing-function-docstring,missing-class-docstring,too-many-arguments,too-many-locals,too-many-branches,too-many-statements,line-too-long,import-outside-toplevel,protected-access,broad-exception-caught
"""Milestone 7.4 WP4 — automatic portfolio research orchestration.

This module plans and (optionally) executes issuer research for a portfolio without
requiring hand-written per-company JSON files:

``build_research_plan`` deterministically inspects the existing cached analyses
(exported ``*.json`` wrappers included, plus ``<ticker>/analysis.json`` under the
analysis cache root) through the shared
:class:`invest.redflags.portfolio_service._AnalysisLibrary`, classifies each unique
economic issuer as available-current / stale / missing / incompatible, plans a
progressive research depth, estimates provider requests, AI calls, tokens and
expenditure with :mod:`invest.ai.pricing`, and ranks issuers by expected decision
value. It makes **no** network or paid AI calls.

``execute_research_plan`` then works through the plan in priority order with
per-issuer isolation and a deterministic budget cap, reusing the existing
``_acquire_analyses`` acquisition chain (or an injected ``acquire_fn``). In offline
mode it only reports cached availability and never touches the network. Completed
work is preserved in a lightweight resume state (issuer ids, depths and outcome
labels only — no balances, no secrets, no full analyses) that can be persisted to a
caller-supplied private state path and resumed later.

Privacy: plan/execution outputs contain NAV *fractions* and research-cost estimates,
never absolute portfolio balances.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import re
import sys
import time
import uuid
from collections import deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import UTC, datetime
from pathlib import Path
from statistics import median

from .. import progress as _progress
from ..ai.cli import _DEFAULT_DEPTH_PROFILE
from ..ai.pricing import compute_cost_usd, pricing_for, usd_to_eur
from ..ai.provider import (
    DEFAULT_AI_PROVIDER,
    PROVIDER_DEFAULT_MODELS,
    ai_routing_fingerprint,
    ai_routing_profile,
    global_ai_reasoning_effort,
    parse_ai_task_routes,
    provider_for_model,
    resolve_ai_config,
)
from ..coercion import as_text as _text
from ..coercion import to_float as _num
from ..errors import QuotaExhaustedError
from ..redflags.portfolio_service import (
    DEFAULT_ANALYSES_DIR,
    DEFAULT_CACHE_DIR,
    _acquire_analyses,
    _analysis_as_of_dt,
    _AnalysisLibrary,
    _as_datetime,
    _date_text,
    _is_fund_like,
    _normalise_name,
    _normalise_symbol,
    _position_aliases,
    _symbol_quality,
    _union_groups,
    resolve_positions,
)
from .memory_probe import MemorySample
from .research_outcomes import (
    DEPTHS,
    POLICY_CONTRACT_VERSION,
    coverage_contract,
    depth_rank,
    derive_outcome,
    outcome_fields,
    stage_presence,
)
from .research_outcomes import STAGE_NAMES as _STAGE_NAMES
from .research_policy import POLICY_VERSION, SEVERITY_VALUES, select_target_depth
from .research_signals import news_signal_from_assessment

PLAN_SCHEMA = "portfolio_research_plan_v1"
EXECUTION_SCHEMA = "portfolio_research_execution_v1"
RESUME_SCHEMA = "portfolio_research_resume_v1"
DEFAULT_MODEL = "gpt-6.1-terra"
DEFAULT_STALE_AFTER_DAYS = 90

_DEPTHS = DEPTHS
_PROVIDER_REQUESTS = {"quick": 14, "standard": 26, "deep": 40}
DEFAULT_PARALLEL_WORKERS = 4
MAX_PARALLEL_WORKERS = 16
_RATE_LIMIT_MAX_RETRIES = 3
_RATE_LIMIT_BACKOFF_BASE_SECONDS = 0.1
_RATE_LIMIT_BACKOFF_MAX_SECONDS = 30.0

# Memory-pressure admission control for live issuer acquisition. A previous
# ``--parallelize 8`` run was killed by the kernel at ~13.9 GiB RSS with swap
# full, so the requested worker count is only a ceiling: real workloads start
# with a single admitted issuer and earn each additional concurrent slot only
# after a bounded observation — a terminal attempt has completed while later
# periodic samples still show healthy headroom (see ``_refresh_memory``).
# Headroom is the sampler's effective available bytes (Linux MemAvailable
# and/or finite cgroup headroom with inactive-file reclaim credit; swap is
# never counted). Fractions use the binding source's capacity as denominator
# (host total or the binding cgroup limit), and the absolute byte thresholds
# scale down to that fraction for small containers:
#   critical  available <= min(1 GiB, 10% of reference)   -> admit 0, then defer
#   pressure  available <= min(2 GiB, 20% of reference)   -> admit 1
#   reduced   fraction < 35%                             -> admit ceil(requested/2)
#   healthy   otherwise                                  -> admit requested (ramp permitting)
#   unknown   no telemetry                               -> admit requested (ramp permitting)
# There is no protection for already-running work: admission only gates new
# launches, and a running acquisition may exhaust RAM or be killed.
_MEMORY_STARTUP_CAP = 1
_MEMORY_SAMPLE_INTERVAL_SECONDS = 2.0
_MEMORY_MIN_SAMPLE_INTERVAL_SECONDS = 0.01
_MEMORY_CRITICAL_FRACTION = 0.10
_MEMORY_CRITICAL_BYTES = 1 << 30
_MEMORY_PRESSURE_FRACTION = 0.20
_MEMORY_PRESSURE_BYTES = 2 << 30
_MEMORY_COMFORTABLE_FRACTION = 0.35
_MEMORY_NO_INFLIGHT_GUARANTEE = (
    "no protection for already-running work: memory admission only gates new launches, "
    "and a running acquisition may exhaust RAM or be killed"
)


def resolve_parallel_workers(value=None, *, default: int = 1) -> int:
    """Normalise a ``--parallelize``/``max_workers`` value to a bounded worker count."""
    if value is True:
        return DEFAULT_PARALLEL_WORKERS
    if value is False or value is None or (isinstance(value, str) and not value.strip()):
        return max(1, min(MAX_PARALLEL_WORKERS, int(default or 1)))
    try:
        return max(1, min(MAX_PARALLEL_WORKERS, int(value)))
    except (TypeError, ValueError):
        return max(1, min(MAX_PARALLEL_WORKERS, int(default or 1)))


def _probe_system_memory() -> MemorySample:
    """Default memory sampler (Linux probe); tests may patch this name or the probe module."""
    from .memory_probe import sample_memory  # pylint: disable=import-outside-toplevel

    return sample_memory()


def _coerce_memory_sample(value) -> MemorySample:
    """Normalise a sampler result (probe sample, plain dict, byte count, or None)."""
    if isinstance(value, MemorySample):
        return value
    if isinstance(value, bool) or value is None:
        return MemorySample()
    if isinstance(value, (int, float)):
        available = max(0, int(value))
        return MemorySample(effective_available_bytes=available, source="injected")
    if isinstance(value, dict):
        def _bytes(*keys: str) -> int | None:
            for key in keys:
                raw = value.get(key)
                if isinstance(raw, (int, float)) and not isinstance(raw, bool):
                    return max(0, int(raw))
            return None

        mem_available = _bytes("mem_available_bytes")
        cgroup_headroom = _bytes("cgroup_headroom_bytes")
        explicit = _bytes("effective_available_bytes", "available_bytes", "headroom_bytes")
        mem_total = _bytes("mem_total_bytes", "total_bytes")
        cgroup_limit = _bytes("cgroup_limit_bytes")
        # Minimum across every supplied headroom source, with the reference
        # belonging to the binding (minimum) source — mirroring the probe.
        candidates: list[tuple[int, int | None]] = []
        if mem_available is not None:
            candidates.append((mem_available, mem_total))
        if cgroup_headroom is not None:
            candidates.append((cgroup_headroom, cgroup_limit))
        if explicit is not None:
            candidates.append((explicit, _bytes("reference_total_bytes") or mem_total or cgroup_limit))
        effective = min((available for available, _ref in candidates), default=None)
        reference = None
        if candidates:
            minimum = min(available for available, _ref in candidates)
            winning_refs = [ref for available, ref in candidates if available == minimum and ref]
            fallback_refs = [ref for _available, ref in candidates if ref]
            reference = max(winning_refs) if winning_refs else (max(fallback_refs) if fallback_refs else None)
        return MemorySample(
            mem_total_bytes=mem_total,
            mem_available_bytes=mem_available,
            cgroup_limit_bytes=cgroup_limit,
            cgroup_current_bytes=_bytes("cgroup_current_bytes"),
            cgroup_headroom_bytes=cgroup_headroom,
            effective_available_bytes=effective,
            reference_total_bytes=reference,
            source=str(value.get("source") or "injected"),
            cgroup_kind=str(value["cgroup_kind"]) if value.get("cgroup_kind") else None,
            cgroup_inactive_file_bytes=_bytes("cgroup_inactive_file_bytes"),
            cgroup_adjusted_current_bytes=_bytes("cgroup_adjusted_current_bytes"),
        )
    return MemorySample()


def _memory_thresholds(sample: MemorySample) -> tuple[int, int]:
    """Effective ``(critical, pressure)`` byte thresholds for a sample.

    Absolute defaults (1 GiB / 2 GiB) scale down to the tier fraction of the
    binding reference capacity, so a small cgroup limit is not permanently
    critical merely because its total budget is below the host defaults.
    """
    reference = sample.reference_total_bytes
    if not reference:
        return _MEMORY_CRITICAL_BYTES, _MEMORY_PRESSURE_BYTES
    return (
        min(_MEMORY_CRITICAL_BYTES, int(_MEMORY_CRITICAL_FRACTION * reference)),
        min(_MEMORY_PRESSURE_BYTES, int(_MEMORY_PRESSURE_FRACTION * reference)),
    )


def _classify_memory_sample(sample: MemorySample, requested_workers: int) -> tuple[str, int, str | None, float | None]:
    """Map a sample to ``(tier, tier_cap, low_memory_reason, available_fraction)``."""
    requested = max(1, int(requested_workers or 1))
    available = sample.effective_available_bytes
    if available is None:
        return "unknown", requested, None, None
    reference = sample.reference_total_bytes
    fraction = (available / reference) if reference else None
    gib = available / float(1 << 30)
    context = (
        f"effective available {gib:.2f} GiB"
        + (f" ({fraction:.1%} of reference)" if fraction is not None else "")
        + f" via {sample.source}"
    )
    critical_bytes, pressure_bytes = _memory_thresholds(sample)
    if available <= critical_bytes:
        return "critical", 0, f"critical_low_memory: {context} is at or below the critical threshold ({critical_bytes / float(1 << 30):.2f} GiB)", fraction
    if available <= pressure_bytes:
        return "pressure", 1, f"low_memory_pressure: {context} is at or below the pressure threshold ({pressure_bytes / float(1 << 30):.2f} GiB)", fraction
    if fraction is not None and fraction < _MEMORY_COMFORTABLE_FRACTION:
        return "reduced", max(1, (requested + 1) // 2), f"reduced_memory_headroom: {context}", fraction
    return "healthy", requested, None, fraction


def _warn_memory(message: str) -> None:
    """Warn on stderr even when progress is disabled/non-TTY; throttling is the caller's job.

    The progress reporter is thread-safe and writes to stderr, but ``info`` is a
    no-op unless a task is active and progress is enabled (auto = TTY only).
    Use it when observable, otherwise write the warning directly to stderr so
    redirected/logged runs still surface falling headroom.
    """
    text = f"memory pressure: {message}"
    try:
        reporter = _progress.get_reporter()
        if reporter.enabled and reporter.current_task() is not None:
            reporter.info(text)
            return
    except Exception:  # pylint: disable=broad-except
        pass
    with contextlib.suppress(OSError, ValueError):
        print(f"[invest] {text}", file=sys.stderr, flush=True)


# --------------------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------------------


def _normalise_mode(mode: str | None, depth: str | None) -> str:
    raw = _text(depth or mode or "auto").casefold().replace("-", "_").replace(" ", "_")
    aliases = {
        "cached_only": "cached_only",
        "cached": "cached_only",
        "offline": "cached_only",
        "offline_cached": "cached_only",
        "auto": "auto",
        "adaptive": "auto",
        "automatic": "auto",
        "quick": "quick",
        "standard": "standard",
        "deep": "deep",
    }
    return aliases.get(raw, "auto")


def _source_label(source) -> str | None:
    text = _text(source)
    if not text:
        return None
    if text in {"live_analysis", "statements_only"}:
        return text
    path = Path(text)
    if path.name == "analysis.json":
        return f"{path.parent.name}/analysis.json"
    return path.name


def _stage_presence(analysis: dict | None) -> tuple[list[str], list[str]]:
    return stage_presence(analysis)


def _estimate(depth: str | None, *, model: str, reuse_discount: bool = False, calibrated_cost_eur: float | None = None, calibration_key: str | None = None) -> dict:
    """Deterministic per-issuer *predicted* cost for a planned research depth (no paid calls).

    WP5: a settled-cost calibration (median actual spend for the same depth/cache
    bucket) supersedes the depth default and is labelled as such; a reuse discount is
    only ever applied by the caller for a genuine incremental upgrade over a current
    cache — never for a forced refresh (see :func:`_shared_cache_decision`).
    """
    empty = {
        "provider_requests": 0,
        "ai_calls": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "total_tokens": 0,
        "cost_usd": 0.0,
        "cost_eur": 0.0,
        "predicted_cost_eur": 0.0,
        "spend_type": "predicted",
        "model": model,
        "basis": "cached_no_research",
        "reuse_discount": 0.0,
        "calibration_key": None,
    }
    if depth not in _DEPTHS:
        return empty
    profile = dict(_DEFAULT_DEPTH_PROFILE.get(depth, _DEFAULT_DEPTH_PROFILE["standard"]))
    calibrated = calibrated_cost_eur is not None and float(calibrated_cost_eur) >= 0
    factor = 0.5 if (reuse_discount and not calibrated) else 1.0
    calls = max(1, round(profile["calls"] * factor)) if factor != 1.0 else profile["calls"]
    input_tokens = round(profile["input_tokens"] * factor)
    output_tokens = round(profile["output_tokens"] * factor)
    cached_tokens = round(profile.get("cached_input_tokens", 0) * factor)
    fallback_model = PROVIDER_DEFAULT_MODELS[provider_for_model(model) or "openrouter"]
    effective_model = model if model in _DEFAULT_DEPTH_PROFILE or _known_model(model) else fallback_model
    try:
        cost_usd = compute_cost_usd(effective_model, input_tokens=input_tokens, cached_input_tokens=cached_tokens, output_tokens=output_tokens)
    except Exception:
        cost_usd = compute_cost_usd(fallback_model, input_tokens=input_tokens, cached_input_tokens=cached_tokens, output_tokens=output_tokens)
        effective_model = fallback_model
    cost_eur = round(usd_to_eur(cost_usd), 6)
    if calibrated:
        cost_eur = round(float(calibrated_cost_eur), 6)
        eur_per_usd = float(usd_to_eur(1.0) or 0.0)
        cost_usd = round(cost_eur / eur_per_usd, 6) if eur_per_usd > 0 else cost_usd
    return {
        "provider_requests": round(_PROVIDER_REQUESTS[depth] * (0.7 if factor != 1.0 else 1.0)),
        "ai_calls": calls,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": input_tokens + output_tokens,
        "cost_usd": round(cost_usd, 6),
        "cost_eur": cost_eur,
        "predicted_cost_eur": cost_eur,
        "spend_type": "predicted",
        "model": effective_model,
        "basis": "settled_cost_calibration" if calibrated else ("depth_default_with_reuse_discount" if reuse_discount else "depth_default"),
        "reuse_discount": 0.5 if (reuse_discount and not calibrated) else 0.0,
        "calibration_key": calibration_key if calibrated else None,
    }


def _known_model(model: str) -> bool:
    try:
        pricing_for(model)
        return True
    except Exception:
        return False


def _shared_cache_decision(
    *,
    cache_status: str | None = None,
    planned_depth: str | None = None,
    coverage_action: str | None = None,
    refresh_selected: bool = False,
    full_refresh: bool = False,
    event_gap: bool = False,
    needs_refresh: bool = False,
    identity_status: str | None = None,
    achieved_depth: str | None = None,
    effective_mode: str | None = None,
) -> dict:
    """Single cache/refresh decision shared by planning (estimates) and execution.

    Forced refreshes — explicit selection/full refresh, stale cache, unaddressed
    material events, or a ``refresh`` coverage action — are never discount-eligible.
    Only a genuine incremental upgrade over an available-current cache may reuse at a
    discount, and even then only when no settled-cost calibration supersedes it.
    """
    forced = bool(refresh_selected or full_refresh or event_gap or cache_status == "available_stale" or coverage_action == "refresh")
    if identity_status == "conflict":
        action, reason = "identity_blocked", "identity conflict: resolve before cache reuse or paid research"
    elif effective_mode == "cached_only":
        action, reason = "cached_only", "cached-only mode: no new research expenditure"
    elif planned_depth not in _DEPTHS:
        action = "reuse_cached" if achieved_depth else "defer"
        reason = "cached research meets target; no new spend predicted" if achieved_depth else "no research planned"
    elif forced:
        action = "forced_refresh"
        reason = "explicit/full/stale/event refresh bypasses the cached research"
    elif coverage_action == "upgrade" and cache_status == "available_current" and achieved_depth:
        action, reason = "incremental_upgrade", "deeper target over a current cache; incremental reuse only"
    elif coverage_action == "first_analysis" or achieved_depth is None:
        action, reason = "first_analysis", "no achieved baseline to reuse"
    elif needs_refresh:
        action, reason = "forced_refresh", "needs_refresh with planned research bypasses the cached research"
    else:
        action, reason = "full", "planned research without a reusable current-cache increment"
    bucket = {"forced_refresh": "forced_refresh", "incremental_upgrade": "incremental_upgrade", "first_analysis": "first_analysis"}.get(action, "full")
    return {
        "action": action,
        "bucket": bucket,
        "forced_refresh": bool(action == "forced_refresh"),
        "reuse_discount_eligible": bool(action == "incremental_upgrade"),
        "bypass_cache_on_execute": bool(action in {"forced_refresh", "incremental_upgrade", "first_analysis"}),
        "planned_depth": planned_depth,
        "coverage_action": coverage_action,
        "cache_status": cache_status,
        "refresh_selected": bool(refresh_selected),
        "full_refresh": bool(full_refresh),
        "event_gap": bool(event_gap),
        "reason": reason,
    }


def _calibration_bucket(hint) -> str:
    if isinstance(hint, dict):
        action = _text(hint.get("action") or hint.get("bucket"))
        if action in {"forced_refresh", "refresh"}:
            return "forced_refresh"
        if action in {"incremental_upgrade", "upgrade"}:
            return "incremental_upgrade"
        if action == "first_analysis":
            return "first_analysis"
        if hint.get("forced_refresh") is True:
            return "forced_refresh"
        return "full"
    text = _text(hint).casefold()
    if text in {"forced_refresh", "refresh"}:
        return "forced_refresh"
    if text in {"incremental_upgrade", "upgrade"}:
        return "incremental_upgrade"
    if text == "first_analysis":
        return "first_analysis"
    return "full" if text in {"full", ""} else text


def _settled_cost_calibration(
    settled_costs=None,
    resume_state: dict | None = None,
    *,
    model: str | None = None,
    provider: str | None = None,
    reasoning_effort: str | None = None,
    routing_profile: dict | None = None,
    routing_fingerprint: str | None = None,
) -> dict:
    """Median settled EUR cost per ``depth:bucket`` from explicit costs and resume records.

    Only records whose ``cost_basis`` is an actual settled/reported spend count as
    calibration samples (estimated fallbacks never calibrate themselves). Explicit
    ``settled_costs`` may be ``{depth_or_key: eur | {"cost_eur": eur, "samples": n}}``
    or a list of settled records.

    Simple matching: a record that explicitly carries provider/model/reasoning provenance
    (scalar or list form) that is not exactly the plan's resolved profile never calibrates
    it — mixed-provider samples are excluded rather than qualified by partial overlap, so
    settled spend at another provider's prices cannot reprice this plan. Samples carrying a
    routing profile/fingerprint match only the identical current profile; legacy samples
    without a profile may calibrate only when no task routes/global reasoning are configured
    (production path) and their scalar provenance matches the baseline.
    """
    grouped: dict[str, list[float]] = {}
    direct: dict[str, dict] = {}

    _effective_profile = routing_profile or {"provider": provider, "model": model, "reasoning_effort": reasoning_effort, "task_routes": {}}
    _effective_fingerprint = routing_fingerprint or ai_routing_fingerprint(_effective_profile)

    def _matches(record) -> bool:
        if not isinstance(record, dict):
            return True
        sample_profile = record.get("routing_profile") if isinstance(record.get("routing_profile"), dict) else None
        sample_fingerprint = record.get("routing_fingerprint")
        if sample_profile is not None or sample_fingerprint:
            # Profiled samples calibrate only under the exact current routing profile.
            return (str(sample_fingerprint) if sample_fingerprint else ai_routing_fingerprint(sample_profile)) == _effective_fingerprint
        if routing_profile is not None and (routing_profile.get("task_routes") or routing_profile.get("reasoning_effort")):
            # Legacy samples without a profile cannot calibrate a routed/reasoning plan.
            return False
        for field, expected in (("provider", provider), ("model", model), ("reasoning_effort", reasoning_effort)):
            values = record.get(f"{field}s")
            if isinstance(values, (list, tuple, set)) and values:
                # Mixed samples never qualify by partial overlap: only an exact single-value
                # profile matching the plan's resolved values may calibrate it.
                if len(set(values)) != 1:
                    return False
                if expected and next(iter(values)) != expected:
                    return False
                continue
            scalar = record.get(field)
            if scalar and _text(scalar) == "mixed":
                return False
            if expected and scalar and _text(scalar) != expected:
                return False
        return True

    def add(depth, cost, hint, source):
        if depth not in _DEPTHS:
            return
        value = _num(cost)
        if value is None or value < 0:
            return
        bucket = _calibration_bucket(hint)
        grouped.setdefault(f"{depth}:{bucket}", []).append(float(value))
        grouped.setdefault(str(depth), []).append(float(value))
        direct.setdefault(f"{depth}:{bucket}", {"source": source})
        direct.setdefault(str(depth), {"source": source})

    if isinstance(settled_costs, dict):
        for key, value in settled_costs.items():
            if isinstance(value, dict) and not _matches(value):
                continue
            text = _text(key)
            if isinstance(value, dict):
                cost = value.get("cost_eur", value.get("actual_cost_eur", value.get("median_cost_eur")))
                if cost is not None and _num(cost) is not None:
                    direct[text] = {"median_cost_eur": round(float(cost), 6), "samples": int(_num(value.get("samples")) or 1), "source": "provided_settled_costs"}
            elif _num(value) is not None:
                add(text.split(":")[0], value, text.split(":", 1)[1] if ":" in text else "full", "provided_settled_costs")
    elif isinstance(settled_costs, (list, tuple)):
        for record in settled_costs:
            if not isinstance(record, dict) or not _matches(record):
                continue
            depth = _text(record.get("depth") or record.get("planned_depth") or record.get("research_depth"))
            add(depth, record.get("actual_cost_eur", record.get("cost_eur")), record.get("cache_decision") or record.get("coverage_action") or record.get("bucket"), "provided_settled_records")
    for section in (_resume_attempts(resume_state), _resume_completed(resume_state)):
        for record in section.values():
            if not _matches(record):
                continue
            if record.get("cost_basis") not in {"actual_ai_settled", "actual_reported"}:
                continue
            depth = _text(record.get("research_depth") or record.get("planned_depth"))
            # Statements-only acquisitions run no AI research; their zero is not a depth cost.
            if record.get("acquisition_kind") == "statements_only":
                continue
            add(depth, record.get("actual_cost_eur"), record.get("cache_decision") or record.get("coverage_action"), "resume_settled_records")
    result: dict[str, dict] = {}
    for key, values in grouped.items():
        result[key] = {"median_cost_eur": round(float(median(values)), 6), "samples": len(values), "source": (direct.get(key) or {}).get("source", "settled_records")}
    for key, entry in direct.items():
        if "median_cost_eur" in entry:
            result[key] = entry
    return result


def _calibrated_cost(calibration: dict | None, depth: str | None, decision: dict | None) -> tuple[float | None, str | None]:
    """Calibrated predicted cost for ``depth`` under ``decision`` (bucket, action, then depth)."""
    if not calibration or depth not in _DEPTHS:
        return None, None
    keys = []
    if decision:
        keys.append(f"{depth}:{decision.get('bucket')}")
        keys.append(f"{depth}:{decision.get('action')}")
    keys.append(f"{depth}:full")
    keys.append(str(depth))
    for key in dict.fromkeys(keys):
        entry = calibration.get(key)
        if isinstance(entry, dict) and _num(entry.get("median_cost_eur")) is not None:
            return float(entry["median_cost_eur"]), key
        if _num(entry) is not None:
            return float(entry), key
    return None, None


# --------------------------------------------------------------------------------------
# resume state (lightweight, privacy-safe)
# --------------------------------------------------------------------------------------


def _resume_completed(resume_state: dict | None) -> dict[str, dict]:
    if not isinstance(resume_state, dict):
        return {}
    completed = resume_state.get("completed")
    if isinstance(completed, dict):
        return {str(key): dict(value) for key, value in completed.items() if isinstance(value, dict)}
    if isinstance(resume_state.get("completed_issuers"), list):
        return {str(key): {"status": "completed"} for key in resume_state["completed_issuers"]}
    return {}


def _resume_attempts(resume_state: dict | None) -> dict[str, dict]:
    if not isinstance(resume_state, dict):
        return {}
    attempts = resume_state.get("attempts")
    return {str(key): dict(value) for key, value in attempts.items() if isinstance(value, dict)} if isinstance(attempts, dict) else {}


def _resume_queue(resume_state: dict | None) -> dict[str, dict]:
    if not isinstance(resume_state, dict):
        return {}
    queue = resume_state.get("queue")
    return {str(key): dict(value) for key, value in queue.items() if isinstance(value, dict)} if isinstance(queue, dict) else {}


def _resume_state_meta(resume_state: dict | None) -> dict:
    if not isinstance(resume_state, dict):
        return {"queue_sequence": 0, "signal_scan_cursor": 0}
    return {
        "queue_sequence": int(_num(resume_state.get("queue_sequence")) or 0),
        "signal_scan_cursor": int(_num(resume_state.get("signal_scan_cursor")) or 0),
    }


def load_research_state(path: str | Path) -> dict:
    """Load lightweight resume hints and queue metadata; artifacts remain authoritative."""
    empty = {"schema": RESUME_SCHEMA, "completed": {}, "attempts": {}, "queue": {}, "queue_sequence": 0, "signal_scan_cursor": 0}
    try:
        document = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return empty
    if not isinstance(document, dict):
        return empty
    return {
        "schema": RESUME_SCHEMA,
        "completed": _resume_completed(document),
        "attempts": _resume_attempts(document),
        "queue": _resume_queue(document),
        **_resume_state_meta(document),
    }


def save_research_state(state: dict, path: str | Path) -> Path:
    """Persist lightweight research hints/queue (no balances, analyses or secrets)."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema": RESUME_SCHEMA,
        "completed": _resume_completed(state),
        "attempts": _resume_attempts(state),
        "queue": _resume_queue(state),
        **_resume_state_meta(state),
    }
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(target)
    return target


def _attempt_fingerprint(row: dict, as_of_text: str) -> str:
    material = {
        "issuer_id": row.get("issuer_id"),
        "ticker": row.get("ticker"),
        "canonical_ticker": row.get("canonical_ticker"),
        "canonical_cik": row.get("canonical_cik"),
        "identity_status": row.get("identity_status"),
        "planned_depth": row.get("planned_depth"),
        "as_of": as_of_text,
        "analysis_as_of": row.get("analysis_as_of"),
        "cache_status": row.get("cache_status"),
    }
    return hashlib.sha256(json.dumps(material, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:16]


# --------------------------------------------------------------------------------------
# input normalisation: raw positions / resolved issuers / assessments -> unique issuers
# --------------------------------------------------------------------------------------


def _row_is_raw_position(row: dict) -> bool:
    raw_markers = any(field in row for field in ("lot_id", "account_id", "instrument_id", "market_value_local"))
    return bool(raw_markers and "position_count" not in row)


def _issuer_weight_inputs(row: dict) -> tuple[float | None, float | None]:
    """Return (explicit NAV fraction, absolute value) for a row; absolute values stay internal."""
    for field in ("nav_weight", "portfolio_weight", "weight"):
        value = _num(row.get(field))
        if value is not None and 0.0 <= value <= 1.0:
            return value, _num(row.get("nav")) or _num(row.get("market_value_base"))
    return None, _num(row.get("nav")) or _num(row.get("market_value_base"))


def _row_research_eligible(row: dict) -> bool:
    explicit = row.get("research_eligible")
    if explicit is not None:
        # Resolved rows already applied the fund/cash rules to this flag.
        return bool(explicit) and _text(row.get("asset_class")).casefold() not in {"cash", "crypto"}
    asset_class = _text(row.get("asset_class")).casefold() or "equity"
    if asset_class in {"cash", "crypto"}:
        return False
    return not _is_fund_like(row, asset_class)


def _normalise_unique_issuers(source, *, base_total: float | None, as_of_text: str | None) -> tuple[list[dict], dict]:
    """Deduplicate holdings into unique economic issuers (same issuer = one research unit)."""
    rows: list[dict] = []
    if isinstance(source, dict) and isinstance(source.get("positions"), list):
        resolved = resolve_positions(source)
        rows = [row for row in resolved if isinstance(row, dict)]
    elif isinstance(source, dict):
        for key in ("issuers", "resolved_positions", "eligible"):
            if isinstance(source.get(key), list):
                rows = [row for row in source[key] if isinstance(row, dict)]
                break
        if not rows and isinstance(source.get("per_issuer"), dict):
            rows = [dict(value) for value in source["per_issuer"].values() if isinstance(value, dict)]
    elif isinstance(source, (list, tuple)):
        raw_rows = [row for row in source if isinstance(row, dict)]
        if raw_rows and all(_row_is_raw_position(row) for row in raw_rows):
            portfolio = {"positions": raw_rows, "as_of": as_of_text}
            rows = [row for row in resolve_positions(portfolio) if isinstance(row, dict)]
        else:
            rows = raw_rows
    if isinstance(source, dict) and source.get("normalized") is True:
        normalized_rows = [dict(row) for row in source.get("issuers", []) if isinstance(row, dict)]
        return normalized_rows, {
            "input_rows": len(normalized_rows),
            "unique_issuers": len(normalized_rows),
            "total_absolute_internal": sum(float(row.get("_absolute_internal") or 0.0) for row in normalized_rows),
        }
    if not rows:
        return [], {"input_rows": 0}

    groups: list[list[dict]] = []
    alias_sets: list[set[str]] = []
    for index, row in enumerate(rows):
        eligible = _row_research_eligible(row)
        asset_class = _text(row.get("asset_class")).casefold() or ("equity" if eligible else "other")
        alias_sets.append(_position_aliases(row, eligible, asset_class, index))
    for members in _union_groups(alias_sets):
        groups.append([rows[index] for index in members])

    issuers: list[dict] = []
    total_absolute = 0.0
    for group in groups:
        _, absolute_sum = (None, sum((_issuer_weight_inputs(row)[1] or 0.0) for row in group))
        total_absolute += absolute_sum
    for ordinal, group in enumerate(groups, start=1):
        ticker = min((_text(row.get("ticker") or row.get("symbol")) for row in group if _text(row.get("ticker") or row.get("symbol"))), key=_symbol_quality, default="")
        names = [_text(row.get("name") or row.get("issuer_name")) for row in group if _text(row.get("name") or row.get("issuer_name"))]
        issuer_ids = [_text(row.get("issuer_id")) for row in group if _text(row.get("issuer_id"))]
        isin = next((_text(row.get("isin")).upper() for row in group if _text(row.get("isin"))), None)
        cik = next((_text(row.get("cik")) for row in group if _text(row.get("cik"))), None)
        company_id = next((_text(row.get("company_id")) for row in group if _text(row.get("company_id"))), None)
        fractions = [_issuer_weight_inputs(row)[0] for row in group]
        absolute_values = [_issuer_weight_inputs(row)[1] for row in group]
        absolute = sum((value or 0.0) for value in absolute_values)
        weight_available = any(value is not None for value in fractions) or any(value is not None for value in absolute_values)
        if any(value is not None for value in fractions):
            weight = sum(value or 0.0 for value in fractions)
        elif base_total:
            weight = absolute / base_total
        elif total_absolute:
            weight = absolute / total_absolute
        else:
            weight = 0.0
        name = max(names, key=len) if names else (ticker or (issuer_ids[0] if issuer_ids else f"unidentified-{ordinal}"))
        resolved_records = [row.get("resolved_identity") for row in group if isinstance(row.get("resolved_identity"), dict)]
        canonical_ticker = next((_text(record.get("canonical_ticker")) for record in resolved_records if _text(record.get("canonical_ticker"))), None)
        canonical_cik = next((_text(record.get("canonical_cik")) for record in resolved_records if _text(record.get("canonical_cik"))), None)
        canonical_name = next((_text(record.get("canonical_name")) for record in resolved_records if _text(record.get("canonical_name"))), None)
        issuer_aliases = sorted({alias for row in group for alias in (row.get("issuer_aliases") or []) if _text(alias)})
        merged_resolved = resolved_records[0] if resolved_records else None
        non_company = any(isinstance(record, dict) and record.get("non_company_kind") for record in resolved_records)
        eligible = (_row_research_eligible(group[0]) and not any(row.get("research_eligible") is False for row in group)) and not non_company
        issuers.append(
            {
                "issuer_id": issuer_ids[0] if issuer_ids else (ticker or name),
                "ticker": ticker or (issuer_ids[0] if issuer_ids else name),
                "symbol": ticker or (issuer_ids[0] if issuer_ids else name),
                "name": name,
                "issuer_name": max((_text(row.get("issuer_name")) for row in group if _text(row.get("issuer_name"))), key=len, default=name),
                "isin": isin,
                "cik": cik or canonical_cik,
                "company_id": company_id,
                "canonical_ticker": canonical_ticker,
                "canonical_cik": canonical_cik,
                "canonical_name": canonical_name,
                "issuer_aliases": issuer_aliases,
                "resolved_identity": merged_resolved,
                "resolved_identities": resolved_records,
                "identity_conflict": next((row.get("identity_conflict") for row in group if isinstance(row.get("identity_conflict"), dict)), None),
                "identity_status": next((row.get("identity_status") for row in group if row.get("identity_status") in {"conflict", "verified"}), None) or "unverified",
                "identity_quarantined": any(row.get("identity_quarantined") is True for row in group),
                "identity_verified": bool(resolved_records and all(record.get("evidence_validated") is True for record in resolved_records)),
                "listings": [listing for row in group for listing in (row.get("listings") or []) if isinstance(listing, dict)],
                "exchanges": sorted({_text(listing.get("exchange")) for row in group for listing in (row.get("listings") or []) if isinstance(listing, dict) and _text(listing.get("exchange"))}),
                "broker_tickers": sorted({_text(listing.get("symbol")) for row in group for listing in (row.get("listings") or []) if isinstance(listing, dict) and _text(listing.get("symbol"))}),
                "issuer_identifiers": next((row.get("issuer_identifiers") for row in group if isinstance(row.get("issuer_identifiers"), dict)), None),
                "asset_class": _text(group[0].get("asset_class")) or ("equity" if eligible else "other"),
                "research_eligible": eligible,
                "fund_like": bool(group[0].get("fund_like")) or non_company,
                "non_research_reason": next((row.get("non_research_reason") for row in group if row.get("non_research_reason")), None),
                "nav_weight": round(float(weight or 0.0), 6),
                "weight_available": bool(weight_available),
                "_absolute_internal": absolute,
                "position_count": sum(int(row.get("position_count") or 1) for row in group),
                "raw_rows": group,
            }
        )
    return issuers, {"input_rows": len(rows), "unique_issuers": len(issuers), "total_absolute_internal": total_absolute}


def _context_by_issuer(assessments, redflags, priority_context: dict) -> dict[str, dict]:
    """Merge assessment/red-flag/context signals keyed by issuer_id and ticker."""
    merged: dict[str, dict] = {}

    def add(key_values, payload: dict) -> None:
        for key in key_values:
            text = _text(key)
            if text:
                merged.setdefault(text.casefold(), {}).update(payload)
                merged.setdefault(text.upper(), {}).update(payload)

    def severity_of(payload: dict) -> str | None:
        for candidate in (
            payload.get("highest_severity"),
            (payload.get("summary") or {}).get("highest_severity") if isinstance(payload.get("summary"), dict) else None,
            (payload.get("assessment") or {}).get("highest_severity") if isinstance(payload.get("assessment"), dict) else None,
            ((payload.get("components") or {}).get("red_flags") or {}).get("highest_severity") if isinstance(payload.get("components"), dict) else None,
        ):
            if candidate:
                return _text(candidate).casefold()
        return None

    def absorb(payload: dict) -> None:
        if not isinstance(payload, dict):
            return
        keys = (payload.get("issuer_id"), payload.get("analysis_ticker"), payload.get("ticker"), payload.get("symbol"))
        signals: dict = {}
        severity = severity_of(payload)
        if severity:
            signals["highest_severity"] = severity
        missing = payload.get("missing_components") or payload.get("missing_information") or []
        if isinstance(missing, list) and missing:
            signals["missing_information"] = list(missing)
        components = payload.get("components") or {}
        if isinstance(components, dict):
            signals["missing_components"] = [name for name, comp in components.items() if isinstance(comp, dict) and comp.get("state") == "unavailable"]
        blockers = payload.get("blocked_decisions") or []
        if blockers:
            signals["decision_impact"] = max(float(_num(signals.get("decision_impact")) or 0.0), 0.7)
        expected = payload.get("expected_return_bounded") or {}
        if isinstance(expected, dict) and expected and not expected.get("available"):
            signals["decision_impact"] = max(float(_num(signals.get("decision_impact")) or 0.0), 0.5)
        if payload.get("recent_material_event") or payload.get("material_event"):
            signals["recent_material_event"] = True
        if signals:
            add(keys, signals)

    if isinstance(assessments, list):
        for row in assessments:
            absorb(row)
    elif isinstance(assessments, dict):
        source_rows = assessments.get("per_issuer") or assessments.get("assessments") or assessments
        if isinstance(source_rows, dict):
            for key, row in source_rows.items():
                if isinstance(row, dict):
                    absorb({**row, "issuer_id": row.get("issuer_id") or key})
        elif isinstance(source_rows, list):
            for row in source_rows:
                absorb(row)
    if isinstance(redflags, dict):
        absorb(redflags)
        per_issuer = redflags.get("per_issuer")
        if isinstance(per_issuer, dict):
            for key, row in per_issuer.items():
                if isinstance(row, dict):
                    absorb({**row, "issuer_id": row.get("issuer_id") or key})
        for key in ("issuers", "assessments"):
            if isinstance(redflags.get(key), list):
                for row in redflags[key]:
                    absorb(row)

    ctx = priority_context or {}
    risk_map = ctx.get("risk_contributions") or ctx.get("risk_by_issuer") or ctx.get("risk_contribution_by_issuer") or {}
    if isinstance(risk_map, dict):
        for key, value in risk_map.items():
            number = _num(value)
            if number is not None:
                add((key,), {"risk_contribution": abs(number)})
    severity_map = ctx.get("severity_by_issuer") or ctx.get("redflag_severity_by_issuer") or {}
    if isinstance(severity_map, dict):
        for key, value in severity_map.items():
            if _text(value):
                add((key,), {"highest_severity": _text(value).casefold()})
    for list_key in ("recent_material_events", "recent_events", "material_events"):
        events = ctx.get(list_key) or []
        if isinstance(events, list):
            for event in events:
                if isinstance(event, dict):
                    add((event.get("issuer_id"), event.get("ticker")), {"recent_material_event": True})
                elif _text(event):
                    add((_text(event),), {"recent_material_event": True})
        elif isinstance(events, dict):
            for key, value in events.items():
                if value:
                    add((key,), {"recent_material_event": True})
    impact_map = ctx.get("decision_impact_by_issuer") or {}
    if isinstance(impact_map, dict):
        for key, value in impact_map.items():
            number = _num(value)
            if number is not None:
                add((key,), {"decision_impact": max(0.0, min(1.0, number))})
            elif value:
                add((key,), {"decision_impact": 1.0})
    missing_map = ctx.get("missing_information_by_issuer") or ctx.get("missing_by_issuer") or {}
    if isinstance(missing_map, dict):
        for key, value in missing_map.items():
            if isinstance(value, list):
                add((key,), {"missing_information": list(value)})
    reuse_map = ctx.get("cross_company_reuse") or ctx.get("shared_factor_counts") or ctx.get("reusability_by_issuer") or {}
    if isinstance(reuse_map, dict):
        for key, value in reuse_map.items():
            number = _num(value)
            if number is not None:
                reuse = max(0.0, min(1.0, number)) if number <= 1.0 else max(0.0, min(1.0, number / 3.0))
            elif isinstance(value, list):
                reuse = max(0.0, min(1.0, len(value) / 3.0))
            elif value:
                reuse = 1.0
            else:
                continue
            add((key,), {"cross_company_reusability": reuse})
    concentration_map = ctx.get("concentration_by_issuer") or {}
    if isinstance(concentration_map, dict):
        for key, value in concentration_map.items():
            number = _num(value)
            if number is not None:
                add((key,), {"concentration": max(0.0, min(1.0, number))})
    news_map = ctx.get("news_by_issuer") or ctx.get("news_signals_by_issuer") or {}
    if isinstance(news_map, dict):
        for key, value in news_map.items():
            if isinstance(value, dict):
                signals = {"news": dict(value)}
                if value.get("recent_material_event"):
                    signals["recent_material_event"] = True
                add((key,), signals)
    volume_map = ctx.get("volume_by_issuer") or ctx.get("volume_signals_by_issuer") or {}
    if isinstance(volume_map, dict):
        for key, value in volume_map.items():
            if isinstance(value, dict):
                add((key,), {"volume": dict(value)})
    return merged


def _context_for(context: dict[str, dict], issuer: dict) -> dict:
    for key in (issuer.get("issuer_id"), issuer.get("ticker"), issuer.get("symbol"), issuer.get("name")):
        text = _text(key)
        if text and (context.get(text.casefold()) or context.get(text.upper())):
            return context.get(text.casefold()) or context.get(text.upper())
    return {}


def _base_total_and_currency(base, base_currency: str | None) -> tuple[float | None, str | None]:
    currency = _text(base_currency) or None
    total: float | None = None
    if isinstance(base, str):
        currency = currency or base
    elif isinstance(base, dict):
        currency = currency or _text(base.get("base_currency") or base.get("currency")) or None
        for field in ("total_nav", "nav", "total_net_assets", "investable_nav", "authoritative_nav"):
            value = _num(base.get(field))
            if value:
                total = value
                break
        totals = base.get("totals") if isinstance(base.get("totals"), dict) else {}
        if total is None:
            value = _num(totals.get("total_net_assets")) or _num(totals.get("total_nav"))
            total = value or None
    return total, currency


def _refresh_selected(refresh_tickers, issuer: dict) -> bool:
    if refresh_tickers is None:
        return False
    if isinstance(refresh_tickers, str):
        if refresh_tickers.casefold() in {"all", "*", "full"}:
            return True
        wanted = {refresh_tickers.casefold()}
    elif isinstance(refresh_tickers, (list, tuple, set)):
        wanted = {_text(value).casefold() for value in refresh_tickers if _text(value)}
        if wanted & {"all", "*", "full"}:
            return True
    else:
        return False
    keys = {_text(issuer.get(field)).casefold() for field in ("issuer_id", "ticker", "symbol", "name", "issuer_name", "isin", "cik", "company_id") if _text(issuer.get(field))}
    keys |= {_normalise_name(issuer.get("name")), _normalise_symbol(issuer.get("ticker") or issuer.get("symbol"))}
    return bool(keys & wanted)


# --------------------------------------------------------------------------------------
# WP4 plan building
# --------------------------------------------------------------------------------------


def build_research_plan(
    issuers_or_resolved_positions=None,
    *,
    base=None,
    assessments=None,
    redflags=None,
    cache_root=None,
    analyses_dir=None,
    as_of: str | None = None,
    mode: str = "auto",
    depth: str | None = None,
    budget_eur: float = 0.0,
    refresh_tickers=None,
    priority_context: dict | None = None,
    stale_after_days: int = DEFAULT_STALE_AFTER_DAYS,
    model: str | None = None,
    base_currency: str | None = None,
    full_refresh: bool = False,
    refresh_missing: bool = False,
    settled_costs=None,
    cost_calibration=None,
    resume_state: dict | None = None,
    state_path: str | Path | None = None,
    preview: bool = False,
    analysis_library: _AnalysisLibrary | None = None,
    **kwargs,
) -> dict:
    """Build a deterministic, estimate-only portfolio research plan (WP4).

    ``issuers_or_resolved_positions`` may be a computed portfolio dict, raw position
    rows, resolved-position rows (see ``resolve_positions``), or assessment-style rows;
    identical economic issuers are deduplicated to one research unit. ``base`` may be a
    base-currency string or an investable-base/computed dict used only to derive NAV
    fractions (absolute amounts are never stored in the output). ``mode``/``depth``
    accept ``cached-only``, ``quick``, ``standard``, ``deep`` and ``auto``/``adaptive``.
    Explicit tiers override policy targets, while cached-only performs no new work. Automatic
    targets use the versioned importance policy from exposure, risk, severity, decision impact,
    structured news evidence and volume signals; target selection precedes cache lookup. Achieved
    depth and coverage status are validated against artifact stages, and auto repairs missing
    quick baselines and upgrades below-target work. Planning reserves quick baselines before
    upgrades, exposes next actions/costs and persists queue fairness metadata; preview mode never
    writes state. Completed state entries are lookup hints only, never proof of completion.

    Prioritization combines NAV weight, risk contribution, concentration, staleness,
    missing information, recent material events, red-flag severity, decision impact,
    cross-company reusability and information gain per euro (see module docstring of
    ``_priority_score`` factors on each row). The returned plan is JSON-serializable.
    """
    # Provider-aware default estimate: explicit model > INVEST_AI_MODEL > selected provider default.
    _ai_config = resolve_ai_config(model=model)
    model = _ai_config.model
    _resolved_provider = _ai_config.provider
    depth = depth or kwargs.get("research_depth") or kwargs.get("planned_depth")
    stale_after_days = int(kwargs.get("stale_after_days") or stale_after_days or DEFAULT_STALE_AFTER_DAYS)
    if isinstance(issuers_or_resolved_positions, dict) and as_of is None:
        as_of = issuers_or_resolved_positions.get("as_of")
    as_of_text = _date_text(as_of) or datetime.now(UTC).date().isoformat()
    as_of_dt = _as_datetime(as_of_text)
    base_total, currency = _base_total_and_currency(base, base_currency or kwargs.get("base_currency"))
    if currency is None and isinstance(issuers_or_resolved_positions, dict):
        currency = _text(issuers_or_resolved_positions.get("base_currency")) or "EUR"
    context = _context_by_issuer(assessments, redflags, priority_context or {})
    unique, input_stats = _normalise_unique_issuers(issuers_or_resolved_positions, base_total=base_total, as_of_text=as_of_text)
    eligible = [row for row in unique if row["research_eligible"]]
    non_eligible = [row for row in unique if not row["research_eligible"]]
    eligible_total = sum(float(row.get("nav_weight") or 0.0) for row in eligible)

    library = analysis_library if analysis_library is not None else _AnalysisLibrary(Path(analyses_dir) if analyses_dir else DEFAULT_ANALYSES_DIR, cache_root=Path(cache_root) if cache_root else DEFAULT_CACHE_DIR)
    effective_mode = _normalise_mode(mode, depth)
    queue_state = _resume_queue(resume_state)
    queue_meta = _resume_state_meta(resume_state)
    _routing_profile = ai_routing_profile(
        baseline_provider=_resolved_provider,
        baseline_model=model,
        baseline_reasoning_effort=global_ai_reasoning_effort(),
    )
    calibration = _settled_cost_calibration(
        settled_costs if settled_costs is not None else cost_calibration,
        resume_state,
        model=model,
        provider=_resolved_provider,
        reasoning_effort=global_ai_reasoning_effort(),
        routing_profile=_routing_profile,
        routing_fingerprint=ai_routing_fingerprint(_routing_profile),
    )
    queue_sequence_input = queue_meta["queue_sequence"]
    queue_sequence = queue_sequence_input
    max_risk = max((float(_context_for(context, row).get("risk_contribution") or 0.0) for row in eligible), default=0.0)
    max_weight = max((float(row.get("nav_weight") or 0.0) for row in eligible), default=0.0)

    rows: list[dict] = []
    for issuer in eligible:
        signals = _context_for(context, issuer)
        lookup = library.lookup(issuer, as_of_dt=as_of_dt)
        analysis = lookup.get("analysis")
        present_stages, missing_stages = _stage_presence(analysis if isinstance(analysis, dict) else None)
        context_missing = [str(value) for value in (signals.get("missing_information") or [])] + [str(value) for value in (signals.get("missing_components") or [])]
        analysis_as_of_dt = _analysis_as_of_dt(analysis) if isinstance(analysis, dict) else None
        age_days = None
        if analysis_as_of_dt is not None and as_of_dt is not None:
            age_days = max(0, (as_of_dt.date() - analysis_as_of_dt.date()).days)
        reason_code = lookup.get("reason_code")
        identity_status = issuer.get("identity_status") or ("conflict" if isinstance(issuer.get("identity_conflict"), dict) else "unverified")
        # WP0/WP5 shared structured quarantine flag (generic; no issuer-specific rules):
        # an explicit identity_quarantined=True blocks cache reuse and paid research
        # exactly like a conflict, whatever venue/symbol produced it.
        identity_quarantined = issuer.get("identity_quarantined") is True
        if identity_quarantined:
            identity_status = "conflict"
        # Listing-identity safety (WP0/WP5): a library identity_conflict verdict
        # (e.g. ticker-only cross-venue/trading-currency mismatch with no
        # corroborating identifier) quarantines the holding for planning too,
        # so it is never planned or budgeted as paid research.
        if reason_code == "identity_conflict":
            identity_status = "conflict"
            identity_quarantined = True
        if analysis is not None:
            cache_status = "available_stale" if age_days is not None and age_days > stale_after_days else "available_current"
        elif reason_code == "identity_conflict" or identity_status == "conflict":
            cache_status = "identity_conflict"
        elif reason_code == "point_in_time_refused":
            cache_status = "point_in_time_refused"
        elif reason_code in {"legacy_schema", "incompatible_schema", "superseded", "ambiguous_name"}:
            cache_status = reason_code
        elif reason_code == "fund_like_no_company_research":
            cache_status = "incompatible_schema"
        else:
            cache_status = "missing"
        outcome_info = derive_outcome(analysis, identity_status=identity_status, limitation=lookup.get("reason"))
        identity_quarantined = identity_quarantined or outcome_info.get("identity_quarantined") is True
        if identity_quarantined:
            identity_status = "conflict"
        refresh_selected = bool(full_refresh) or _refresh_selected(refresh_tickers, issuer)
        relative_weight = (float(issuer.get("nav_weight") or 0.0) / eligible_total) if eligible_total > 0 else float(issuer.get("nav_weight") or 0.0)
        weight_available = issuer.get("weight_available", issuer.get("nav_weight") is not None) is not False
        risk = float(_num(signals.get("risk_contribution")) or 0.0)
        risk_scaled = (risk / max_risk) if max_risk > 0 else 0.0
        severity = _text(signals.get("highest_severity")).casefold() or None
        recent = bool(signals.get("recent_material_event"))
        decision_impact = max(0.0, min(1.0, float(_num(signals.get("decision_impact")) or 0.0)))
        missing_critical = any(stage in missing_stages for stage in ("valuation", "red_flags", "financial_statements"))
        news_signal = signals.get("news") if isinstance(signals.get("news"), dict) else None
        if news_signal is None and isinstance(analysis, dict) and isinstance(analysis.get("news_evidence_assessment"), dict):
            news_signal = news_signal_from_assessment(analysis.get("news_evidence_assessment"), as_of=as_of_text)
        news_signal = news_signal if isinstance(news_signal, dict) else {}
        volume_signal = signals.get("volume") if isinstance(signals.get("volume"), dict) else {}
        policy = select_target_depth(
            nav_weight=relative_weight if weight_available else None,
            risk_scaled=risk_scaled,
            highest_severity=severity,
            decision_impact=decision_impact,
            missing_critical=missing_critical,
            news=news_signal,
            volume=volume_signal,
        )
        if effective_mode in _DEPTHS:
            target_depth = effective_mode
            target_selection = "explicit"
        elif effective_mode == "cached_only":
            target_depth = None
            target_selection = "cached_only"
        else:
            target_depth = policy["target_depth"]
            target_selection = "importance_policy"

        depth_reasons: list[str] = []
        existing_depth_raw = _text(analysis.get("research_depth")).casefold() if isinstance(analysis, dict) else ""
        contract = coverage_contract(
            analysis,
            target_depth=target_depth,
            identity_status=identity_status,
            outcome_info=outcome_info,
        )
        achieved_depth = contract["achieved_depth"]
        target_rank = depth_rank(target_depth)
        achieved_rank = depth_rank(achieved_depth)
        target_unmet = bool(target_depth and achieved_rank < target_rank)
        # §4.1: only newer or unaddressed material evidence can reopen a current cache.
        event_gap = False
        unaddressed_events: list[dict] = []
        if news_signal.get("material_events") and isinstance(analysis, dict):
            cached_news = news_signal_from_assessment(analysis.get("news_evidence_assessment"), as_of=as_of_text)
            cached_keys = {
                row.get("event_key") or row.get("shared_event_key")
                for row in cached_news.get("material_events") or []
                if isinstance(row, dict)
            }
            for event in news_signal.get("material_events") or []:
                if not isinstance(event, dict):
                    continue
                event_key = event.get("event_key") or event.get("shared_event_key")
                event_date = _date_text(event.get("when"))
                if event_key in cached_keys:
                    continue
                unaddressed_events.append(event)
            event_gap = bool(unaddressed_events)
        triage_blocked = outcome_info["outcome"] in {"refused", "diagnostic"} and not event_gap and not refresh_selected
        needs_refresh = bool(
            identity_status != "conflict"
            and (
                refresh_selected
                or cache_status in {"available_stale", "missing", "incompatible_schema", "legacy_schema", "superseded", "point_in_time_refused"}
                or (target_unmet and not triage_blocked)
                or event_gap
            )
        )
        if identity_status == "conflict":
            planned_depth = "cached"
            needs_refresh = False
            coverage_action = "resolve_blocker"
            depth_reasons.append("identity conflict: resolve the issuer before cache reuse or paid research")
        elif effective_mode == "cached_only":
            planned_depth = "cached_only"
            needs_refresh = False
            coverage_action = "resolve_blocker" if identity_status == "conflict" else ("reuse" if achieved_depth else "defer")
            depth_reasons.append("cached-only mode: no new research expenditure")
        elif needs_refresh and target_depth in _DEPTHS:
            planned_depth = target_depth
            if refresh_selected:
                coverage_action = "refresh"
                depth_reasons.append("selected/full refresh overrides cached research")
            elif cache_status == "available_stale":
                coverage_action = "refresh"
                depth_reasons.append(f"cached research is stale ({age_days} days > {stale_after_days} days)")
            elif event_gap:
                coverage_action = "refresh"
                depth_reasons.append(f"{len(unaddressed_events)} recent verified/unresolved material event(s) are not addressed by the cached research")
            elif achieved_depth is None:
                coverage_action = "first_analysis"
                depth_reasons.append("no achieved quick baseline; target selected before consulting cache")
                if contract.get("missing_requirements"):
                    depth_reasons.append("missing baseline: " + ", ".join(contract["missing_requirements"]))
            else:
                coverage_action = "upgrade"
                depth_reasons.append(f"cached {achieved_depth} work is below target {target_depth}; incremental upgrade planned")
            depth_reasons.extend(policy["adjustments"])
        else:
            planned_depth = "cached"
            coverage_action = "resolve_blocker" if triage_blocked else ("reuse" if not target_unmet else "resolve_blocker")
            if triage_blocked:
                depth_reasons.append(f"cached {outcome_info['outcome']} evidence requires named-blocker remediation; no blind paid rerun")
            elif not target_unmet:
                depth_reasons.append(f"achieved {achieved_depth or 'none'} meets target {target_depth or 'cached-only'} with no unaddressed material event")
            else:
                depth_reasons.append("cached research retained pending a new input or explicit refresh")
        if refresh_selected and effective_mode != "cached_only" and planned_depth == "cached" and identity_status != "conflict":
            planned_depth = target_depth or "standard"
            needs_refresh = True
            coverage_action = "refresh"
            depth_reasons.append("selected refresh requested")

        existing_depth = existing_depth_raw if existing_depth_raw in _DEPTHS else (existing_depth_raw or None)
        # WP5: one shared cache/refresh decision drives the estimate here and the
        # bypass/discount behaviour at execution. Forced refreshes (selected/full,
        # stale, event-gap, refresh action) are never discount-eligible.
        cache_decision = _shared_cache_decision(
            cache_status=cache_status,
            planned_depth=planned_depth if planned_depth in _DEPTHS else None,
            coverage_action=coverage_action,
            refresh_selected=refresh_selected,
            full_refresh=bool(full_refresh),
            event_gap=event_gap,
            needs_refresh=needs_refresh,
            identity_status=identity_status,
            achieved_depth=achieved_depth,
            effective_mode=effective_mode,
        )
        calibrated_cost, calibration_key = _calibrated_cost(calibration, planned_depth if planned_depth in _DEPTHS else None, cache_decision)
        estimate = _estimate(
            planned_depth if planned_depth in _DEPTHS else None,
            model=model,
            reuse_discount=cache_decision["reuse_discount_eligible"],
            calibrated_cost_eur=calibrated_cost,
            calibration_key=calibration_key,
        )
        quick_estimate = estimate
        if planned_depth in _DEPTHS and planned_depth != "quick":
            quick_cal_cost, quick_cal_key = _calibrated_cost(calibration, "quick", cache_decision)
            quick_estimate = _estimate(
                "quick",
                model=model,
                reuse_discount=cache_decision["reuse_discount_eligible"],
                calibrated_cost_eur=quick_cal_cost,
                calibration_key=quick_cal_key,
            )
        is_resume_hint = _text(issuer.get("issuer_id")) in _resume_completed(resume_state)
        queue_entry = queue_state.get(_text(issuer.get("issuer_id"))) or {}
        existing_queue_seq = int(_num(queue_entry.get("first_deferred_seq")) or 0)
        queue_bonus = 0.0
        if existing_queue_seq:
            queue_bonus = min(1.5, 0.25 * max(0, queue_sequence_input - existing_queue_seq) + 0.15 * int(_num(queue_entry.get("deferral_count")) or 1))

        # --- priority score (documented, deterministic) ---
        weight_scaled = (float(issuer.get("nav_weight") or 0.0) / max_weight) if max_weight > 0 else 0.0
        concentration = float(_num(signals.get("concentration")) or 0.0)
        if not concentration:
            concentration = min(relative_weight * 10.0, 1.0)
        if cache_status == "missing" or analysis is None:
            staleness_score = 1.0
        elif age_days is None:
            staleness_score = 0.5
        elif age_days > stale_after_days:
            staleness_score = min(age_days / stale_after_days, 2.0) / 2.0 * 1.5
        else:
            staleness_score = min(age_days / stale_after_days, 1.0) * 0.5
        missing_fraction = len(missing_stages) / len(_STAGE_NAMES) if _STAGE_NAMES else 0.0
        if context_missing:
            missing_fraction = max(missing_fraction, min(len(set(context_missing)) / 5.0, 1.0))
        severity_norm = SEVERITY_VALUES.get(severity or "none", 0.0)
        cross_reuse = max(0.0, min(1.0, float(_num(signals.get("cross_company_reusability")) or 0.0)))
        score_raw = (
            2.0 * weight_scaled
            + 2.0 * risk_scaled
            + 1.0 * concentration
            + 1.5 * min(staleness_score, 1.5)
            + 1.5 * missing_fraction
            + 1.5 * severity_norm
            + (1.0 if recent else 0.0)
            + 1.5 * decision_impact
            + 0.75 * cross_reuse
            + float(policy.get("rank_bonus") or 0.0)
            + queue_bonus
        )
        cost_eur = float(estimate["cost_eur"] or 0.0)
        priority_score = round(score_raw / (1.0 + cost_eur), 6)
        info_gain_per_euro = round(score_raw / (cost_eur + 0.01), 4) if planned_depth in _DEPTHS else None
        reasons: list[str] = []
        if relative_weight >= 0.05:
            reasons.append(f"material NAV weight ({relative_weight:.1%} of research-eligible weight)")
        if risk_scaled >= 0.5:
            reasons.append("high portfolio risk contribution")
        if concentration >= 0.5:
            reasons.append("concentrated exposure")
        if cache_status == "available_stale":
            reasons.append(f"stale research ({age_days} days old)")
        elif cache_status == "missing":
            reasons.append("no compatible cached research")
        elif cache_status != "available_current":
            reasons.append(f"cached research unusable: {cache_status}")
        if missing_stages and analysis is None:
            reasons.append("missing research stages: " + ", ".join(missing_stages[:4]))
        elif missing_critical:
            reasons.append("missing decision-critical stages: " + ", ".join(stage for stage in missing_stages if stage in {"valuation", "red_flags", "financial_statements"}))
        if severity in {"critical", "high"}:
            reasons.append(f"{severity} red-flag severity")
        if recent:
            reasons.append("recent material event")
        if decision_impact >= 0.5:
            reasons.append("evidence could change an eligible portfolio decision")
        if cross_reuse >= 0.5:
            reasons.append("evidence reusable across related issuers/factors")
        if refresh_selected:
            reasons.append("refresh explicitly requested")
        if news_signal.get("verified_material"):
            reasons.append("verified material news within 30 days")
        elif news_signal.get("unresolved_material"):
            reasons.append("credible unresolved material reporting within 30 days")
        if volume_signal.get("volume_spike"):
            reasons.append(f"relative volume {volume_signal.get('relative_volume')} exceeds screening threshold on one listing")
        if policy.get("adjustments"):
            reasons.extend(policy["adjustments"])
        if queue_bonus:
            reasons.append(f"waiting item received fairness priority {queue_bonus:.2f}")
        if is_resume_hint:
            reasons.append("prior completion marker treated as a lookup hint only; validated against the cache artifact")

        rows.append(
            {
                "issuer_id": issuer.get("issuer_id"),
                "ticker": issuer.get("ticker"),
                "symbol": issuer.get("symbol"),
                "name": issuer.get("name"),
                "isin": issuer.get("isin"),
                "cik": issuer.get("cik"),
                "company_id": issuer.get("company_id"),
                "canonical_ticker": issuer.get("canonical_ticker"),
                "canonical_cik": issuer.get("canonical_cik"),
                "canonical_name": issuer.get("canonical_name"),
                "identity_status": identity_status,
                "identity_quarantined": bool(identity_quarantined),
                "identity_verified": issuer.get("identity_verified") is True,
                "identity_conflict": issuer.get("identity_conflict")
                or (
                    {"code": "identity_conflict", "detail": lookup.get("reason")}
                    if lookup.get("reason_code") == "identity_conflict"
                    else None
                ),
                "exchange": (issuer.get("listings") or [{}])[0].get("exchange") if isinstance((issuer.get("listings") or [{}])[0], dict) else issuer.get("exchange"),
                "listings": issuer.get("listings") or [],
                "broker_tickers": issuer.get("broker_tickers") or [],
                "resolved_identity": issuer.get("resolved_identity"),
                "issuer_identifiers": issuer.get("issuer_identifiers"),
                "nav_weight": round(float(issuer.get("nav_weight") or 0.0), 6),
                "weight_available": bool(weight_available),
                "research_eligible_weight": round(relative_weight, 6),
                "position_count": int(issuer.get("position_count") or 1),
                "cache_status": cache_status,
                "schema_status": lookup.get("schema_status") or ("compatible" if analysis is not None else None),
                "cache_match_basis": lookup.get("cache_match_basis"),
                "cache_rejection_reason": reason_code if analysis is None else None,
                "cache_source_label": _source_label(lookup.get("source")),
                "source_kind": lookup.get("source_kind"),
                "analysis_as_of": lookup.get("analysis_as_of"),
                "analysis_age_days": age_days,
                "existing_research_depth": existing_depth,
                **outcome_fields(outcome_info),
                "target_depth": target_depth,
                "achieved_depth": achieved_depth,
                "target_selection": target_selection,
                "policy_version": POLICY_VERSION,
                "policy": policy,
                "coverage_contract_version": contract["coverage_contract_version"],
                "coverage_status": contract["coverage_status"],
                "coverage_missing_requirements": contract.get("missing_requirements") or [],
                "coverage_action": coverage_action,
                "event_gap": event_gap,
                "unaddressed_material_events": unaddressed_events,
                "news_signal": news_signal,
                "volume_signal": volume_signal,
                "paid_research_useful": outcome_info["paid_research_useful"],
                "missing_information": sorted(set(context_missing)),
                "needs_refresh": needs_refresh,
                "refresh_selected": refresh_selected,
                "resume_completed_hint": is_resume_hint,
                "planned_depth": planned_depth,
                "quick_estimated": quick_estimate,
                "depth_reasons": depth_reasons,
                "priority_score": priority_score,
                "priority_reasons": reasons or ["no elevated research priority"],
                "priority_factors": {
                    "nav_weight_scaled": round(weight_scaled, 6),
                    "risk_contribution": round(risk, 6),
                    "risk_scaled": round(risk_scaled, 6),
                    "concentration": round(concentration, 6),
                    "staleness_score": round(min(staleness_score, 1.5), 6),
                    "missing_fraction": round(missing_fraction, 6),
                    "highest_severity": severity,
                    "recent_material_event": recent,
                    "decision_impact": round(decision_impact, 6),
                    "cross_company_reusability": round(cross_reuse, 6),
                    "information_gain_per_euro": info_gain_per_euro,
                    "policy_version": POLICY_VERSION,
                    "policy_target_depth": policy["target_depth"],
                    "importance_score": policy["importance_score"],
                    "news_rank_bonus": policy["rank_bonus"],
                    "queue_bonus": queue_bonus,
                },
                "estimated": estimate,
                "cache_decision": cache_decision,
                "forced_refresh": bool(cache_decision["forced_refresh"]),
                "predicted_cost_eur": float(estimate.get("cost_eur") or 0.0),
                "spend_type": "predicted",
            }
        )

    rows.sort(key=lambda row: (-float(row.get("priority_score") or 0.0), int(_num((_resume_queue(resume_state).get(_text(row.get("issuer_id"))) or {}).get("first_deferred_seq")) or 999999), str(row.get("issuer_id"))))
    budget = float(budget_eur or 0.0)
    remaining_budget = budget
    budget_exhausted = False
    for rank, row in enumerate(rows, start=1):
        row["priority_rank"] = rank
        if row["planned_depth"] in _DEPTHS:
            row["target_estimated"] = row["estimated"]
            row["within_budget"] = False
            row["execution_pass"] = 2
        elif row["planned_depth"] == "cached_only":
            row["within_budget"] = True
            row["budget_status"] = "cached_only_deferred" if row.get("needs_refresh") else "not_required_cached"
            row["execution_pass"] = None
        else:
            row["within_budget"] = True
            row["budget_status"] = "not_required_cached"
            row["execution_pass"] = None

    work_rows = [row for row in rows if row["planned_depth"] in _DEPTHS]
    # Pass 1: reserve one minimal useful quick pass for every issuer without a baseline.
    for row in work_rows:
        if row.get("achieved_depth") is not None or row.get("identity_status") == "conflict":
            continue
        quick_estimate = row.get("quick_estimated") or row.get("estimated")
        quick_cost = float((quick_estimate or {}).get("cost_eur") or 0.0)
        row["planned_depth"] = "quick"
        row["estimated"] = quick_estimate
        row["execution_pass"] = 1
        if quick_cost <= remaining_budget + 1e-9:
            row["within_budget"] = True
            row["budget_status"] = "planned_within_budget"
            remaining_budget -= quick_cost
            row["_quick_reserved"] = True
            row["_quick_cost"] = quick_cost
        else:
            row["within_budget"] = False
            row["budget_status"] = "deferred_budget"
            row["planned_depth"] = row.get("target_depth") or "quick"
            row["estimated"] = row.get("target_estimated") or quick_estimate
            row["execution_pass"] = 2
            row["coverage_action"] = "defer"
            budget_exhausted = True

    # Pass 2: only now allocate target-depth upgrades. First finish uncovered rows whose quick
    # reservation succeeded, then order upgrades for issuers that already have a baseline.
    for row in work_rows:
        if not row.get("_quick_reserved") or not row.get("target_depth") or row.get("target_depth") == "quick":
            continue
        target_estimate = row.get("target_estimated") or row["estimated"]
        target_cost = float((target_estimate or {}).get("cost_eur") or 0.0)
        incremental = max(0.0, target_cost - float(row.get("_quick_cost") or 0.0))
        if incremental <= remaining_budget + 1e-9:
            row["planned_depth"] = row["target_depth"]
            row["estimated"] = target_estimate
            row["execution_pass"] = 2
            remaining_budget -= incremental
        else:
            row["upgrade_deferred"] = True
            row["upgrade_deferred_reason"] = "budget"
            row["coverage_action"] = "upgrade"
    for row in work_rows:
        if row.get("achieved_depth") is None or row.get("identity_status") == "conflict":
            continue
        target_estimate = row.get("target_estimated") or row["estimated"]
        target_cost = float((target_estimate or {}).get("cost_eur") or 0.0)
        if target_cost <= remaining_budget + 1e-9:
            row["planned_depth"] = row.get("target_depth") or row["planned_depth"]
            row["estimated"] = target_estimate
            row["within_budget"] = True
            row["budget_status"] = "planned_within_budget"
            row["execution_pass"] = 2
            remaining_budget -= target_cost
        else:
            row["within_budget"] = False
            row["budget_status"] = "deferred_budget"
            row["planned_depth"] = "cached"
            row["estimated"] = target_estimate
            row["coverage_action"] = "defer"
            row["execution_pass"] = 2
            budget_exhausted = True

    for row in rows:
        row["predicted_cost_eur"] = float((row.get("estimated") or {}).get("cost_eur") or 0.0)
        if row.get("_quick_reserved") and row["planned_depth"] != row.get("target_depth") and row.get("target_depth") in _DEPTHS:
            row["upgrade_deferred"] = True
            row["upgrade_deferred_reason"] = "budget_or_policy"
            row["coverage_action"] = "upgrade"
        row["next_depth"] = row["planned_depth"] if row["planned_depth"] in _DEPTHS else None
        action = _text(row.get("coverage_action"))
        if action in {"upgrade", "defer"}:
            row["coverage_action_target_depth"] = row.get("target_depth")
            row["coverage_action_estimated_cost_eur"] = (row.get("target_estimated") or row.get("estimated") or {}).get("cost_eur")
        elif action in {"first_analysis", "refresh"}:
            row["coverage_action_target_depth"] = row.get("target_depth") or row.get("planned_depth")
            row["coverage_action_estimated_cost_eur"] = (row.get("estimated") or {}).get("cost_eur")
        else:
            row["coverage_action_target_depth"] = None
            row["coverage_action_estimated_cost_eur"] = 0.0
        row["within_quick_baseline_planned"] = bool(
            row.get("identity_status") != "conflict"
            and (
                (row.get("achieved_depth") is not None)
                or (row.get("planned_depth") in _DEPTHS and row.get("within_budget") is True)
            )
        )
        row["coverage_status_after_plan"] = (
            "blocked"
            if row.get("identity_status") == "conflict"
            else (
                "target_met"
                if row.get("achieved_depth") and row.get("target_depth") and depth_rank(row["achieved_depth"]) >= depth_rank(row["target_depth"])
                else (
                    "baseline_complete_upgrade_pending"
                    if row.get("achieved_depth") and row.get("target_depth")
                    else ("uncovered" if row.get("target_depth") else "target_met")
                )
            )
        )
        if row.get("budget_status") == "deferred_budget":
            row["coverage_status_after_plan"] = "uncovered" if row.get("achieved_depth") is None else "baseline_complete_upgrade_pending"

    queue_out = {str(key): dict(value) for key, value in queue_state.items()}
    for row in rows:
        issuer_key = _text(row.get("issuer_id"))
        if row.get("target_depth") and row.get("coverage_status") == "target_met" and row["planned_depth"] == "cached":
            queue_out.pop(issuer_key, None)
            continue
        needs_queue = bool(
            row.get("budget_status") == "deferred_budget"
            or row.get("upgrade_deferred") is True
            or row.get("coverage_action") == "defer"
        )
        if needs_queue:
            existing = queue_out.get(issuer_key)
            if existing is None:
                queue_sequence += 1
                existing = {
                    "first_deferred_seq": queue_sequence,
                    "first_deferred_at": as_of_text,
                    "deferral_count": 0,
                    "reason": row.get("budget_status") or row.get("coverage_action"),
                }
            existing["deferral_count"] = int(_num(existing.get("deferral_count")) or 0) + 1
            existing["last_deferred_at"] = as_of_text
            existing["reason"] = row.get("budget_status") or row.get("coverage_action")
            existing["target_depth"] = row.get("target_depth")
            existing["achieved_depth"] = row.get("achieved_depth")
            queue_out[issuer_key] = existing
        if issuer_key in queue_out:
            row["queue_since"] = queue_out[issuer_key].get("first_deferred_at")
            row["first_deferred_seq"] = queue_out[issuer_key].get("first_deferred_seq")
            row["deferral_count"] = queue_out[issuer_key].get("deferral_count")
            row["queue_reason"] = queue_out[issuer_key].get("reason")
    known_issuer_ids = {_text(row.get("issuer_id")) for row in unique}
    queue_out = {key: value for key, value in queue_out.items() if key in known_issuer_ids}

    def _non_eligible_reason(row: dict) -> str:
        explicit = _text(row.get("non_research_reason"))
        if explicit:
            return explicit
        asset_class = _text(row.get("asset_class")).casefold()
        if asset_class in {"cash", "crypto"}:
            return f"{asset_class}_position_no_company_research"
        if row.get("fund_like"):
            return "fund_like_no_company_research"
        return "not_research_eligible"

    def _coverage(predicate) -> float:
        if eligible_total <= 0:
            return 0.0
        return round(sum(float(row.get("nav_weight") or 0.0) for row in rows if predicate(row)) / eligible_total, 6)

    def _rank(depth) -> int:
        return depth_rank(depth)

    def _target_met_achieved(row) -> bool:
        return bool(row.get("target_depth") and _rank(row.get("achieved_depth")) >= _rank(row.get("target_depth")))

    def _target_expected_planned(row) -> bool:
        return _target_met_achieved(row) or bool(row.get("target_depth") and _rank(row.get("planned_depth")) >= _rank(row.get("target_depth")))

    def _target_expected_budget(row) -> bool:
        return _target_met_achieved(row) or bool(
            row.get("target_depth") and row["planned_depth"] in _DEPTHS and row.get("within_budget") and _rank(row.get("planned_depth")) >= _rank(row.get("target_depth"))
        )

    def _quick_expected_budget(row) -> bool:
        return bool(row.get("achieved_depth")) or bool(row["planned_depth"] in _DEPTHS and row.get("within_budget"))

    coverage_before = _coverage(_target_met_achieved)
    coverage_after_planned = _coverage(_target_expected_planned)
    coverage_after_budget = _coverage(_target_expected_budget)
    quick_coverage_before = _coverage(lambda row: bool(row.get("achieved_depth")))
    quick_coverage_after_budget = _coverage(_quick_expected_budget)
    planned_rows = [row for row in rows if row["planned_depth"] in _DEPTHS]
    within_rows = [row for row in planned_rows if row.get("within_budget")]
    outcome_counts: dict[str, int] = {}
    for row in rows:
        outcome_counts[row["research_outcome"]] = outcome_counts.get(row["research_outcome"], 0) + 1
    triage_priorities = [row["issuer_id"] for row in rows if row.get("triage_required")]
    summary = {
        "mode": effective_mode,
        "depth_mode": effective_mode,
        "policy_version": POLICY_VERSION,
        "refresh_missing": bool(refresh_missing),
        "outcome_counts": outcome_counts,
        "coverage_status_counts": {status: sum(1 for row in rows if row.get("coverage_status") == status) for status in sorted({row.get("coverage_status") for row in rows if row.get("coverage_status")})},
        "achieved_depth_counts": {str(depth): sum(1 for row in rows if (row.get("achieved_depth") or "none") == (depth or "none")) for depth in ("quick", "standard", "deep", "none")},
        "target_depth_counts": {str(depth): sum(1 for row in rows if (row.get("target_depth") or "none") == (depth or "none")) for depth in ("quick", "standard", "deep", "none")},
        "coverage_action_counts": {action: sum(1 for row in rows if row.get("coverage_action") == action) for action in sorted({row.get("coverage_action") for row in rows if row.get("coverage_action")})},
        "queue_count": sum(1 for row in rows if row.get("queue_since")),
        "identity_conflict_count": sum(1 for row in rows if row.get("identity_status") == "conflict"),
        "triage_only_count": len(triage_priorities),
        "budget_deferred_count": sum(1 for row in rows if row.get("budget_status") == "deferred_budget"),
        "as_of": as_of_text,
        "base_currency": currency,
        "budget_eur": round(budget, 6),
        "remaining_budget_eur": round(remaining_budget, 6),
        "model": model,
        "stale_after_days": stale_after_days,
        "input_rows": input_stats.get("input_rows", 0),
        "unique_issuers": len(unique),
        "research_eligible_issuers": len(eligible),
        "non_research_eligible_issuers": len(non_eligible),
        "already_available_count": sum(1 for row in rows if row["cache_status"] == "available_current"),
        "available_stale_count": sum(1 for row in rows if row["cache_status"] == "available_stale"),
        "missing_count": sum(1 for row in rows if row["cache_status"] == "missing"),
        "incompatible_count": sum(1 for row in rows if row["cache_status"] in {"incompatible_schema", "legacy_schema", "superseded", "point_in_time_refused", "ambiguous_name"}),
        "needs_refresh_count": sum(1 for row in rows if row.get("needs_refresh")),
        "planned_research_count": len(planned_rows),
        "planned_within_budget_count": len(within_rows),
        "upgrade_deferred_count": sum(1 for row in rows if row.get("upgrade_deferred")),
        "refresh_tickers": "all"
        if full_refresh
        else (sorted(str(v) for v in refresh_tickers) if isinstance(refresh_tickers, (list, tuple, set)) else (str(refresh_tickers) if refresh_tickers else [])),
        "nav_coverage_before": coverage_before,
        "nav_coverage_after_planned": coverage_after_planned,
        "nav_coverage_after_budget": coverage_after_budget,
        "quick_nav_coverage_before": quick_coverage_before,
        "quick_nav_coverage_after_budget": quick_coverage_after_budget,
        "coverage_meaning": "nav_coverage_* is achieved/expected target-depth coverage; quick_nav_coverage_* is minimum baseline coverage. Planned figures are expectations, never completed coverage.",
        "expected_nav_coverage_improvement": round(coverage_after_planned - coverage_before, 6),
        "expected_nav_coverage_improvement_within_budget": round(coverage_after_budget - coverage_before, 6),
        "expected_quick_coverage_improvement_within_budget": round(quick_coverage_after_budget - quick_coverage_before, 6),
        "coverage_denominator": "research_eligible_weight",
        "estimated_provider_requests": sum(int(row["estimated"]["provider_requests"]) for row in planned_rows),
        "estimated_ai_calls": sum(int(row["estimated"]["ai_calls"]) for row in planned_rows),
        "estimated_input_tokens": sum(int(row["estimated"]["input_tokens"]) for row in planned_rows),
        "estimated_output_tokens": sum(int(row["estimated"]["output_tokens"]) for row in planned_rows),
        "estimated_total_tokens": sum(int(row["estimated"]["total_tokens"]) for row in planned_rows),
        "estimated_expenditure_eur": round(sum(float(row["estimated"]["cost_eur"]) for row in planned_rows), 6),
        "predicted_expenditure_eur": round(sum(float(row["estimated"]["cost_eur"]) for row in planned_rows), 6),
        "estimated_expenditure_within_budget_eur": round(sum(float(row["estimated"]["cost_eur"]) for row in within_rows), 6),
        "cache_decision_counts": {
            action: sum(1 for row in rows if (row.get("cache_decision") or {}).get("action") == action)
            for action in sorted({(row.get("cache_decision") or {}).get("action") for row in rows if (row.get("cache_decision") or {}).get("action")})
        },
        "forced_refresh_count": sum(1 for row in rows if row.get("forced_refresh")),
        "cost_calibration": calibration,
        "library_diagnostics": library.diagnostics(),
        "queue_sequence": queue_sequence,
    }
    remaining_priorities = [
        row["issuer_id"]
        for row in rows
        if row["planned_depth"] in _DEPTHS and not row.get("within_budget") or row.get("upgrade_deferred") or row.get("coverage_action") == "defer"
    ]
    for row in rows:
        row.pop("_quick_reserved", None)
        row.pop("_quick_cost", None)
    ordered_completed = {str(key): dict(value) for key, value in _resume_completed(resume_state).items()}
    resume_state_out = {
        "schema": RESUME_SCHEMA,
        "completed": ordered_completed,
        "attempts": _resume_attempts(resume_state),
        "queue": queue_out,
        "queue_sequence": queue_sequence,
        "signal_scan_cursor": queue_meta["signal_scan_cursor"],
    }
    plan = {
        "schema": PLAN_SCHEMA,
        "version": 1,
        "mode": effective_mode,
        "as_of": as_of_text,
        "base_currency": currency,
        "budget_eur": round(budget, 6),
        "policy_version": POLICY_VERSION,
        "coverage_contract_version": POLICY_CONTRACT_VERSION,
        "preview": bool(preview),
        "summary": summary,
        "issuers": rows,
        "remaining_priorities": remaining_priorities,
        "triage_priorities": triage_priorities,
        "non_eligible": [
            {
                "issuer_id": row.get("issuer_id"),
                "ticker": row.get("ticker"),
                "name": row.get("name"),
                "asset_class": row.get("asset_class"),
                "reason": _non_eligible_reason(row),
                "nav_weight": row.get("nav_weight"),
            }
            for row in non_eligible
        ],
        "queue": queue_out,
        "resume_state": resume_state_out,
    }
    if state_path and not preview:
        save_research_state(resume_state_out, state_path)
    return plan


# --------------------------------------------------------------------------------------
# WP4 execution
# --------------------------------------------------------------------------------------


def _fallback_research_depth(item: dict, plan: dict) -> str:
    """Depth to use when a plan row that was cached at planning time needs live research at execution.

    Preserves an explicitly requested depth when derivable from the row or the plan
    mode (e.g. a ``deep`` plan whose cached issuer disappeared); ``auto``/``cached_only``
    plans fall back to ``standard``.
    """
    for key in ("research_depth", "requested_depth", "original_planned_depth", "target_depth"):
        value = _text(item.get(key)).casefold()
        if value in _DEPTHS:
            return value
    summary = plan.get("summary") if isinstance(plan.get("summary"), dict) else {}
    for value in (plan.get("mode"), summary.get("depth_mode"), summary.get("mode")):
        text = _text(value).casefold()
        if text in _DEPTHS:
            return text
    return "standard"


def _issuer_stub_from_plan_row(row: dict) -> dict:
    return {
        "issuer_id": row.get("issuer_id"),
        "ticker": row.get("ticker"),
        "symbol": row.get("symbol") or row.get("ticker"),
        "name": row.get("name"),
        "issuer_name": row.get("name"),
        "isin": row.get("isin"),
        "cik": row.get("cik"),
        "company_id": row.get("company_id"),
        "canonical_ticker": row.get("canonical_ticker"),
        "canonical_cik": row.get("canonical_cik"),
        "canonical_name": row.get("canonical_name"),
        "identity_status": row.get("identity_status"),
        "identity_verified": row.get("identity_verified") is True,
        "identity_quarantined": row.get("identity_quarantined") is True,
        "identity_conflict": row.get("identity_conflict"),
        "resolved_identity": row.get("resolved_identity"),
        "issuer_identifiers": row.get("issuer_identifiers"),
        "exchange": row.get("exchange"),
        "listings": row.get("listings") or [],
        "broker_tickers": row.get("broker_tickers") or [],
        "asset_class": "equity",
        "research_eligible": True,
    }


def _client_spend(client) -> float | None:
    """Settled EUR spend for this client if the implementation exposes it."""
    if client is None:
        return None
    try:
        usage = client.usage_summary()
        if isinstance(usage, dict):
            value = _num(usage.get("estimated_cost_eur") if usage.get("estimated_cost_eur") is not None else usage.get("cost_eur"))
            if value is not None:
                return float(value)
        value = _num(getattr(client, "spent_eur", None))
        return float(value) if value is not None else None
    except Exception:
        return None


def _execution_limitation_kind(limitation, outcome: dict | None = None) -> str | None:
    """Typed WP5 limitation kind for an execution row (provider quota / no route / …)."""
    explicit = _text((outcome or {}).get("limitation_kind") if isinstance(outcome, dict) else "")
    if explicit in {"provider_quota", "no_route", "not_disclosed", "insufficient_evidence", "budget_deferred", "memory_pressure", "provider_restriction", "source_unavailable"}:
        return explicit
    text = " ".join(
        [
            _text(limitation),
            _text((outcome or {}).get("error") if isinstance(outcome, dict) else ""),
            _text((outcome or {}).get("rejection_reason") if isinstance(outcome, dict) else ""),
        ]
    ).casefold()
    if "429" in text or "rate limit" in text or "rate_limit" in text or "too many requests" in text:
        return "provider_quota"
    if "quota" in text and ("exceed" in text or "provider" in text or text.strip().startswith("provider_quota")):
        return "provider_quota"
    if "no_adapter" in text or "no route" in text or "no_route" in text:
        return "no_route"
    if "not disclosed" in text or "undisclosed" in text:
        return "not_disclosed"
    if "budget" in text and ("defer" in text or "does not fit" in text or "exhaust" in text):
        return "budget_deferred"
    if "memory_pressure" in text or "low memory" in text or "low_memory" in text:
        return "memory_pressure"
    return None


def _rate_limit_signal_text(text: str) -> bool:
    lowered = str(text or "").casefold()
    return any(
        token in lowered
        for token in (
            "429",
            "rate limit",
            "rate_limit",
            "too many requests",
            "provider_quota",
            "quota exceeded",
            "quota/plan-entitlement",
            "quota exhausted",
            "daily quota",
        )
    )


def _is_rate_limit_exception(exc: BaseException | None) -> bool:
    if exc is None:
        return False
    if isinstance(exc, QuotaExhaustedError):
        return True
    return _rate_limit_signal_text(f"{type(exc).__name__}: {exc}")


def _is_rate_limit_outcome(outcome: dict | None) -> bool:
    if not isinstance(outcome, dict):
        return False
    if _text(outcome.get("limitation_kind")).casefold() == "provider_quota":
        return True
    if _execution_limitation_kind(outcome.get("limitation"), outcome) == "provider_quota":
        return True
    text = " ".join(
        _text(outcome.get(key))
        for key in ("limitation", "rejection_reason", "error", "research_outcome", "status")
    )
    return _rate_limit_signal_text(text)


def _rate_limit_retry_delay(exc: BaseException | None, outcome: dict | None, attempt: int) -> float:
    explicit = None
    for source in (exc, outcome if isinstance(outcome, dict) else None):
        if source is None:
            continue
        value = getattr(source, "retry_after_seconds", None)
        if value is None and isinstance(source, dict):
            value = source.get("retry_after_seconds")
        if value is not None:
            try:
                explicit = float(value)
                break
            except (TypeError, ValueError):
                pass
    if explicit is None:
        text = " ".join(
            [
                f"{type(exc).__name__}: {exc}" if exc is not None else "",
                _text((outcome or {}).get("limitation") if isinstance(outcome, dict) else ""),
            ]
        )
        match = re.search(r"retry[-_ ]?after\s*[:=]\s*([0-9]+(?:\.[0-9]+)?)", text, flags=re.IGNORECASE)
        if match:
            try:
                explicit = float(match.group(1))
            except ValueError:
                explicit = None
    if explicit is not None and explicit > 0:
        return min(_RATE_LIMIT_BACKOFF_MAX_SECONDS, explicit)
    base = _RATE_LIMIT_BACKOFF_BASE_SECONDS * (2 ** max(0, attempt - 1))
    return min(_RATE_LIMIT_BACKOFF_MAX_SECONDS, base)


def _execution_cache_decision(item: dict) -> dict:
    """Shared cache/refresh decision for one plan row (planner decision wins when consistent)."""
    stored = item.get("cache_decision") if isinstance(item.get("cache_decision"), dict) else {}
    derived = _shared_cache_decision(
        cache_status=item.get("cache_status"),
        planned_depth=item.get("planned_depth") if _text(item.get("planned_depth")) in _DEPTHS else None,
        coverage_action=item.get("coverage_action"),
        refresh_selected=bool(item.get("refresh_selected")),
        full_refresh=bool(stored.get("full_refresh")),
        event_gap=bool(item.get("event_gap")),
        needs_refresh=bool(item.get("needs_refresh")),
        identity_status=item.get("identity_status"),
        achieved_depth=item.get("achieved_depth"),
    )
    if not stored:
        return derived
    merged = {**derived, **{key: value for key, value in stored.items() if value is not None}}
    # Hand-built/mutated plan rows may tighten needs_refresh/refresh after planning;
    # an explicit tightening always wins over the stored planner decision.
    if item.get("refresh_selected") or item.get("cache_status") == "available_stale" or item.get("event_gap") or item.get("coverage_action") == "refresh":
        merged["action"] = "forced_refresh"
        merged["bucket"] = "forced_refresh"
        merged["forced_refresh"] = True
        merged["reuse_discount_eligible"] = False
        merged["bypass_cache_on_execute"] = True
    elif item.get("needs_refresh") and _text(item.get("planned_depth")) in _DEPTHS and derived["action"] == "forced_refresh":
        merged.update(derived)
    return merged


def _mark_no_spend(row: dict, cost_basis: str, limitation_kind: str | None = None) -> None:
    """Record an honestly zero spend for a row that attempted no paid call."""
    row["actual_cost_eur"] = 0.0
    row["cost_basis"] = cost_basis
    row["spend_type"] = "no_spend"
    if limitation_kind is not None:
        row["limitation_kind"] = limitation_kind


def _auth_failed(client, outcome: dict | None = None) -> bool:
    if getattr(client, "auth_failed", False) is True:
        return True
    text = " ".join(str((outcome or {}).get(key) or "") for key in ("limitation", "rejection_reason", "error")).casefold()
    return "auth_failed" in text or "authentication failed" in text or "invalid api key" in text


def _client_auth_providers(client) -> set[str]:
    """Providers that have auth-denied on this client (per-provider set; legacy bool fallback).

    Defensive: clients that refuse attribute access (e.g. offline exploding doubles) yield no
    blocked providers instead of raising.
    """
    try:
        providers = getattr(client, "_auth_failed_providers", None)
    except Exception:  # pylint: disable=broad-except
        return set()
    if isinstance(providers, (set, frozenset, list, tuple)) and providers:
        return {str(provider) for provider in providers}
    try:
        if getattr(client, "auth_failed", False) is True:
            return {str(getattr(client, "provider", None) or DEFAULT_AI_PROVIDER)}
    except Exception:  # pylint: disable=broad-except
        return set()
    return set()


def _new_auth_providers(client, outcome: dict | None, before: set[str]) -> set[str]:
    """Providers newly auth-blocked by an attempt, from structured client state only.

    Error text and the baseline provider are never used for attribution: an ``AuthenticationError``
    raised for an already-blocked routed provider must not newly block the healthy baseline.
    ``outcome`` is accepted for call-site symmetry but intentionally not consulted.
    """
    del outcome
    return _client_auth_providers(client) - set(before)


def _task_provider_universe(client) -> set[str]:
    """All providers this client's tasks could use: baseline plus any routed providers."""
    universe = {str(getattr(client, "provider", None) or DEFAULT_AI_PROVIDER)}
    try:
        for route in parse_ai_task_routes().values():
            if route.provider:
                universe.add(route.provider)
    except Exception:  # pylint: disable=broad-except
        pass
    return universe


def _routing_provenance(calls, outcome: dict | None = None, *, routing_profile: dict | None = None, routing_fingerprint: str | None = None) -> dict:
    """Effective provider/model/reasoning provenance from an attempt's calls (or its usage)."""
    providers: list[str] = []
    models: list[str] = []
    efforts: list[str] = []
    for call in calls or []:
        for values, field in ((providers, "provider"), (models, "model"), (efforts, "reasoning_effort")):
            value = getattr(call, field, None)
            if value and str(value) not in values:
                values.append(str(value))
    if not providers and isinstance(outcome, dict):
        usage = outcome.get("ai_usage") if isinstance(outcome.get("ai_usage"), dict) else {}
        breakdown = usage.get("provider_breakdown") if isinstance(usage.get("provider_breakdown"), dict) else {}
        for provider_id, bucket in breakdown.items():
            if isinstance(bucket, dict) and bucket.get("calls"):
                providers.append(str(provider_id))
                for model_id in (bucket.get("models") or {}):
                    if str(model_id) not in models:
                        models.append(str(model_id))
        if not providers and usage.get("provider"):
            providers.append(str(usage["provider"]))
        if not models and usage.get("model"):
            models.append(str(usage["model"]))

    def _sole(values):
        return values[0] if len(values) == 1 else ("mixed" if values else None)

    provenance = {
        "provider": _sole(providers),
        "model": _sole(models),
        "reasoning_effort": _sole(efforts),
        "providers": providers,
        "models": models,
        "reasoning_efforts": efforts,
    }
    if routing_profile is not None:
        provenance["routing_profile"] = routing_profile
    if routing_fingerprint is not None:
        provenance["routing_fingerprint"] = routing_fingerprint
    return provenance


def _apply_coverage_fields(row: dict, item: dict, analysis: dict | None, derived: dict | None = None) -> dict:
    """Update achieved depth/coverage from the resulting artifact, never from plan target alone."""
    target_depth = item.get("target_depth")
    contract = coverage_contract(
        analysis,
        target_depth=target_depth,
        identity_status=row.get("identity_status"),
        outcome_info=derived,
    )
    row.update(
        {
            "target_depth": target_depth,
            "achieved_depth": contract["achieved_depth"] if analysis is not None else item.get("achieved_depth"),
            "coverage_status": contract["coverage_status"] if analysis is not None else item.get("coverage_status"),
            "coverage_contract_version": contract["coverage_contract_version"],
            "coverage_missing_requirements": contract.get("missing_requirements") if analysis is not None else item.get("coverage_missing_requirements") or [],
            "coverage_action": contract["coverage_action"] if analysis is not None else item.get("coverage_action"),
        }
    )
    return contract


def _apply_outcome_fields(row: dict, analysis: dict | None, *, acquisition_kind=None, limitation=None, identity_status=None) -> dict:
    derived = derive_outcome(analysis, acquisition_kind=acquisition_kind, limitation=limitation, identity_status=identity_status)
    row.update(outcome_fields(derived))
    return derived


def execute_research_plan(
    plan: dict,
    *,
    offline: bool = True,
    ai_client=None,
    cache_root=None,
    analyses_dir=None,
    as_of: str | None = None,
    budget_eur: float | None = None,
    acquire_fn=None,
    state_path: str | Path | None = None,
    resume_state: dict | None = None,
    skip_governance: bool = True,
    resolve_ticker=None,
    issuer_resolver=None,
    max_workers: int = 1,
    parallelize: int | bool | None = None,
    memory_sampler=None,
    analysis_library: _AnalysisLibrary | None = None,
) -> dict:
    """Execute a research plan in priority order with isolation and a budget cap.

    Only issuers whose planned depth is ``quick``/``standard``/``deep`` trigger new
    research, and only when ``offline`` is false. Offline execution re-checks the cache
    library and never calls the network or an AI provider. ``acquire_fn(issuer)`` may be
    injected for deterministic testing/integration; by default the existing
    ``_acquire_analyses`` chain is reused per issuer so one failure never discards the
    successes of the others. Booked spend uses the plan's deterministic estimates, so
    budget exhaustion is reproducible. ``max_workers > 1`` runs per-company research
    concurrently up to that bound; provider rate limits automatically lower the
    concurrency and retry the affected issuer after a bounded backoff. No shared caches
    are deleted.

    Memory-pressure admission treats the requested bound as a ceiling only:
    submissions start with one admitted issuer for real workloads and earn each
    additional concurrent slot only after a terminal attempt completes under
    healthy headroom and a later periodic sample (sampled while worker futures
    are running, including the serial path before each launch) still shows
    healthy headroom; falling below healthy tiers resets the ramp to the
    startup cap. Admission stops launching new work when headroom falls —
    already-running work is not protected and may exhaust RAM — and remaining
    live work is deferred with an explicit low-memory reason once headroom is
    critical. Sparse admission progress (admitted/total and actual workers) is
    reported through the progress reporter when observable. ``memory_sampler``
    may inject a probe sample/dict/byte count (or raise/return ``None`` for
    unsupported telemetry); by default the Linux ``meminfo``/cgroup probe in
    :mod:`.memory_probe` is used.
    """
    plan = plan or {}
    items = [row for row in (plan.get("issuers") or []) if isinstance(row, dict)]

    def _execution_order(row: dict) -> tuple:
        planned = _text(row.get("planned_depth"))
        if planned in _DEPTHS:
            return (1 if int(_num(row.get("execution_pass")) or 2) == 1 else 2, int(_num(row.get("priority_rank")) or 999999), str(row.get("issuer_id")))
        return (0, int(_num(row.get("priority_rank")) or 999999), str(row.get("issuer_id")))

    items.sort(key=_execution_order)
    workers = resolve_parallel_workers(parallelize if parallelize is not None else max_workers)
    adaptive = workers > 1
    as_of_text = _date_text(as_of) or _date_text(plan.get("as_of")) or datetime.now(UTC).date().isoformat()
    as_of_dt = _as_datetime(as_of_text)
    effective_budget = float(budget_eur) if budget_eur is not None else float(_num(plan.get("budget_eur")) or 0.0)
    completed: dict[str, dict] = {}
    library = analysis_library if analysis_library is not None else _AnalysisLibrary(Path(analyses_dir) if analyses_dir else DEFAULT_ANALYSES_DIR, cache_root=Path(cache_root) if cache_root else DEFAULT_CACHE_DIR)

    rows_by_index: dict[int, dict] = {}
    live_jobs: list[dict] = []
    outcomes: dict[str, dict] = {}
    analyses: dict[str, dict] = {}
    spent_estimate = 0.0
    spent_actual = 0.0
    previous_attempts = _resume_attempts(resume_state)
    attempts = dict(previous_attempts)
    actual_known = _client_spend(ai_client) is not None
    auth_blocked: set[str] = _client_auth_providers(ai_client)
    try:
        _execution_routing_profile = ai_routing_profile(
            baseline_provider=getattr(ai_client, "provider", None),
            baseline_model=getattr(ai_client, "model", None),
            baseline_reasoning_effort=getattr(ai_client, "reasoning_effort", None),
        )
    except Exception:  # pylint: disable=broad-except
        _execution_routing_profile = None
    _execution_routing_fingerprint = ai_routing_fingerprint(_execution_routing_profile) if _execution_routing_profile else None
    client_before = _client_spend(ai_client)
    if client_before is not None:
        actual_known = True
        billed_cursor: float | None = client_before
    else:
        billed_cursor = None

    for index, item in enumerate(items):
        issuer_id = _text(item.get("issuer_id"))
        stub = _issuer_stub_from_plan_row(item)
        planned_depth = _text(item.get("planned_depth")) or "cached"
        original_planned_depth = planned_depth
        # Depth actually requested for any live research on this issuer. Preserve an
        # explicit quick/standard/deep plan depth verbatim (never blindly overwrite
        # e.g. deep with standard); only the cache-disappeared fallback for a
        # cached/other row derives a depth from the plan request, defaulting to
        # standard for auto/cached-only plans.
        effective_research_depth = original_planned_depth if original_planned_depth in _DEPTHS else _fallback_research_depth(item, plan)
        estimated_cost = float((item.get("estimated") or {}).get("cost_eur") or 0.0)
        cache_decision = _execution_cache_decision(item)
        row: dict = {
            "issuer_id": issuer_id,
            "ticker": item.get("ticker"),
            "identity_status": item.get("identity_status") or "unverified",
            "planned_depth": planned_depth,
            "research_depth": planned_depth if planned_depth in _DEPTHS else None,
            "estimated_cost_eur": round(estimated_cost, 6),
            "predicted_cost_eur": round(estimated_cost, 6),
            "actual_cost_eur": None,
            "cost_basis": None,
            "spend_type": "predicted",
            "limitation_kind": None,
            "cache_decision": cache_decision,
            "forced_refresh": bool(cache_decision.get("forced_refresh")),
            "estimated": item.get("estimated"),
            "budget_status": None,
            "source_label": item.get("cache_source_label"),
            "cache_match_basis": item.get("cache_match_basis"),
            "schema_status": item.get("schema_status"),
            "analysis_as_of": item.get("analysis_as_of"),
            "limitation": None,
            "attempt_fingerprint": _attempt_fingerprint({**item, "planned_depth": planned_depth}, as_of_text),
            "target_depth": item.get("target_depth"),
            "achieved_depth": item.get("achieved_depth"),
            "coverage_status": item.get("coverage_status"),
            "coverage_contract_version": item.get("coverage_contract_version"),
            "coverage_missing_requirements": item.get("coverage_missing_requirements") or [],
            "coverage_action": item.get("coverage_action"),
            "execution_pass": item.get("execution_pass"),
            "queue_since": item.get("queue_since"),
            "first_deferred_seq": item.get("first_deferred_seq"),
            "deferral_count": item.get("deferral_count"),
        }
        if row.get("identity_status") == "conflict" or item.get("identity_quarantined") is True:
            row["identity_quarantined"] = True
            row.update(
                {
                    "status": "blocked_identity",
                    "limitation": "identity_conflict: confirm the issuer identity and canonical research ticker/CIK before cache reuse or paid research",
                    "budget_status": "blocked_before_research",
                }
            )
            _apply_outcome_fields(row, None, identity_status="conflict", limitation=row["limitation"])
            _mark_no_spend(row, "blocked_before_research_no_spend")
            rows_by_index[index] = row
            outcomes[issuer_id] = {
                "status": row["status"],
                "analysis_available": False,
                "identity_status": "conflict",
                "limitation": row["limitation"],
                "research_outcome": row["research_outcome"],
                "predicted_cost_eur": row["predicted_cost_eur"],
                "actual_cost_eur": row["actual_cost_eur"],
                "cost_basis": row["cost_basis"],
                "spend_type": row["spend_type"],
                "cache_decision": row["cache_decision"],
                "limitation_kind": row["limitation_kind"],
            }
            continue
        try:
            if planned_depth not in _DEPTHS:
                lookup = library.lookup(stub, as_of_dt=as_of_dt)
                if lookup.get("analysis") is not None:
                    analyses[issuer_id] = lookup["analysis"]
                    row.update(
                        {
                            "status": "cached",
                            "source_label": _source_label(lookup.get("source")),
                            "cache_match_basis": lookup.get("cache_match_basis"),
                            "schema_status": lookup.get("schema_status"),
                            "analysis_as_of": lookup.get("analysis_as_of"),
                        }
                    )
                    derived = _apply_outcome_fields(row, lookup.get("analysis"), identity_status=row.get("identity_status"))
                    _apply_coverage_fields(row, item, lookup.get("analysis"), derived)
                    row["budget_status"] = "not_required_cached"
                    _mark_no_spend(row, "cache_hit_no_spend")
                    completed[issuer_id] = {
                        "status": "cached",
                        "artifact_ref": _source_label(lookup.get("source")),
                        "planned_depth": planned_depth,
                        "research_depth": row.get("research_depth"),
                        "achieved_depth": row.get("achieved_depth"),
                        "target_depth": row.get("target_depth"),
                        "source_label": row["source_label"],
                        "cache_match_basis": row["cache_match_basis"],
                        "schema_status": row["schema_status"],
                        "analysis_as_of": row["analysis_as_of"],
                        "actual_cost_eur": 0.0,
                        "predicted_cost_eur": row["predicted_cost_eur"],
                        "cost_basis": row["cost_basis"],
                        "cache_decision": row["cache_decision"],
                        "forced_refresh": bool(row["forced_refresh"]),
                    }
                elif planned_depth == "cached_only":
                    row.update({"status": "deferred_cached_only", "limitation": lookup.get("reason") or "cached-only mode: no compatible cached research available", "coverage_action": "first_analysis"})
                    _mark_no_spend(row, "cached_only_no_spend")
                elif offline:
                    row.update({"status": "deferred_offline", "limitation": lookup.get("reason") or "offline mode: no current cached company analysis was available", "coverage_action": "defer"})
                    _mark_no_spend(row, "offline_no_spend")
                else:
                    # Cache changed since planning: fall through to live acquisition below.
                    # Use the originally requested plan depth when derivable (an explicit
                    # quick/standard/deep row depth, or a quick/standard/deep plan mode);
                    # auto/cached-only plans fall back to standard. An explicit deep is
                    # never blindly overwritten with standard.
                    planned_depth = effective_research_depth
                    row["planned_depth"] = planned_depth
                    row["research_depth"] = planned_depth
                    # Cache disappeared after planning: the row was costed as cached
                    # (0.0), so recompute the live-research estimate before the budget
                    # check below can (or cannot) defer this issuer.
                    plan_calibration = (plan.get("summary") or {}).get("cost_calibration") if isinstance(plan.get("summary"), dict) else None
                    fallback_decision = _shared_cache_decision(planned_depth=planned_depth, coverage_action="first_analysis", achieved_depth=None)
                    fallback_cal_cost, fallback_cal_key = _calibrated_cost(plan_calibration if isinstance(plan_calibration, dict) else None, planned_depth, fallback_decision)
                    fallback_estimate = _estimate(
                        planned_depth,
                        model=plan.get("model") or resolve_ai_config().model,
                        reuse_discount=False,
                        calibrated_cost_eur=fallback_cal_cost,
                        calibration_key=fallback_cal_key,
                    )
                    estimated_cost = float(fallback_estimate.get("cost_eur") or 0.0)
                    row["estimated_cost_eur"] = round(estimated_cost, 6)
                    row["predicted_cost_eur"] = round(estimated_cost, 6)
                    row["estimated"] = fallback_estimate
                    row["cache_decision"] = fallback_decision
                    row["forced_refresh"] = bool(fallback_decision["forced_refresh"])
                    cache_decision = fallback_decision
                    raise _ResearchNeeded()
                if planned_depth == "cached_only":
                    _apply_outcome_fields(row, None, identity_status=row.get("identity_status"), limitation=row.get("limitation"))
                rows_by_index[index] = row
                outcomes[issuer_id] = {
                    "status": row["status"],
                    "analysis_available": row["status"] == "cached",
                    "research_depth": row.get("research_depth"),
                    "source_label": row.get("source_label"),
                    "cache_match_basis": row.get("cache_match_basis"),
                    "schema_status": row.get("schema_status"),
                    "analysis_as_of": row.get("analysis_as_of"),
                    "limitation": row.get("limitation"),
                    "research_outcome": row.get("research_outcome"),
                    "publishable": row.get("publishable"),
                    "withheld": row.get("withheld"),
                    "allocation_eligible": row.get("allocation_eligible"),
                    "publication_evidence": row.get("publication_evidence"),
                    "target_depth": row.get("target_depth"),
                    "achieved_depth": row.get("achieved_depth"),
                    "coverage_status": row.get("coverage_status"),
                    "coverage_action": row.get("coverage_action"),
                    "predicted_cost_eur": row.get("predicted_cost_eur"),
                    "actual_cost_eur": row.get("actual_cost_eur"),
                    "cost_basis": row.get("cost_basis"),
                    "spend_type": row.get("spend_type"),
                    "cache_decision": row.get("cache_decision"),
                    "forced_refresh": row.get("forced_refresh"),
                    "limitation_kind": row.get("limitation_kind"),
                }
                continue
            if planned_depth in _DEPTHS:
                raise _ResearchNeeded()
        except _ResearchNeeded:
            pass
        except Exception as exc:  # per-issuer isolation for the cached path
            row.update({"status": "failed", "limitation": f"{type(exc).__name__}: {exc}"})
            row["limitation_kind"] = _execution_limitation_kind(row["limitation"])
            rows_by_index[index] = row
            outcomes[issuer_id] = {
                "status": "failed",
                "analysis_available": False,
                "research_depth": row.get("research_depth"),
                "limitation": row["limitation"],
                "limitation_kind": row["limitation_kind"],
                "predicted_cost_eur": row.get("predicted_cost_eur"),
                "actual_cost_eur": row.get("actual_cost_eur"),
                "cost_basis": row.get("cost_basis"),
                "cache_decision": row.get("cache_decision"),
            }
            continue

        # --- research path (planned quick/standard/deep, or cache disappeared) ---
        previous = previous_attempts.get(issuer_id) if isinstance(previous_attempts.get(issuer_id), dict) else {}
        if previous.get("status") == "failed" and previous.get("fingerprint") == row.get("attempt_fingerprint") and not row.get("refresh_selected"):
            row.update(
                {
                    "status": "skipped_repeat_failure",
                    "budget_status": "skipped_repeat_failure",
                    "coverage_action": "defer",
                    "limitation": previous.get("limitation") or "identical failed attempt recorded; retry requires changed inputs, cutoff or explicit refresh",
                }
            )
            _apply_outcome_fields(row, None, identity_status=row.get("identity_status"), limitation=row["limitation"])
            row["coverage_action"] = "defer"
            _mark_no_spend(row, "skipped_repeat_failure_no_spend")
            rows_by_index[index] = row
            outcomes[issuer_id] = {
                "status": row["status"],
                "analysis_available": False,
                "limitation": row["limitation"],
                "research_outcome": row["research_outcome"],
                "skipped_repeat_failure": True,
                "predicted_cost_eur": row["predicted_cost_eur"],
                "actual_cost_eur": row["actual_cost_eur"],
                "cost_basis": row["cost_basis"],
                "spend_type": row["spend_type"],
                "cache_decision": row["cache_decision"],
                "limitation_kind": row["limitation_kind"],
            }
            continue
        if offline:
            row.update({"status": "deferred_offline", "budget_status": "deferred_offline", "coverage_action": "defer", "limitation": "offline mode: planned research not executed; issuer remains explicitly unassessed for the missing/stale stages"})
            _apply_outcome_fields(row, None, identity_status=row.get("identity_status"), limitation=row["limitation"])
            row["coverage_action"] = "defer"
            _mark_no_spend(row, "offline_no_spend")
            rows_by_index[index] = row
            outcomes[issuer_id] = {
                "status": row["status"],
                "analysis_available": False,
                "research_depth": row.get("research_depth"),
                "limitation": row["limitation"],
                "research_outcome": row["research_outcome"],
                "predicted_cost_eur": row["predicted_cost_eur"],
                "actual_cost_eur": row["actual_cost_eur"],
                "cost_basis": row["cost_basis"],
                "spend_type": row["spend_type"],
                "cache_decision": row["cache_decision"],
                "limitation_kind": row["limitation_kind"],
            }
            continue
        live_jobs.append(
            {
                "index": index,
                "item": item,
                "stub": stub,
                "row": row,
                "issuer_id": issuer_id,
                "planned_depth": planned_depth,
                "effective_research_depth": effective_research_depth,
                "estimated_cost": estimated_cost,
                "cache_decision": cache_decision,
                "rate_limit_retries": 0,
                "prior_actual_cost": 0.0,
            }
        )

    # --- execute live research (serial or bounded parallel with adaptive backoff) ---
    requested_workers = workers
    initial_limit = max(1, min(workers, max(1, len(live_jobs))))
    limit = initial_limit
    pending: deque[dict] = deque(live_jobs)
    active: dict = {}
    reserved_estimates = 0.0
    cooldown_until = 0.0
    rate_limit_events = 0
    rate_limit_retries = 0
    rate_limit_reductions: list[dict] = []
    executor = ThreadPoolExecutor(max_workers=workers) if adaptive and len(live_jobs) > 1 else None

    # Memory-pressure admission state. ``limit`` above stays the rate-limit
    # ceiling; the effective admission cap is min(rate_limit, ramp, memory).
    memory_enabled = bool(live_jobs)
    ramp_ceiling = initial_limit if live_jobs else workers
    ramp_cap = min(ramp_ceiling, _MEMORY_STARTUP_CAP) if live_jobs else ramp_ceiling
    memory_cap = requested_workers
    memory_tier = "unknown"
    memory_reason: str | None = None
    memory_fraction: float | None = None
    memory_sample_latest = MemorySample()
    memory_sample_count = 0
    memory_pressure_events = 0
    memory_reductions: list[dict] = []
    memory_deferred_count = 0
    memory_next_sample_at = 0.0
    memory_last_warned_signature: tuple | None = None
    peak_effective_workers = 0
    peak_concurrent_workers = 0
    initial_effective_workers: int | None = None
    completed_since_ramp_reset = 0
    admitted_count = 0
    progress_last_signature: tuple | None = None

    def _memory_interval() -> float:
        try:
            raw = float(_MEMORY_SAMPLE_INTERVAL_SECONDS)
        except (TypeError, ValueError):
            raw = 2.0
        return max(_MEMORY_MIN_SAMPLE_INTERVAL_SECONDS, raw)

    def _effective_worker_limit() -> int:
        if not live_jobs:
            return limit
        return max(0, min(limit, ramp_cap, memory_cap))

    def _progress_admission(actual_workers: int) -> None:
        """Sparse scheduler progress: emit only when admitted/actual/effective changes."""
        nonlocal progress_last_signature
        if not memory_enabled:
            return
        signature = (admitted_count, len(live_jobs), actual_workers, _effective_worker_limit(), memory_tier)
        if signature == progress_last_signature:
            return
        progress_last_signature = signature
        with contextlib.suppress(Exception):
            _progress.info(
                f"research admission: admitted={admitted_count}/{len(live_jobs)} "
                f"actual_workers={actual_workers} effective_workers={signature[3]} "
                f"requested_workers={requested_workers} tier={memory_tier}"
            )

    def _refresh_memory(*, force: bool = False) -> MemorySample:
        nonlocal ramp_cap, memory_cap, memory_tier, memory_reason, memory_fraction
        nonlocal memory_sample_latest, memory_sample_count, memory_pressure_events
        nonlocal memory_next_sample_at, memory_last_warned_signature, peak_effective_workers
        nonlocal completed_since_ramp_reset
        if not memory_enabled:
            return memory_sample_latest
        now = time.monotonic()
        if not force and memory_sample_count and now < memory_next_sample_at:
            return memory_sample_latest
        effective_before = _effective_worker_limit()
        try:
            raw_sample = (memory_sampler() if callable(memory_sampler) else memory_sampler) if memory_sampler is not None else _probe_system_memory()
        except Exception:  # pylint: disable=broad-except
            raw_sample = None
        sample = _coerce_memory_sample(raw_sample)
        memory_sample_latest = sample
        memory_sample_count += 1
        memory_next_sample_at = now + _memory_interval()
        previous_tier = memory_tier
        tier, tier_cap, reason, fraction = _classify_memory_sample(sample, requested_workers)
        memory_tier = tier
        memory_cap = tier_cap
        memory_reason = reason
        memory_fraction = fraction
        if tier != previous_tier and tier in {"pressure", "reduced", "critical"}:
            # Reset the ramp on falling headroom: recovery must re-earn every
            # additional slot from the startup cap, never resume at a stale
            # high-water mark and burst.
            ramp_cap = min(ramp_ceiling, _MEMORY_STARTUP_CAP)
            completed_since_ramp_reset = 0
        if (
            memory_sample_count > 1
            and not force
            and tier in {"healthy", "unknown", "reduced"}
            and completed_since_ramp_reset >= ramp_cap
        ):
            # Bounded observation: each extra slot requires a terminal attempt
            # completed under safe (healthy/unknown/reduced) headroom since the
            # last ramp reset, plus this fresh safe sample. Samples alone never
            # raise the cap. The reduced tier earns only up to its half-cap
            # (``tier_cap``); pressure/critical never earn and stay serial/off.
            # Credit resets after every slot increase, so completions banked
            # in a rapid burst can earn at most one additional slot.
            increased_cap = min(ramp_ceiling, tier_cap, ramp_cap + 1)
            if increased_cap > ramp_cap:
                ramp_cap = increased_cap
                completed_since_ramp_reset = 0
        effective_after = _effective_worker_limit()
        if tier != previous_tier:
            if tier in {"pressure", "reduced", "critical"}:
                memory_pressure_events += 1
            signature = (tier, effective_after)
            recovered = tier in {"healthy", "unknown"} and previous_tier in {"pressure", "reduced", "critical"}
            # Warn only when admission is actually constrained below the request
            # (a serial run at cap 1 under "reduced" headroom is not throttled),
            # or when recovering from a tier we previously warned about.
            constrained = tier == "critical" or effective_after < requested_workers
            warn_now = (tier in {"pressure", "reduced", "critical"} and constrained) or (
                recovered and memory_last_warned_signature is not None
            )
            if signature != memory_last_warned_signature and warn_now:
                if recovered:
                    _warn_memory(
                        f"headroom recovered (tier={tier}, available={sample.effective_available_bytes} bytes via {sample.source}); "
                        f"requested_workers={requested_workers} effective_workers={effective_after}; "
                        f"admission resumes from startup cap {ramp_cap} and must re-earn additional slots"
                    )
                else:
                    _warn_memory(
                        f"{reason or tier}; tier={tier} requested_workers={requested_workers} "
                        f"effective_workers={effective_after} startup_or_ramp_cap={ramp_cap} rate_limit_limit={limit}; "
                        f"no new research beyond the effective cap; already-running work has no memory protection and may exhaust RAM"
                    )
                memory_last_warned_signature = signature
        if effective_after < effective_before:
            memory_reductions.append(
                {"from": effective_before, "to": effective_after, "tier": tier, "available_bytes": sample.effective_available_bytes}
            )
        peak_effective_workers = max(peak_effective_workers, effective_after)
        return sample

    def _auth_fully_blocked() -> bool:
        return bool(auth_blocked and auth_blocked >= _task_provider_universe(ai_client))

    def _attempt_cost(job: dict, attempt_before: float | None, outcome: dict | None, scoped_calls=None, scoped_authoritative: bool = False) -> tuple[float, str]:
        nonlocal actual_known, billed_cursor
        if scoped_authoritative or scoped_calls:
            # Parallel-safe spend: sum only this attempt's job-scoped call records, never a
            # shared client-wide delta that concurrent jobs could swap between rows. An empty
            # authoritative scope means this job truly spent nothing (never fall back shared).
            actual = sum(max(0.0, float(getattr(call, "cost_eur", 0) or 0)) for call in (scoped_calls or []))
            actual_known = True
            return actual, "actual_ai_settled"
        attempt_after = _client_spend(ai_client)
        if workers > 1:
            if attempt_before is not None and attempt_after is not None and billed_cursor is not None:
                actual = max(0.0, attempt_after - billed_cursor)
                billed_cursor = max(billed_cursor, attempt_after)
                actual_known = True
                return actual, "actual_ai_settled"
        elif attempt_before is not None and attempt_after is not None:
            actual_known = True
            return max(0.0, attempt_after - attempt_before), "actual_ai_settled"
        usage = outcome.get("ai_usage") if isinstance(outcome, dict) and isinstance(outcome.get("ai_usage"), dict) else {}
        explicit_actual = _num(outcome.get("actual_cost_eur")) if isinstance(outcome, dict) else None
        if explicit_actual is None:
            explicit_actual = _num(usage.get("estimated_cost_eur"))
        if explicit_actual is not None:
            actual_known = True
            return max(0.0, float(explicit_actual)), "actual_reported"
        return job["estimated_cost"], "estimated_fallback"

    def _job_scoped_calls(job: dict, before_ids: set[int], context_tag: str | None = None) -> list:
        """Calls made by one job: by thread-local context tag when bound, else ticker/identity scope."""
        current = list(getattr(ai_client, "calls", []) or [])
        if context_tag is not None:
            # Unique per attempt, and restricted to calls appended since this attempt's snapshot:
            # prior executions of the same issuer/row can never leak into this attempt's scope.
            return [call for call in current if getattr(call, "context_tag", None) == context_tag and id(call) not in before_ids]
        new_calls = [call for call in current if id(call) not in before_ids]
        if workers <= 1:
            return new_calls
        stub = job.get("stub") if isinstance(job.get("stub"), dict) else {}
        keys = {str(stub.get(field) or "").casefold() for field in ("ticker", "symbol", "issuer_id", "company_id")} - {""}
        return [call for call in new_calls if str(getattr(call, "ticker", "") or "").casefold() in keys]

    def _run_acquire(job: dict, budget_for_job: float) -> dict:
        attempt_before = _client_spend(ai_client)
        calls_before = len(getattr(ai_client, "calls", []) or [])
        before_call_ids = {id(call) for call in (getattr(ai_client, "calls", []) or [])}
        auth_before = _client_auth_providers(ai_client)
        _job_context_manager = None
        _context_tag = None
        _job_context = getattr(ai_client, "job_context", None)
        if callable(_job_context):
            _context_tag = f"portfolio:{job['issuer_id']}:{job['index']}:{uuid.uuid4().hex}"
            _job_context_manager = _job_context(_context_tag)
            _job_context_manager.__enter__()
        try:
            if acquire_fn is not None:
                outcome = acquire_fn(job["stub"])
            else:
                single = _acquire_analyses(
                    [job["stub"]],
                    analyses_dir=Path(analyses_dir) if analyses_dir else DEFAULT_ANALYSES_DIR,
                    cache_root=Path(cache_root) if cache_root else DEFAULT_CACHE_DIR,
                    as_of_text=as_of_text,
                    offline=False,
                    ai_client=ai_client,
                    budget_eur=budget_for_job,
                    skip_governance=skip_governance,
                    max_workers=1,
                    library=library,
                    resolve_ticker=resolve_ticker,
                    issuer_resolver=issuer_resolver,
                    # WP5: execution bypass follows the same shared cache/refresh
                    # decision the planner used for its estimate (plus explicit
                    # row tightening), never a separately re-derived rule.
                    force_refresh=bool(
                        job["cache_decision"].get("bypass_cache_on_execute")
                        or job["item"].get("needs_refresh")
                        or job["item"].get("refresh_selected")
                        or job["item"].get("cache_status") == "available_stale"
                    ),
                    research_depth=job["planned_depth"] if job["planned_depth"] in _DEPTHS else job["effective_research_depth"],
                )
                outcome = single.get(job["issuer_id"]) or {}
            _job_calls = _job_scoped_calls(job, before_call_ids, _context_tag)
            if _job_context_manager is not None:
                _job_context_manager.__exit__(None, None, None)
            return {
                "outcome": outcome, "error": None, "attempt_before": attempt_before, "calls_before": calls_before,
                "auth_before": auth_before, "job_calls": _job_calls,
                "scoped_authoritative": _context_tag is not None or (workers <= 1 and isinstance(getattr(ai_client, "calls", None), list)),
            }
        except Exception as exc:
            _job_calls = _job_scoped_calls(job, before_call_ids, _context_tag)
            if _job_context_manager is not None:
                _job_context_manager.__exit__(type(exc), exc, exc.__traceback__)
            return {
                "outcome": None, "error": exc, "attempt_before": attempt_before, "calls_before": calls_before,
                "auth_before": auth_before, "job_calls": _job_calls,
                "scoped_authoritative": _context_tag is not None or (workers <= 1 and isinstance(getattr(ai_client, "calls", None), list)),
            }

    def _defer_auth(job: dict) -> None:
        row = job["row"]
        issuer_id = job["issuer_id"]
        row.update(
            {
                "status": "deferred_auth",
                "budget_status": "deferred_auth",
                "coverage_action": "defer",
                "limitation": "paid research stopped after an authentication failure; remaining work was not attempted and no further paid calls were made",
            }
        )
        _apply_outcome_fields(row, None, identity_status=row.get("identity_status"), limitation=row["limitation"])
        row["coverage_action"] = "defer"
        _prior_actual = float(job.get("prior_actual_cost") or 0.0)
        _prior_calls = list(job.get("prior_job_calls") or [])
        if _prior_actual > 0 or _prior_calls:
            # A paid prior attempt survives terminal auth deferral with its own cost/provenance.
            row["actual_cost_eur"] = round(_prior_actual, 6)
            row["cost_basis"] = "actual_ai_settled"
            row["spend_type"] = "actual"
            row["limitation_kind"] = "auth_deferred"
            row.update(_routing_provenance(_prior_calls, routing_profile=_execution_routing_profile, routing_fingerprint=_execution_routing_fingerprint))
        else:
            _mark_no_spend(row, "auth_denied_no_spend")
        rows_by_index[job["index"]] = row
        outcomes[issuer_id] = {
            "status": row["status"],
            "analysis_available": False,
            "limitation": row["limitation"],
            "research_outcome": row["research_outcome"],
            "predicted_cost_eur": row["predicted_cost_eur"],
            "actual_cost_eur": row["actual_cost_eur"],
            "cost_basis": row["cost_basis"],
            "spend_type": row["spend_type"],
            "cache_decision": row["cache_decision"],
            "limitation_kind": row["limitation_kind"],
        }

    def _defer_budget(job: dict, accounted_spend: float) -> None:
        row = job["row"]
        issuer_id = job["issuer_id"]
        estimated = job["estimated_cost"]
        row.update(
            {
                "status": "deferred_budget",
                "budget_status": "deferred_budget",
                "coverage_action": "defer",
                "limitation": f"estimated cost EUR {estimated:.6f} does not fit the remaining EUR {max(0.0, effective_budget - accounted_spend):.6f} cap; completed work is preserved",
            }
        )
        prior_actual = float(job.get("prior_actual_cost") or 0.0)
        prior_calls = list(job.get("prior_job_calls") or [])
        _apply_outcome_fields(row, None, identity_status=row.get("identity_status"), limitation=row["limitation"])
        row["coverage_action"] = "defer"
        if prior_actual > 0 or prior_calls:
            row["actual_cost_eur"] = round(prior_actual, 6)
            row["cost_basis"] = "actual_ai_settled"
            row["spend_type"] = "actual"
            row["limitation_kind"] = "budget_deferred"
            row.update(
                _routing_provenance(
                    prior_calls,
                    routing_profile=_execution_routing_profile,
                    routing_fingerprint=_execution_routing_fingerprint,
                )
            )
        else:
            _mark_no_spend(row, "budget_denied_no_spend", "budget_deferred")
        rows_by_index[job["index"]] = row
        outcomes[issuer_id] = {
            "status": row["status"],
            "analysis_available": False,
            "research_depth": row.get("research_depth"),
            "limitation": row["limitation"],
            "research_outcome": row["research_outcome"],
            "predicted_cost_eur": row["predicted_cost_eur"],
            "actual_cost_eur": row["actual_cost_eur"],
            "cost_basis": row["cost_basis"],
            "spend_type": row["spend_type"],
            "cache_decision": row["cache_decision"],
            "limitation_kind": row["limitation_kind"],
        }

    def _defer_memory(job: dict) -> None:
        nonlocal memory_deferred_count
        row = job["row"]
        issuer_id = job["issuer_id"]
        reason = memory_reason or "critical_low_memory: effective available memory is critically low"
        row.update(
            {
                "status": "deferred_memory",
                "budget_status": "deferred_memory",
                "coverage_action": "defer",
                "limitation": (
                    f"{reason}; remaining live research deferred without starting a new issuer; "
                    f"already-running work has no memory protection and may exhaust RAM; completed and cached work is preserved"
                ),
            }
        )
        prior_actual = float(job.get("prior_actual_cost") or 0.0)
        prior_calls = list(job.get("prior_job_calls") or [])
        _apply_outcome_fields(row, None, identity_status=row.get("identity_status"), limitation=row["limitation"])
        row["coverage_action"] = "defer"
        row["limitation_kind"] = "memory_pressure"
        if prior_actual > 0 or prior_calls:
            row["actual_cost_eur"] = round(prior_actual, 6)
            row["cost_basis"] = "actual_ai_settled"
            row["spend_type"] = "actual"
            row.update(
                _routing_provenance(
                    prior_calls,
                    routing_profile=_execution_routing_profile,
                    routing_fingerprint=_execution_routing_fingerprint,
                )
            )
        else:
            row.update(
                _routing_provenance(
                    prior_calls,
                    routing_profile=_execution_routing_profile,
                    routing_fingerprint=_execution_routing_fingerprint,
                )
            )
            _mark_no_spend(row, "memory_denied_no_spend", "memory_pressure")
        memory_deferred_count += 1
        rows_by_index[job["index"]] = row
        outcomes[issuer_id] = {
            "status": row["status"],
            "analysis_available": False,
            "research_depth": row.get("research_depth"),
            "limitation": row["limitation"],
            "research_outcome": row["research_outcome"],
            "predicted_cost_eur": row["predicted_cost_eur"],
            "actual_cost_eur": row["actual_cost_eur"],
            "cost_basis": row["cost_basis"],
            "spend_type": row["spend_type"],
            "cache_decision": row["cache_decision"],
            "limitation_kind": row["limitation_kind"],
        }

    def _finalize_attempt(job: dict, result: dict) -> None:
        nonlocal spent_estimate, spent_actual, actual_known, auth_blocked, completed_since_ramp_reset
        if memory_enabled and memory_tier in {"healthy", "unknown", "reduced"}:
            # A terminal attempt completed under safe headroom earns credit
            # toward one additional concurrent slot (consumed and reset at
            # the next fresh safe periodic sample in ``_refresh_memory``).
            # Completions under pressure/critical earn nothing.
            completed_since_ramp_reset += 1
        row = job["row"]
        item = job["item"]
        issuer_id = job["issuer_id"]
        planned_depth = job["planned_depth"]
        effective_research_depth = job["effective_research_depth"]
        estimated_cost = job["estimated_cost"]
        outcome = result.get("outcome")
        error = result.get("error")
        attempt_before = result.get("attempt_before")
        calls_before = int(result.get("calls_before") or 0)
        auth_before = result.get("auth_before") or set()
        prior_actual = float(job.get("prior_actual_cost") or 0.0)
        _current_calls = result.get("job_calls")
        if _current_calls is None:
            _current_calls = (getattr(ai_client, "calls", []) or [])[calls_before:] if workers <= 1 else []
        calls = list(job.get("prior_job_calls") or []) + list(_current_calls or [])
        if error is not None:
            actual_cost, cost_basis = _attempt_cost(job, attempt_before, None, scoped_calls=_current_calls, scoped_authoritative=bool(result.get("scoped_authoritative")))
            spent_estimate += estimated_cost
            spent_actual += actual_cost
            row["actual_cost_eur"] = round(prior_actual + actual_cost, 6)
            row["cost_basis"] = cost_basis
            row["spend_type"] = "actual" if cost_basis in {"actual_ai_settled", "actual_reported"} else "estimated_fallback"
            row.update({"status": "failed", "coverage_action": "defer", "limitation": f"{type(error).__name__}: {error}; issuer is unassessed, not healthy"})
            row["limitation_kind"] = _execution_limitation_kind(row["limitation"])
            row.update(_routing_provenance(calls, routing_profile=_execution_routing_profile, routing_fingerprint=_execution_routing_fingerprint))
            auth_blocked |= _new_auth_providers(ai_client, {"limitation": row["limitation"]}, auth_before)
            attempts[issuer_id] = {
                "status": "failed",
                "fingerprint": row.get("attempt_fingerprint"),
                "limitation": row["limitation"],
                "limitation_kind": row["limitation_kind"],
                "research_outcome": "failed",
                "planned_depth": planned_depth,
                "research_depth": row.get("research_depth"),
                "actual_cost_eur": row["actual_cost_eur"],
                "predicted_cost_eur": row["predicted_cost_eur"],
                "estimated_cost_eur": row["estimated_cost_eur"],
                "cost_basis": cost_basis,
                "spend_type": row["spend_type"],
                "cache_decision": row["cache_decision"],
                "forced_refresh": bool(row["forced_refresh"]),
                "coverage_action": item.get("coverage_action"),
                "provider": row.get("provider"),
                "model": row.get("model"),
                "reasoning_effort": row.get("reasoning_effort"),
                "providers": row.get("providers"),
                "models": row.get("models"),
                "reasoning_efforts": row.get("reasoning_efforts"),
                "routing_profile": row.get("routing_profile"),
                "routing_fingerprint": row.get("routing_fingerprint"),
                "at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            }
            _apply_outcome_fields(row, None, identity_status=row.get("identity_status"), limitation=row["limitation"])
            row["coverage_action"] = "defer"
            rows_by_index[job["index"]] = row
            outcomes[issuer_id] = {
                "status": "failed",
                "analysis_available": False,
                "research_depth": row.get("research_depth"),
                "limitation": row["limitation"],
                "limitation_kind": row["limitation_kind"],
                "research_outcome": row["research_outcome"],
                "actual_cost_eur": row["actual_cost_eur"],
                "predicted_cost_eur": row["predicted_cost_eur"],
                "cost_basis": cost_basis,
                "spend_type": row["spend_type"],
                "cache_decision": row["cache_decision"],
            }
            return
        outcome = outcome if isinstance(outcome, dict) else {}
        actual_cost, cost_basis = _attempt_cost(job, attempt_before, outcome, scoped_calls=_current_calls, scoped_authoritative=bool(result.get("scoped_authoritative")))
        spent_estimate += estimated_cost
        spent_actual += actual_cost
        row["actual_cost_eur"] = round(prior_actual + actual_cost, 6)
        row["cost_basis"] = cost_basis
        row["spend_type"] = "actual" if cost_basis in {"actual_ai_settled", "actual_reported"} else "estimated_fallback"
        row["limitation_kind"] = _execution_limitation_kind(outcome.get("limitation"), outcome)
        row["budget_status"] = "executed_within_budget"
        row.update(_routing_provenance(calls, outcome, routing_profile=_execution_routing_profile, routing_fingerprint=_execution_routing_fingerprint))
        auth_blocked |= _new_auth_providers(ai_client, outcome, auth_before)
        analysis = outcome.get("analysis")
        if analysis is not None:
            analyses[issuer_id] = analysis
            status = "researched" if outcome.get("auto_analyzed") else "cached_reused"
            if outcome.get("source") == "live_analysis":
                status = "researched"
            reported_depth = _text(outcome.get("research_depth")).casefold()
            acquisition_kind = _text(outcome.get("acquisition_kind")).casefold() or None
            statements_only = (
                acquisition_kind == "statements_only"
                or _text(outcome.get("source")).casefold() in {"statements_only", "sec_statements"}
                or (isinstance(analysis, dict) and _text(analysis.get("mode")).casefold() == "statements_only")
            )
            if statements_only:
                # Deterministic statements acquisition ran no AI research; never label
                # it with the planned (e.g. deep) research depth.
                used_research_depth = None
                acquisition_kind = "statements_only"
            elif reported_depth in _DEPTHS:
                used_research_depth = reported_depth
            elif "research_depth" in outcome:
                # An explicit research_depth field (including None) is authoritative;
                # do not substitute the planned depth for it.
                used_research_depth = None
            elif status == "researched":
                # Injected acquire_fn outcomes may not report a depth; the depth actually
                # requested/passed for this issuer is the planned (or fallback) depth.
                used_research_depth = planned_depth if planned_depth in _DEPTHS else effective_research_depth
            else:
                used_research_depth = None
            row.update(
                {
                    "status": status,
                    "research_depth": used_research_depth,
                    "acquisition_kind": acquisition_kind,
                    "source_label": _source_label(outcome.get("source")),
                    "cache_match_basis": outcome.get("cache_match_basis") or row.get("cache_match_basis"),
                    "schema_status": outcome.get("schema_status") or row.get("schema_status"),
                    "analysis_as_of": outcome.get("analysis_as_of") or _date_text(analysis.get("as_of")) if isinstance(analysis, dict) else row.get("analysis_as_of"),
                    "limitation": outcome.get("limitation"),
                }
            )
            derived = _apply_outcome_fields(
                row,
                analysis,
                acquisition_kind=acquisition_kind,
                limitation=outcome.get("limitation"),
                identity_status=row.get("identity_status"),
            )
            _apply_coverage_fields(row, item, analysis, derived)
            if row.get("coverage_status") == "target_met":
                row["coverage_action"] = "reuse"
            elif row.get("coverage_action") == "reuse":
                row["coverage_action"] = "upgrade"
            attempts.pop(issuer_id, None)
            completed[issuer_id] = {
                "status": status,
                "artifact_ref": _source_label(outcome.get("source")) or row.get("source_label"),
                "achieved_depth": row.get("achieved_depth"),
                "target_depth": row.get("target_depth"),
                "planned_depth": planned_depth,
                "research_depth": row.get("research_depth"),
                "acquisition_kind": row.get("acquisition_kind"),
                "source_label": row["source_label"],
                "cache_match_basis": row["cache_match_basis"],
                "schema_status": row["schema_status"],
                "analysis_as_of": row["analysis_as_of"],
                "actual_cost_eur": row.get("actual_cost_eur"),
                "predicted_cost_eur": row.get("predicted_cost_eur"),
                "estimated_cost_eur": row.get("estimated_cost_eur"),
                "cost_basis": row.get("cost_basis"),
                "spend_type": row.get("spend_type"),
                "limitation_kind": row.get("limitation_kind"),
                "cache_decision": row.get("cache_decision"),
                "forced_refresh": bool(row.get("forced_refresh")),
                "coverage_action": item.get("coverage_action"),
                "provider": row.get("provider"),
                "model": row.get("model"),
                "reasoning_effort": row.get("reasoning_effort"),
                "providers": row.get("providers"),
                "models": row.get("models"),
                "reasoning_efforts": row.get("reasoning_efforts"),
                "routing_profile": row.get("routing_profile"),
                "routing_fingerprint": row.get("routing_fingerprint"),
            }
        else:
            row.update(
                {
                    "status": "failed",
                    "research_depth": planned_depth if planned_depth in _DEPTHS else effective_research_depth,
                    "coverage_action": "defer",
                    "limitation": outcome.get("limitation") if isinstance(outcome, dict) else "acquisition returned no analysis",
                    "cache_match_basis": (outcome.get("cache_match_basis") if isinstance(outcome, dict) else None) or row.get("cache_match_basis"),
                    "schema_status": (outcome.get("schema_status") if isinstance(outcome, dict) else None) or row.get("schema_status"),
                }
            )
            row["limitation_kind"] = _execution_limitation_kind(row["limitation"], outcome if isinstance(outcome, dict) else None)
            _apply_outcome_fields(row, None, identity_status=row.get("identity_status"), limitation=row["limitation"])
            row["coverage_action"] = "defer"
            attempts[issuer_id] = {
                "status": "failed",
                "fingerprint": row.get("attempt_fingerprint"),
                "limitation": row["limitation"],
                "limitation_kind": row["limitation_kind"],
                "research_outcome": row.get("research_outcome") or "failed",
                "planned_depth": planned_depth,
                "research_depth": row.get("research_depth"),
                "actual_cost_eur": row.get("actual_cost_eur"),
                "predicted_cost_eur": row.get("predicted_cost_eur"),
                "estimated_cost_eur": row.get("estimated_cost_eur"),
                "cost_basis": row.get("cost_basis"),
                "spend_type": row.get("spend_type"),
                "cache_decision": row.get("cache_decision"),
                "forced_refresh": bool(row.get("forced_refresh")),
                "coverage_action": item.get("coverage_action"),
                "provider": row.get("provider"),
                "model": row.get("model"),
                "reasoning_effort": row.get("reasoning_effort"),
                "providers": row.get("providers"),
                "models": row.get("models"),
                "reasoning_efforts": row.get("reasoning_efforts"),
                "routing_profile": row.get("routing_profile"),
                "routing_fingerprint": row.get("routing_fingerprint"),
                "at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            }
        rows_by_index[job["index"]] = row
        outcomes[issuer_id] = {
            "status": row["status"],
            "analysis_available": analysis is not None,
            "research_depth": row.get("research_depth"),
            "acquisition_kind": row.get("acquisition_kind"),
            "source_label": row.get("source_label"),
            "cache_match_basis": row.get("cache_match_basis"),
            "schema_status": row.get("schema_status"),
            "analysis_as_of": row.get("analysis_as_of"),
            "limitation": row.get("limitation"),
            "research_outcome": row.get("research_outcome"),
            "publishable": row.get("publishable"),
            "withheld": row.get("withheld"),
            "allocation_eligible": row.get("allocation_eligible"),
            "publication_status": row.get("publication_status"),
            "publication_reason": row.get("publication_reason"),
            "publication_evidence": row.get("publication_evidence"),
            "actual_cost_eur": row.get("actual_cost_eur"),
            "predicted_cost_eur": row.get("predicted_cost_eur"),
            "estimated_cost_eur": row.get("estimated_cost_eur"),
            "cost_basis": row.get("cost_basis"),
            "spend_type": row.get("spend_type"),
            "limitation_kind": row.get("limitation_kind"),
            "cache_decision": row.get("cache_decision"),
            "forced_refresh": row.get("forced_refresh"),
            "target_depth": row.get("target_depth"),
            "achieved_depth": row.get("achieved_depth"),
            "coverage_status": row.get("coverage_status"),
            "coverage_action": row.get("coverage_action"),
        }

    def _handle_completed(job: dict, result: dict) -> None:
        nonlocal limit, cooldown_until, rate_limit_events, rate_limit_retries, spent_actual
        outcome = result.get("outcome")
        error = result.get("error")
        rate_limited = _is_rate_limit_exception(error) or (error is None and _is_rate_limit_outcome(outcome))
        if adaptive and rate_limited and job["rate_limit_retries"] < _RATE_LIMIT_MAX_RETRIES:
            actual_cost, cost_basis = _attempt_cost(
                job, result.get("attempt_before"), outcome if error is None else None,
                scoped_calls=result.get("job_calls"), scoped_authoritative=bool(result.get("scoped_authoritative")),
            )
            if cost_basis in {"actual_ai_settled", "actual_reported"} and actual_cost > 0:
                job["prior_actual_cost"] = float(job.get("prior_actual_cost") or 0.0) + actual_cost
                spent_actual += actual_cost
            # Accumulate this attempt's scoped calls so retry provenance/cost stays issuer-complete.
            job["prior_job_calls"] = list(job.get("prior_job_calls") or []) + list(result.get("job_calls") or [])
            job["rate_limit_retries"] += 1
            rate_limit_events += 1
            rate_limit_retries += 1
            previous_limit = limit
            if limit > 1:
                limit = max(1, (limit + 1) // 2)
                if limit < previous_limit:
                    rate_limit_reductions.append({"from": previous_limit, "to": limit, "issuer_id": job["issuer_id"]})
            delay = _rate_limit_retry_delay(error, outcome if error is None else None, job["rate_limit_retries"])
            cooldown_until = max(cooldown_until, time.monotonic() + delay)
            pending.appendleft(job)
            return
        _finalize_attempt(job, result)

    try:
        if memory_enabled:
            _refresh_memory(force=True)
            initial_effective_workers = _effective_worker_limit()
        while pending or active:
            _refresh_memory()
            if _auth_fully_blocked() and pending:
                while pending:
                    _defer_auth(pending.popleft())
            if not pending and not active:
                break
            if memory_enabled and memory_tier == "critical" and pending and not active:
                # Nothing running: take one fresh sample and, if still
                # critical, defer rather than wait forever or launch one
                # dangerously. Already-running work was left to finish on its
                # own; that is not memory protection for it.
                _refresh_memory(force=True)
                if memory_tier == "critical":
                    while pending:
                        _defer_memory(pending.popleft())
                    break
            while pending and not _auth_fully_blocked() and len(active) < _effective_worker_limit() and time.monotonic() >= cooldown_until:
                if executor is None and memory_enabled:
                    # Serial path: a fresh pre-launch check for every issuer.
                    _refresh_memory(force=True)
                    if memory_tier == "critical":
                        break
                job = pending.popleft()
                accounted_spend = spent_actual if actual_known else spent_estimate
                if accounted_spend + reserved_estimates + job["estimated_cost"] > effective_budget + 1e-9:
                    _defer_budget(job, accounted_spend)
                    continue
                budget_for_job = max(0.0, effective_budget - accounted_spend - reserved_estimates)
                reserved_estimates += job["estimated_cost"]
                if executor is not None:
                    future = executor.submit(_run_acquire, job, budget_for_job)
                    active[future] = job
                    admitted_count += 1
                    peak_concurrent_workers = max(peak_concurrent_workers, len(active))
                    _progress_admission(len(active))
                else:
                    admitted_count += 1
                    peak_concurrent_workers = max(peak_concurrent_workers, 1)
                    peak_effective_workers = max(peak_effective_workers, _effective_worker_limit())
                    _progress_admission(1)
                    result = _run_acquire(job, budget_for_job)
                    reserved_estimates -= job["estimated_cost"]
                    _handle_completed(job, result)
                peak_effective_workers = max(peak_effective_workers, _effective_worker_limit())
                if not pending and not active:
                    break
            if executor is None and memory_enabled and memory_tier == "critical" and pending and not active:
                while pending:
                    _defer_memory(pending.popleft())
                break
            if active:
                # Bounded wait so memory is sampled periodically while futures
                # are running, instead of waiting indefinitely for the next
                # completion; sampling alone does not raise admission.
                timeout = _memory_interval() if memory_enabled else None
                if pending and cooldown_until > time.monotonic():
                    cooldown_remaining = max(0.0, cooldown_until - time.monotonic())
                    timeout = cooldown_remaining if timeout is None else min(timeout, cooldown_remaining)
                done, _ = wait(list(active.keys()), timeout=timeout, return_when=FIRST_COMPLETED)
                for future in done:
                    job = active.pop(future)
                    try:
                        result = future.result()
                    except Exception as exc:  # defensive: worker boundary should not raise
                        result = {"outcome": None, "error": exc, "attempt_before": None, "calls_before": 0, "auth_before": set()}
                    reserved_estimates -= job["estimated_cost"]
                    _handle_completed(job, result)
                _progress_admission(len(active))
                continue
            if pending:
                remaining_delay = cooldown_until - time.monotonic()
                if remaining_delay > 0:
                    sleep_slice = min(remaining_delay, _RATE_LIMIT_BACKOFF_MAX_SECONDS)
                    if memory_enabled:
                        sleep_slice = min(sleep_slice, _memory_interval())
                    time.sleep(max(0.0, sleep_slice))
                elif memory_enabled and memory_tier == "critical" and _effective_worker_limit() <= 0:
                    while pending:
                        _defer_memory(pending.popleft())
                    break
    finally:
        if executor is not None:
            executor.shutdown(wait=True)

    rows = [rows_by_index[index] for index in range(len(items))]

    counts: dict[str, int] = {}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    remaining = [
        row["issuer_id"]
        for row in rows
        if str(row.get("status") or "").startswith("deferred")
        or row.get("status") in {"failed", "blocked_identity", "skipped_repeat_failure"}
    ]
    triage = [row["issuer_id"] for row in rows if row.get("triage_required") and row.get("research_outcome") not in {"allocation_eligible"}]
    if counts.get("deferred_auth"):
        overall_status = "partial"
    elif counts.get("deferred_memory"):
        overall_status = "partial"
    elif counts.get("deferred_budget"):
        overall_status = "budget_exhausted"
    elif counts.get("failed") or any(str(row.get("status") or "").startswith("deferred") for row in rows):
        overall_status = "partial"
    else:
        overall_status = "complete"
    stop_reason = "complete"
    if counts.get("deferred_auth"):
        stop_reason = "authentication_failure"
    elif counts.get("deferred_memory"):
        # Low memory outranks budget at the top level: when critical admission
        # deferred the remaining work, hiding it behind budget_exhausted would
        # misstate why execution stopped.
        stop_reason = "low_memory"
    elif counts.get("deferred_budget"):
        stop_reason = "budget_cap"
    elif counts.get("skipped_repeat_failure"):
        stop_reason = "unchanged_failed_attempts_skipped"
    elif counts.get("failed"):
        stop_reason = "issuer_failures_or_blockers"
    elif any(str(row.get("status") or "").startswith("deferred") for row in rows):
        stop_reason = "deferred_by_mode_or_policy"
    elif triage:
        stop_reason = "triage_or_targeted_evidence_required"
    queue_out = _resume_queue(plan.get("queue")) or _resume_queue(resume_state)
    plan_summary = plan.get("summary") if isinstance(plan.get("summary"), dict) else {}
    queue_sequence = max(_resume_state_meta(resume_state)["queue_sequence"], int(_num(plan_summary.get("queue_sequence")) or 0))
    for row in rows:
        issuer_key = _text(row.get("issuer_id"))
        target_depth = row.get("target_depth")
        achieved_depth = row.get("achieved_depth")
        target_met = (not target_depth) or (depth_rank(achieved_depth) >= depth_rank(target_depth))
        succeeded = row.get("status") in {"cached", "researched", "cached_reused"}
        if succeeded and target_met:
            queue_out.pop(issuer_key, None)
            continue
        needs_queue = bool(
            not succeeded
            or not target_met
            or str(row.get("status") or "").startswith("deferred")
            or row.get("status") in {"failed", "blocked_identity", "skipped_repeat_failure"}
        )
        if needs_queue:
            entry = queue_out.get(issuer_key)
            if entry is None:
                queue_sequence += 1
                entry = {
                    "first_deferred_seq": queue_sequence,
                    "first_deferred_at": as_of_text,
                    "deferral_count": 1,
                    "last_deferred_at": as_of_text,
                    "reason": row.get("status") if not succeeded else "target_unmet",
                    "target_depth": target_depth,
                    "achieved_depth": achieved_depth,
                }
            else:
                entry["last_deferred_at"] = as_of_text
                entry["reason"] = row.get("status") if not succeeded else "target_unmet"
                entry["target_depth"] = target_depth
                entry["achieved_depth"] = achieved_depth
            queue_out[issuer_key] = entry
            row["queue_since"] = entry.get("first_deferred_at")
            row["first_deferred_seq"] = entry.get("first_deferred_seq")
            row["deferral_count"] = entry.get("deferral_count")
    executed_issuer_ids = {_text(row.get("issuer_id")) for row in rows}
    queue_out = {key: value for key, value in queue_out.items() if key in executed_issuer_ids}
    resume_out = {
        "schema": RESUME_SCHEMA,
        "completed": completed,
        "attempts": attempts,
        "queue": queue_out,
        "queue_sequence": queue_sequence,
        "signal_scan_cursor": _resume_state_meta(resume_state)["signal_scan_cursor"],
    }
    if state_path:
        save_research_state(resume_out, state_path)
    actual_spent_value = round(spent_actual, 6) if actual_known else None
    # WP5 spend accounting: predicted vs actual by role/depth, cache use, skipped
    # calls and budget/provider denials — never collapsed into one spend number.
    by_role: dict[str, dict] = {}
    for row in rows:
        role = _text(row.get("research_depth")) if _text(row.get("research_depth")) in _DEPTHS else (
            _text(row.get("planned_depth")) if _text(row.get("planned_depth")) in _DEPTHS else (_text(row.get("acquisition_kind")) or "cached")
        )
        bucket = by_role.setdefault(
            role,
            {"issuers": 0, "predicted_cost_eur": 0.0, "actual_cost_eur": 0.0, "researched": 0, "failed": 0, "deferred_budget": 0, "deferred_memory": 0, "cache_hits": 0, "provider_quota": 0},
        )
        bucket["issuers"] += 1
        bucket["predicted_cost_eur"] = round(bucket["predicted_cost_eur"] + float(_num(row.get("predicted_cost_eur")) or 0.0), 6)
        bucket["actual_cost_eur"] = round(bucket["actual_cost_eur"] + float(_num(row.get("actual_cost_eur")) or 0.0), 6)
        if row.get("status") in {"researched", "cached_reused"}:
            bucket["researched"] += 1
        if row.get("status") == "failed":
            bucket["failed"] += 1
        if row.get("status") == "deferred_budget":
            bucket["deferred_budget"] += 1
        if row.get("status") == "deferred_memory":
            bucket["deferred_memory"] += 1
        if row.get("cost_basis") == "cache_hit_no_spend":
            bucket["cache_hits"] += 1
        if row.get("limitation_kind") == "provider_quota":
            bucket["provider_quota"] += 1
    provider_usage_by_role = {}
    try:
        client_usage = ai_client.usage_summary() if ai_client is not None and hasattr(ai_client, "usage_summary") else None
        if isinstance(client_usage, dict) and isinstance(client_usage.get("by_role"), dict):
            provider_usage_by_role = client_usage["by_role"]
    except Exception:
        provider_usage_by_role = {}
    final_effective_workers = _effective_worker_limit() if live_jobs else initial_limit
    if initial_effective_workers is None:
        initial_effective_workers = initial_limit
    latest_critical_bytes, latest_pressure_bytes = _memory_thresholds(memory_sample_latest)
    memory_report = {
        **memory_sample_latest.to_dict(),
        "tier": memory_tier,
        "available_fraction": round(memory_fraction, 6) if memory_fraction is not None else None,
        "sample_count": memory_sample_count,
        "sample_interval_seconds": _memory_interval(),
        "startup_cap": _MEMORY_STARTUP_CAP,
        "ramp_cap": ramp_cap,
        "completed_since_ramp_reset": completed_since_ramp_reset,
        "admitted_issuers": admitted_count,
        "total_live_issuers": len(live_jobs),
        "memory_cap": memory_cap,
        "pressure_events": memory_pressure_events,
        "reductions": memory_reductions,
        "deferred": counts.get("deferred_memory", 0),
        "reason": memory_reason,
        "critical_fraction": _MEMORY_CRITICAL_FRACTION,
        "critical_bytes": latest_critical_bytes,
        "critical_bytes_default": _MEMORY_CRITICAL_BYTES,
        "pressure_fraction": _MEMORY_PRESSURE_FRACTION,
        "pressure_bytes": latest_pressure_bytes,
        "pressure_bytes_default": _MEMORY_PRESSURE_BYTES,
        "comfortable_fraction": _MEMORY_COMFORTABLE_FRACTION,
        "inflight_cancellable": False,
        "inflight_protected": False,
        "guarantee": _MEMORY_NO_INFLIGHT_GUARANTEE,
    }
    return {
        "schema": EXECUTION_SCHEMA,
        "version": 1,
        "status": overall_status,
        "stop_reason": stop_reason,
        "offline": bool(offline),
        "as_of": as_of_text,
        "budget_eur": round(effective_budget, 6),
        "estimated_spent_eur": round(spent_estimate, 6),
        "predicted_spent_eur": round(spent_estimate, 6),
        "actual_spent_eur": actual_spent_value,
        "actual_spent_complete": bool(actual_known),
        "remaining_budget_eur": round(max(0.0, effective_budget - (spent_actual if actual_known else spent_estimate)), 6),
        "parallelization": {
            "requested_workers": requested_workers,
            "effective_workers": final_effective_workers,
            "adaptive": adaptive,
            "initial_workers": initial_effective_workers,
            "final_workers": final_effective_workers,
            "startup_workers": ramp_cap if not live_jobs else min(ramp_ceiling, _MEMORY_STARTUP_CAP),
            "peak_effective_workers": peak_effective_workers,
            "peak_concurrent_workers": peak_concurrent_workers,
            "actual_workers": peak_concurrent_workers,
            "admitted_issuers": admitted_count,
            "total_live_issuers": len(live_jobs),
            "rate_limit_limit": limit,
            "rate_limit_events": rate_limit_events,
            "rate_limit_retries": rate_limit_retries,
            "rate_limit_reductions": rate_limit_reductions,
            "memory_deferred": counts.get("deferred_memory", 0),
            "memory_pressure_events": memory_pressure_events,
            "low_memory_reason": memory_reason,
            "memory": memory_report,
        },
        "summary": {
            "issuers": len(rows),
            "attempted": len(rows),
            "executed_attempts": sum(
                1
                for row in rows
                if row.get("cost_basis") in {"actual_ai_settled", "actual_reported", "estimated_fallback"}
                and row.get("status") in {"researched", "cached_reused", "failed"}
            ),
            "succeeded": sum(1 for row in rows if row["status"] in {"cached", "researched", "cached_reused", "skipped_completed"}),
            "failed": counts.get("failed", 0),
            "blocked_identity": counts.get("blocked_identity", 0),
            "cached": counts.get("cached", 0) + counts.get("cached_reused", 0),
            "researched": counts.get("researched", 0),
            "deferred_offline": counts.get("deferred_offline", 0),
            "deferred_budget": counts.get("deferred_budget", 0),
            "deferred_cached_only": counts.get("deferred_cached_only", 0),
            "deferred_auth": counts.get("deferred_auth", 0),
            "deferred_memory": counts.get("deferred_memory", 0),
            "skipped_completed": counts.get("skipped_completed", 0),
            "skipped_repeat_failure": counts.get("skipped_repeat_failure", 0),
            "research_complete": sum(1 for row in rows if row.get("research_complete") is True),
            "target_met": sum(
                1
                for row in rows
                if row.get("target_depth")
                and depth_rank(row.get("achieved_depth")) >= depth_rank(row.get("target_depth"))
            ),
            "quick_baseline_achieved": sum(1 for row in rows if row.get("achieved_depth")),
            "coverage_status_counts": {status: sum(1 for row in rows if row.get("coverage_status") == status) for status in sorted({row.get("coverage_status") for row in rows if row.get("coverage_status")})},
            "coverage_action_counts": {action: sum(1 for row in rows if row.get("coverage_action") == action) for action in sorted({row.get("coverage_action") for row in rows if row.get("coverage_action")})},
            "queue_count": len(queue_out),
            "requires_targeted_evidence": len(triage),
            "by_status": counts,
            "by_research_outcome": {key: sum(1 for row in rows if row.get("research_outcome") == key) for key in sorted({row.get("research_outcome") for row in rows if row.get("research_outcome")})},
            "predicted_spent_eur": round(spent_estimate, 6),
            "by_cost_basis": {key: sum(1 for row in rows if row.get("cost_basis") == key) for key in sorted({row.get("cost_basis") for row in rows if row.get("cost_basis")})},
            "by_cache_decision": {
                key: sum(1 for row in rows if (row.get("cache_decision") or {}).get("action") == key)
                for key in sorted({(row.get("cache_decision") or {}).get("action") for row in rows if (row.get("cache_decision") or {}).get("action")})
            },
            "by_limitation_kind": {key: sum(1 for row in rows if row.get("limitation_kind") == key) for key in sorted({row.get("limitation_kind") for row in rows if row.get("limitation_kind")})},
            "no_spend": {
                "cache_hits": sum(1 for row in rows if row.get("cost_basis") == "cache_hit_no_spend"),
                "budget_denied": sum(1 for row in rows if row.get("cost_basis") == "budget_denied_no_spend"),
                "offline": sum(1 for row in rows if row.get("cost_basis") == "offline_no_spend"),
                "auth_denied": sum(1 for row in rows if row.get("cost_basis") == "auth_denied_no_spend"),
                "memory_denied": sum(1 for row in rows if row.get("cost_basis") == "memory_denied_no_spend"),
                "skipped_repeat_failure": sum(1 for row in rows if row.get("cost_basis") == "skipped_repeat_failure_no_spend"),
                "blocked_identity": sum(1 for row in rows if row.get("cost_basis") == "blocked_before_research_no_spend"),
                "cached_only": sum(1 for row in rows if row.get("cost_basis") == "cached_only_no_spend"),
                "provider_quota_zero_spend": sum(1 for row in rows if row.get("limitation_kind") == "provider_quota" and float(_num(row.get("actual_cost_eur")) or 0.0) == 0.0),
            },
            "by_role": by_role,
            "provider_usage_by_role": provider_usage_by_role,
            "value_metrics": {
                "researched": counts.get("researched", 0),
                "target_met": sum(1 for row in rows if row.get("target_depth") and depth_rank(row.get("achieved_depth")) >= depth_rank(row.get("target_depth"))),
                "actual_spent_eur": actual_spent_value,
                "researched_per_actual_eur": round(counts.get("researched", 0) / spent_actual, 6) if actual_known and spent_actual > 0 else None,
            },
        },
        "issuers": rows,
        "remaining_priorities": remaining,
        "triage_priorities": triage,
        "outcomes": outcomes,
        "analyses": analyses,
        "resume_state": resume_out,
        "resume_token": resume_out,
    }

base_total_and_currency = _base_total_and_currency
normalise_unique_issuers = _normalise_unique_issuers


class _ResearchNeeded(Exception):
    """Internal control flow: this issuer needs the live-research path."""


__all__ = [
    "DEFAULT_MODEL",
    "DEFAULT_STALE_AFTER_DAYS",
    "EXECUTION_SCHEMA",
    "PLAN_SCHEMA",
    "RESUME_SCHEMA",
    "base_total_and_currency",
    "build_research_plan",
    "execute_research_plan",
    "load_research_state",
    "normalise_unique_issuers",
    "save_research_state",
]
