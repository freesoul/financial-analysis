"""Offline AI cost reconstruction from stored provider responses (Milestone 7.3.5, Work Package N).

Recomputes standard vs cached-aware cost for a directory of stored chat-completion response bodies. Pure,
offline, no billable inference — the primary before/after baseline tool.

Pricing follows stored provenance: each body is priced at the model recorded in its own response payload.
An explicit ``model`` must match every stored provenance (unknown or mixed provenance is refused) so a
cache recorded under one provider/model is never silently repriced at another's rates. Pass
``simulate=True`` with an explicit ``model`` to deliberately reprice every body at that model instead.
"""

from __future__ import annotations

import json
from pathlib import Path

from .pricing import DEFAULT_EUR_PER_USD, compute_cost_usd


def _iter_chat_bodies(cache_root: Path):
    for path in cache_root.rglob("*.body"):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError):
            continue
        if isinstance(payload, dict) and "choices" in payload and "usage" in payload:
            yield payload


def reconstruct(cache_root: Path, model: str | None = None, *, simulate: bool = False) -> dict:
    """Recompute cost totals for stored responses at standard vs cached-aware pricing.

    Without ``simulate``, every body must carry a priced ``model`` provenance; when ``model`` is given it
    must equal each body's provenance. ``simulate=True`` reprices all bodies at the explicit ``model``.
    """
    if simulate and (model is None or str(model).strip() == ""):
        raise ValueError("simulated repricing requires an explicit model")
    calls = input_tokens = output_tokens = cached_tokens = cache_write_tokens = reasoning_tokens = 0
    cost_standard = cost_cached_aware = 0.0
    provenance_models: dict[str, int] = {}
    for payload in _iter_chat_bodies(Path(cache_root)):
        provenance = payload.get("model")
        provenance = str(provenance).strip() if provenance is not None and str(provenance).strip() != "" else None
        usage = payload.get("usage") or {}
        prompt = int(usage.get("prompt_tokens", 0) or 0)
        completion = int(usage.get("completion_tokens", 0) or 0)
        prompt_details = usage.get("prompt_tokens_details") or {}
        completion_details = usage.get("completion_tokens_details") or {}
        cached = int(prompt_details.get("cached_tokens", 0) or usage.get("cached_tokens", 0) or 0)
        if simulate:
            effective_model = str(model)
        else:
            if provenance is None:
                raise ValueError(
                    "stored response has no model provenance; refusing to reprice silently "
                    "(pass simulate=True with an explicit model to reprice deliberately)"
                )
            if model is not None and provenance != str(model).strip():
                raise ValueError(
                    f"stored response model {provenance!r} does not match requested model {str(model).strip()!r}; "
                    "refusing silent repricing (pass simulate=True to reprice deliberately)"
                )
            effective_model = provenance
        provenance_key = provenance or "unknown"
        provenance_models[provenance_key] = provenance_models.get(provenance_key, 0) + 1
        calls += 1
        input_tokens += prompt
        output_tokens += completion
        cached_tokens += cached
        cache_write_tokens += int(prompt_details.get("cache_write_tokens", 0) or 0)
        reasoning_tokens += int(completion_details.get("reasoning_tokens", 0) or 0)
        cost_standard += compute_cost_usd(effective_model, input_tokens=prompt, output_tokens=completion)
        cost_cached_aware += compute_cost_usd(effective_model, input_tokens=prompt, cached_input_tokens=cached, output_tokens=completion)
    if simulate:
        report_model = str(model)
    elif model is not None:
        report_model = str(model).strip()
    elif len(provenance_models) == 1:
        report_model = next(iter(provenance_models))
    elif calls:
        report_model = "mixed"
    else:
        report_model = None
    return {
        "mode": "reconstruct",
        "cache_root": str(cache_root),
        "model": report_model,
        "repricing": "simulated" if simulate else "provenance",
        "models": dict(sorted(provenance_models.items())),
        "calls": calls,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cached_input_tokens": cached_tokens,
        "cache_write_tokens": cache_write_tokens,
        "reasoning_tokens": reasoning_tokens,
        "cached_input_share": round(cached_tokens / input_tokens, 4) if input_tokens else 0.0,
        "cost_standard_usd": round(cost_standard, 6),
        "cost_cached_aware_usd": round(cost_cached_aware, 6),
        "cost_standard_eur": round(cost_standard * DEFAULT_EUR_PER_USD, 6),
        "cost_cached_aware_eur": round(cost_cached_aware * DEFAULT_EUR_PER_USD, 6),
    }


__all__ = ["reconstruct"]
