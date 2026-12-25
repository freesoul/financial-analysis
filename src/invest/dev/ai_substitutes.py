"""Deterministic offline AI substitutes for hermetic development and testing (Milestone 7.3.5).

Two distinct modes, kept explicit so a fixture can never be mistaken for proof of live AI quality:

1. ``StrictReplayAI`` — strict replay of RECORDED responses keyed by the exact request (role, system, user).
   Any request that is not in the recorded set raises ``OfflineViolation`` (an unexpected live call must fail
   explicitly). Use to prove prompt construction / evidence selection / downstream integration against a
   fixed recording — never to claim a changed prompt preserves quality.

2. ``ScriptedAI`` — explicit fixture injection for testing downstream production logic against previously
   recorded or synthetic responses, including failure modes (malformed, refusal, timeout, quota, auth).
   This does NOT exercise the real model and must never be presented as a quality evaluation.
"""

from __future__ import annotations

from typing import Any

from ..data.http import OfflineViolation
from ..errors import AuthenticationError, ProviderError


class _BudgetLikeError(Exception):
    """Fallback budget error if the real BudgetExceededError is unavailable."""


def _budget_error(message: str) -> Exception:
    try:
        from ..company.ai import BudgetExceededError  # local import to avoid a cycle

        return BudgetExceededError(message)
    except Exception:  # pragma: no cover - defensive
        return _BudgetLikeError(message)


def _default_payload(role: str) -> dict:
    """A minimal citation-shaped payload for injection tests (NOT a real model answer)."""
    return {
        "role": role,
        "claims": [],
        "key_findings": [f"{role}: injected fixture finding"],
        "unknowns": [],
        "driver_hypotheses": [],
    }


class ScriptedAI:
    """Recorded/simulated AI substitute with configurable failure modes (no network)."""

    MODES = ("ok", "malformed", "refusal", "timeout", "quota", "auth")

    def __init__(self, responses: dict[str, Any] | None = None, *, mode: str = "ok", budget_eur: float = 15.0) -> None:
        if mode not in self.MODES:
            raise ValueError(f"unknown ScriptedAI mode {mode!r}; choose one of {self.MODES}")
        self.responses = dict(responses or {})
        self.mode = mode
        self.budget_eur = budget_eur
        self.calls: list[dict] = []
        self.spent_eur = 0.0
        self.stage: str | None = None
        self.ticker: str | None = None
        self.prompt_cache_key: str | None = None
        self.use_result_cache = True

    def chat_json(self, role: str, system: str, user: str, *, max_output_tokens: int = 700, **kwargs: Any) -> dict:
        """Simulate a structured AI call according to the configured mode/fixtures."""
        self.calls.append(
            {
                "role": role,
                "system": system,
                "user": user,
                "max_output_tokens": max_output_tokens,
                "stage": self.stage,
                "ticker": self.ticker,
                "kwargs": dict(kwargs),
            }
        )
        if self.mode == "malformed":
            raise ValidationFailure("malformed structured output")
        if self.mode == "timeout":
            raise ProviderError("simulated timeout")
        if self.mode == "quota":
            raise _budget_error("simulated quota/budget exhaustion")
        if self.mode == "auth":
            raise AuthenticationError("simulated authentication failure")
        if self.mode == "refusal":
            return {"role": role, "refusal": True, "claims": [], "key_findings": [], "unknowns": ["refused"]}
        payload = self.responses.get(role)
        if payload is None:
            payload = _default_payload(role)
        return dict(payload)

    def usage_summary(self) -> dict:
        """Return zero-cost synthetic usage for the substitute."""
        return {
            "model": "scripted-offline",
            "calls": len(self.calls),
            "input_tokens": 0,
            "output_tokens": 0,
            "total_tokens": 0,
            "estimated_cost_usd": 0.0,
            "estimated_cost_eur": 0.0,
            "budget_eur": self.budget_eur,
            "call_records": [],
        }


class ValidationFailure(ValueError):
    """Raised by ScriptedAI('malformed') to simulate a structured-output validation failure."""


class StrictReplayAI:
    """Strict replay of recorded AI responses; any unexpected request fails explicitly.

    ``responses`` maps ``(role, system, user)`` to a recorded response dict (or ``(payload, usage)``). A call
    whose exact request is absent raises ``OfflineViolation`` — this makes a changed prompt a loud failure
    rather than an accidental live call.
    """

    def __init__(self, responses: dict[tuple[str, str, str], Any]) -> None:
        self.responses = dict(responses)
        self.calls: list[dict] = []
        self.stage: str | None = None
        self.ticker: str | None = None
        self.prompt_cache_key: str | None = None
        self.use_result_cache = False

    def chat_json(self, role: str, system: str, user: str, *, max_output_tokens: int = 700, **kwargs: Any) -> dict:
        """Return the recorded response for the exact request, or fail if it was not recorded."""
        self.calls.append({"role": role, "stage": self.stage, "ticker": self.ticker})
        key = (role, system, user)
        if key not in self.responses:
            raise OfflineViolation(f"offline strict replay: no recorded AI response for role {role!r} (prompt changed or not recorded)")
        recorded = self.responses[key]
        payload = recorded.get("payload", recorded) if isinstance(recorded, dict) else recorded
        return dict(payload)

    def usage_summary(self) -> dict:
        """Return zero-cost usage (replayed responses are not billed)."""
        return {"model": "strict-replay", "calls": len(self.calls), "input_tokens": 0, "output_tokens": 0, "total_tokens": 0, "estimated_cost_usd": 0.0, "estimated_cost_eur": 0.0, "call_records": []}


__all__ = ["ScriptedAI", "StrictReplayAI", "ValidationFailure"]
