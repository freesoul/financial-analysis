"""Selective-refresh status helpers for company-research roles.

Precise scope and limitations (conservative final design):

* Every run — first routine run, deep review, and legacy callers with no depth — sends the
  existing *full* prompts for all seven roles. There are no narrowed prompts: news filtering
  cannot prove omitted reports irrelevant, and a narrowed synthesis prompt would drop direct
  evidence coverage and could invite claims beyond the upstream outputs. Selective skipping
  is therefore deferred until a mechanism can prove exact role evidence/context equality.
* The only reuse is the existing validated AI result cache inside
  ``OpenAIClient.chat_json``, whose key binds provider/model/effort + system/user prompt +
  as-of cutoff. A hit therefore proves the exact same role evidence/context was seen before
  under the same effective route and cutoff; anything else is a fresh full evaluation.
  Business-model/guidance requirements are unchanged (they evaluate every run, subject only
  to that exact cache).
* ``--no-ai-cache`` / ``--refresh`` set ``client.use_result_cache=False``; nothing here reads
  or bypasses the cache, so that opt-out is honoured end to end.
* Routine news and synthesis conclusions are written only after validation and only when
  they carry a material cited claim. Raw HTTP caching/replay is unchanged.
* Consequently there is **no** call reduction when unrelated evidence changes (the full
  prompt hash changes and every role re-evaluates). This module only records *which* outcome
  happened per selective role so operators can distinguish exact-cache reuse from fresh work.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from ..ai.provider import resolve_ai_task_config

SELECTIVE_ROLES = ("news_and_conditions", "synthesis")
ROUTINE_DEPTHS = frozenset({"quick", "standard"})


def normalize_depth(research_depth: str | None) -> str | None:
    """Normalize a research-depth label; ``None`` when unset/empty."""
    normalized = str(research_depth or "").strip().lower()
    return normalized or None


def is_routine_refresh(research_depth: str | None) -> bool:
    """True for routine depths (quick/standard); deep/unknown/None are recorded as full."""
    return normalize_depth(research_depth) in ROUTINE_DEPTHS


def normalize_as_of(value: Any) -> str:
    """Normalize an as-of value (datetime/date/ISO string) to a comparable string; ``""`` if unset."""
    if value is None:
        return ""
    text = value.isoformat() if isinstance(value, (datetime, date)) else str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    return text


def effective_route(ai_client: Any, role: str) -> dict[str, Any]:
    """Effective provider/model/reasoning for ``role`` on this client (status provenance only).

    Uses the canonical task-route resolver that ``company/ai.py`` itself uses, so a routed
    override is reported faithfully. Test stubs with unpriced fake models (or no routing
    attributes) fall back to their raw attributes instead of raising.
    """
    raw = {
        "provider": getattr(ai_client, "provider", None),
        "model": getattr(ai_client, "model", None),
        "reasoning_effort": getattr(ai_client, "reasoning_effort", None),
    }
    if ai_client is None or not raw["provider"] or not raw["model"]:
        return raw
    try:
        resolved = resolve_ai_task_config(
            role,
            str(raw["provider"]),
            str(raw["model"]),
            baseline_reasoning_effort=raw["reasoning_effort"],
        )
    except Exception:  # pylint: disable=broad-exception-caught
        return raw
    return {
        "provider": resolved.provider,
        "model": resolved.model,
        "reasoning_effort": resolved.reasoning_effort,
    }


def payload_unresolved(payload: Any) -> bool:
    """True when a role payload carries no material (non-unknown, evidence-cited) claim."""
    if not isinstance(payload, dict):
        return True
    for key in ("claims", "driver_hypotheses"):
        items = payload.get(key)
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            statement = item.get("statement") or item.get("mechanism")
            if not isinstance(statement, str) or not statement.strip():
                continue
            if item.get("category") in (None, "unknown"):
                continue
            evidence_ids = item.get("evidence_ids")
            if isinstance(evidence_ids, list) and evidence_ids:
                return False
    return True


def cache_reuse_allowed(ai_client: Any) -> bool:
    """Mirror the client's result-cache opt-out (``--no-ai-cache`` sets it False)."""
    return bool(getattr(ai_client, "use_result_cache", True))


__all__ = [
    "ROUTINE_DEPTHS",
    "SELECTIVE_ROLES",
    "cache_reuse_allowed",
    "effective_route",
    "is_routine_refresh",
    "normalize_as_of",
    "normalize_depth",
    "payload_unresolved",
]
