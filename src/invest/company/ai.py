"""Controlled OpenAI research client with budget, usage and citation validation."""

import json
from dataclasses import dataclass
from pathlib import Path

from ..config import env
from ..data.http import CachedHttpClient
from ..data.policies import DEFAULT_PROVIDER_POLICIES
from ..errors import AuthenticationError, ProviderError, ValidationError

OPENAI_URL = "https://api.openai.com/v1/chat/completions"
MODEL_PRICES_USD_PER_M = {
    "gpt-6.1-terra": (1.00, 5.00),
    "gpt-6.1-sol": (1.00, 5.00),
}


class BudgetExceededError(ValidationError):
    """Raised when the reserved worst-case AI call cost would exceed budget."""


class CitationError(ValidationError):
    """Raised when an AI payload cites an unknown evidence id."""


@dataclass(frozen=True)
class AICallRecord:
    """Recorded metadata and actual usage for one AI call."""

    role: str
    model: str
    status: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    cost_eur: float
    error: str = ""

    def to_dict(self) -> dict:
        """Return a serializable call record."""
        return {
            "role": self.role,
            "model": self.model,
            "status": self.status,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "cost_usd": self.cost_usd,
            "cost_eur": self.cost_eur,
            "error": self.error,
        }


def validate_citations(payload, allowed_ids: set[str]) -> None:
    """Recursively verify every evidence_ids entry exists in supplied evidence."""
    if isinstance(payload, dict):
        category = payload.get("category")
        if isinstance(payload.get("statement"), str) and category not in (None, "unknown") and not payload.get("evidence_ids"):
            raise CitationError(f"material claim ({category}) has no evidence_ids")
        for key, value in payload.items():
            if key == "evidence_ids":
                if not isinstance(value, list):
                    raise CitationError("evidence_ids must be a list")
                unknown = [item for item in value if item not in allowed_ids]
                if unknown:
                    raise CitationError(f"invented citation(s): {', '.join(map(str, unknown))}")
            else:
                validate_citations(value, allowed_ids)
    elif isinstance(payload, list):
        for item in payload:
            validate_citations(item, allowed_ids)


class OpenAIClient:
    """Minimal JSON-structured OpenAI client with budget and usage controls."""

    def __init__(
        self,
        api_key: str | None,
        *,
        model: str = "gpt-6.1-terra",
        budget_eur: float | None = None,
        eur_per_usd: float = 1.0 / 1.0707,
        http: CachedHttpClient | None = None,
        cache_dir: Path | None = None,
        max_output_tokens: int = 2500,
    ) -> None:
        self.api_key = (api_key or env("OPENAI_API_KEY") or "").strip()
        self.model = model
        self.budget_eur = float(budget_eur if budget_eur is not None else env("INVEST_AI_ALLOWANCE_EUR", "15"))
        self.eur_per_usd = eur_per_usd
        self.max_output_tokens = max_output_tokens
        self.calls: list[AICallRecord] = []
        self.spent_eur = 0.0
        self.auth_failed = False
        if http is None:
            http = CachedHttpClient(
                cache_dir=cache_dir,
                user_agent="PersonalResearchInvest/0.1",
                policies={"openai": DEFAULT_PROVIDER_POLICIES["openai"]},
                min_interval_seconds=0,
            )
        self.http = http

    def usage_summary(self) -> dict:
        """Return token usage and estimated cost totals for this run."""
        input_tokens = sum(call.input_tokens for call in self.calls)
        output_tokens = sum(call.output_tokens for call in self.calls)
        cost_usd = sum(call.cost_usd for call in self.calls)
        cost_eur = sum(call.cost_eur for call in self.calls)
        return {
            "model": self.model,
            "calls": len(self.calls),
            "successful_calls": sum(1 for c in self.calls if c.status == "ok"),
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": input_tokens + output_tokens,
            "estimated_cost_usd": round(cost_usd, 6),
            "estimated_cost_eur": round(cost_eur, 6),
            "budget_eur": self.budget_eur,
            "pricing_note": ("Estimated with configured per-million token prices and EUR/USD rate; verify against provider invoice."),
            "call_records": [call.to_dict() for call in self.calls],
        }

    def _reserve_eur(self, estimated_input_tokens: int, max_output_tokens: int | None = None) -> float:
        input_price, output_price = MODEL_PRICES_USD_PER_M.get(self.model, (1.00, 5.00))
        output_tokens = max_output_tokens or self.max_output_tokens
        worst_usd = estimated_input_tokens / 1_000_000 * input_price + output_tokens / 1_000_000 * output_price
        return worst_usd * self.eur_per_usd

    def chat_json(self, role: str, system: str, user: str, *, max_output_tokens: int = 700) -> dict:
        """Call OpenAI and return parsed JSON; validates budget before requesting."""
        if not self.api_key:
            raise AuthenticationError("OPENAI_API_KEY is not configured")
        if self.auth_failed:
            raise AuthenticationError("previous OpenAI authentication failed")
        estimated_input_tokens = max(1, (len(system) + len(user)) // 4)
        reserve = self._reserve_eur(estimated_input_tokens, max_output_tokens)
        if self.spent_eur + reserve > self.budget_eur:
            raise BudgetExceededError(f"AI budget guard: spent €{self.spent_eur:.4f} + reserve €{reserve:.4f} exceeds cap €{self.budget_eur:.2f}")
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "response_format": {"type": "json_object"},
            "max_completion_tokens": max_output_tokens,
        }
        try:
            response = self.http.post_json(
                OPENAI_URL,
                payload,
                headers={"Authorization": f"Bearer {self.api_key}"},
                provider="openai",
            )
            if response.status in (401, 403):
                self.auth_failed = True
                raise AuthenticationError("OpenAI authentication failed (401/403)")
            if response.status != 200:
                raise ProviderError(f"OpenAI HTTP {response.status}")
            data = response.json()
            usage = data.get("usage", {})
            input_tokens = int(usage.get("prompt_tokens", 0))
            output_tokens = int(usage.get("completion_tokens", 0))
            input_price, output_price = MODEL_PRICES_USD_PER_M.get(self.model, (1.00, 5.00))
            cost_usd = input_tokens / 1_000_000 * input_price + output_tokens / 1_000_000 * output_price
            cost_eur = cost_usd * self.eur_per_usd
            self.spent_eur += cost_eur
            self.calls.append(AICallRecord(role, self.model, "ok", input_tokens, output_tokens, cost_usd, cost_eur))
            content = data["choices"][0]["message"]["content"]
            return json.loads(content)
        except AuthenticationError as exc:
            self.auth_failed = True
            self.calls.append(AICallRecord(role, self.model, "auth_error", 0, 0, 0.0, 0.0, str(exc)))
            raise
        except (ProviderError, KeyError, json.JSONDecodeError, ValidationError) as exc:
            self.calls.append(AICallRecord(role, self.model, "error", 0, 0, 0.0, 0.0, str(exc)))
            raise
