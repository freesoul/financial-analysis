"""Controlled OpenAI research client with budget, usage and citation validation."""

import json
import re
import unicodedata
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


class GroundingError(CitationError):
    """Raised when a cited evidence passage does not support an AI claim."""


_ALLOWED_CATEGORIES = {"fact", "estimate", "assumption", "hypothesis", "unknown"}
_STOPWORD_TEXT = (
    "the a an and or of to in on for with from by as at is are was were be been being that this these those it its their our we they will "
    "would could should may might can do does did has have had not no than then so also into over under about after before between within "
    "without which who whom whose what when where why how more most less least such only other some any each every all both few many much very "
    "just approximately nearly almost"
)
_STOPWORDS = set(_STOPWORD_TEXT.split())

_NUMBER_RE = re.compile(
    r"(?<![\w])(?:[$\u20ac\u00a3]\s*)?(\d[\d,]*(?:\.\d+)?)\s*"
    r"(billion|million|bn|thousand|k|basis[- ]?points?|bps|percentage[- ]?points?|pts?|percent|%|USD_m|EUR_m)?",
    re.IGNORECASE,
)


def _ascii_text(text: str) -> str:
    for dash in ("\u2013", "\u2014", "\u2212", "\u2012"):
        text = text.replace(dash, "-")
    text = text.replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"').replace("\u00a0", " ")
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()


_WORD_NUMBER_MAP = {
    "one": "1",
    "two": "2",
    "three": "3",
    "four": "4",
    "five": "5",
    "six": "6",
    "seven": "7",
    "eight": "8",
    "nine": "9",
    "ten": "10",
}
_WORD_NUMBER_RE = re.compile(
    r"\b(" + "|".join(_WORD_NUMBER_MAP) + r")[- ](billion|million|thousand|trillion|percent|cent|cents|percentage point|percentage points)\b",
    re.IGNORECASE,
)


def _expand_word_numbers(text: str) -> str:
    """Replace small integer words before explicit scale/percent units with digits."""
    return _WORD_NUMBER_RE.sub(lambda match: f"{_WORD_NUMBER_MAP[match.group(1).lower()]} {match.group(2)}", text)


def _extract_numbers(text: str) -> list[tuple[str, float]]:
    """Extract scaled numeric mentions, separating percentages from amounts."""
    normalized = _expand_word_numbers(_ascii_text(text))
    results: list[tuple[str, float]] = []
    for match in _NUMBER_RE.finditer(normalized):
        raw = match.group(1).replace(",", "")
        try:
            value = float(raw)
        except ValueError:
            continue
        # Year labels (for example FY2027 or 2026-2030) are temporal context, not quantities.
        if "." not in raw and abs(value - round(value)) < 1e-9 and 1900 <= value <= 2100:
            continue
        unit = (match.group(2) or "").lower().replace("-", " ").replace("_", " ")
        rest = normalized[match.end() : match.end() + 30]
        if unit in ("%", "percent") or rest.lstrip().startswith("%"):
            results.append(("percent", value))
        elif unit in ("basis point", "basis points", "bps") or re.match(r"^\s*basis[- ]?points?", rest):
            results.append(("percent", value * 0.01))
        elif unit in ("percentage point", "percentage points", "pts", "pt") or rest.lstrip().startswith("percentage point") or re.match(r"^\s*pts?\b", rest):
            results.append(("percent", value))
        elif unit in ("billion", "bn"):
            results.append(("number", value * 1e9))
        elif unit == "million":
            results.append(("number", value * 1e6))
        elif unit in ("thousand", "k"):
            results.append(("number", value * 1e3))
        elif unit in ("usd m", "eur m"):
            results.append(("number", value * 1e6))
        else:
            results.append(("number", value))
    return results


def _close(a: float, b: float) -> bool:
    return abs(a - b) <= max(1e-6, abs(b) * 0.015, 0.05)


def _matches_any(value: float, pool: set[float]) -> bool:
    scales = (1.0, 1e3, 1e6, 1e9, 1e-3, 1e-6, 1e-9)
    return any(_close(value, candidate * scale) for candidate in pool for scale in scales)


def _significant_tokens(text: str) -> set[str]:
    words = re.findall(r"[a-z][a-z0-9]+", _ascii_text(text))
    return {word[:5] for word in words if len(word) >= 3 and word not in _STOPWORDS}


def _claim_supported(statement: str, evidence_texts: list[str]) -> tuple[bool, str]:
    """Check numeric and lexical support of a claim in its cited evidence passages."""
    combined = "\n".join(evidence_texts)
    evidence_numbers = _extract_numbers(combined)
    evidence_values = [value for kind, value in evidence_numbers if kind == "number"]
    evidence_percents = [value for kind, value in evidence_numbers if kind == "percent"]
    derived_numbers = set(evidence_values)
    # Table percentages sometimes omit the % sign (for example "25   8,891 23"), so raw numbers can support a percentage claim.
    derived_percents = set(evidence_percents) | set(evidence_values)
    for index, first in enumerate(evidence_values):
        for second in evidence_values[index + 1 :]:
            derived_numbers.add(first + second)
            derived_numbers.add(abs(first - second))
            if second:
                derived_numbers.add(first / second)
                derived_percents.add(abs(first / second) * 100)
            if first:
                derived_numbers.add(second / first)
                derived_percents.add(abs(second / first) * 100)
    for percent in evidence_percents:
        derived_numbers.add(percent)
        for value in evidence_values:
            if value:
                derived_percents.add(abs(percent / value) * 100)
    missing = []
    for kind, value in _extract_numbers(statement):
        pool = derived_percents if kind == "percent" else derived_numbers
        if not _matches_any(value, pool):
            missing.append(f"{value:g}{'%' if kind == 'percent' else ''}")
    if missing:
        return False, f"numeric value(s) absent from cited evidence and not derivable from it: {', '.join(missing[:5])}"
    claim_tokens = _significant_tokens(statement)
    evidence_tokens = _significant_tokens(combined)
    if not claim_tokens:
        return True, "numeric support verified"
    overlap = claim_tokens & evidence_tokens
    coverage = len(overlap) / len(claim_tokens)
    if len(overlap) < 1 or coverage < 0.12:
        return False, f"weak lexical support ({len(overlap)} shared stems, {coverage:.0%} coverage)"
    return True, f"supported by {len(overlap)} shared stems ({coverage:.0%})"


def _matches_any_strict(value: float, pool: set[float]) -> bool:
    """Strict scale-aware match for extraction inputs: raw tolerance 1.5%, unit-scaled tolerance 0.05%."""
    if any(_close(value, candidate) for candidate in pool):
        return True
    scales = (1e3, 1e6, 1e9, 1e-3, 1e-6, 1e-9)
    for candidate in pool:
        for scale in scales:
            scaled = candidate * scale
            if abs(value - scaled) <= max(1e-6, abs(scaled) * 0.0005):
                return True
    return False


def evidence_supports_numbers(values: list[tuple[float, str]], evidence_texts: list[str]) -> tuple[bool, list[str], str]:
    """Validate that numeric inputs are present (or scale-equivalent) in cited evidence text."""
    combined = "\n".join(evidence_texts)
    extracted = _extract_numbers(combined)
    value_pool = {value for kind, value in extracted if kind == "number"}
    percent_pool = {value for kind, value in extracted if kind == "percent"} | value_pool
    missing = []
    for value, unit in values:
        unit_lower = (unit or "").lower()
        pool = percent_pool if any(token in unit_lower for token in ("percent", "pp", "percentage", "margin")) else value_pool
        if not _matches_any_strict(float(value), pool):
            missing.append(f"{value:g} {unit}".strip())
    if missing:
        return False, missing, f"numeric input(s) absent or not scale-equivalent in cited evidence: {', '.join(missing[:6])}"
    return True, [], f"{len(values)} numeric input(s) verified against cited evidence"


def evidence_supports_claim(statement: str, evidence_texts: list[str]) -> tuple[bool, str]:
    """Public wrapper for deterministic claim support checks."""
    return _claim_supported(statement, evidence_texts)


def validate_claim_grounding(payload, evidence_by_id: dict[str, dict], *, strict: bool = True) -> dict:
    """Verify AI claims are supported by the text of their cited evidence, not only valid IDs.

    With ``strict=True`` (default) any unsupported material claim raises ``GroundingError`` —
    appropriate when the whole result must be trustworthy. With ``strict=False`` an unsupported
    claim is recorded in ``stats["unsupported"]`` (with its statement) and the caller can drop it,
    keeping the supported claims; citation errors still raise (a cited id must exist).
    """
    stats = {"claims_checked": 0, "supported": 0, "skipped_unknown": 0, "unsupported": []}

    def walk(node) -> None:
        if isinstance(node, dict):
            category = node.get("category")
            if isinstance(category, str) and category not in _ALLOWED_CATEGORIES:
                raise GroundingError(f"invalid claim category: {category}")
            statement = node.get("statement")
            if isinstance(statement, str) and category not in (None, "unknown"):
                evidence_ids = node.get("evidence_ids")
                if not isinstance(evidence_ids, list) or not evidence_ids:
                    raise GroundingError("material claim has no evidence_ids")
                stats["claims_checked"] += 1
                texts = [evidence_by_id[eid]["text"] for eid in evidence_ids if eid in evidence_by_id]
                if len(texts) != len(evidence_ids):
                    raise CitationError("cited evidence id absent from supplied evidence")
                ok, reason = _claim_supported(statement, texts)
                if not ok:
                    if strict:
                        raise GroundingError(f"unsupported claim {statement[:90]!r}: {reason}")
                    stats["unsupported"].append(statement)
                else:
                    stats["supported"] += 1
            if category == "unknown" and isinstance(statement, str):
                stats["skipped_unknown"] += 1
            for key, value in node.items():
                if key != "evidence_ids":
                    walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(payload)
    return stats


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
            "successful_calls": sum(1 for c in self.calls if c.status in {"ok", "cached"}),
            "cached_calls": sum(1 for c in self.calls if c.status == "cached"),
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
            cached = bool(getattr(response, "from_cache", False))
            cost_usd = 0.0 if cached else input_tokens / 1_000_000 * input_price + output_tokens / 1_000_000 * output_price
            cost_eur = 0.0 if cached else cost_usd * self.eur_per_usd
            self.spent_eur += cost_eur
            self.calls.append(AICallRecord(role, self.model, "cached" if cached else "ok", input_tokens, output_tokens, cost_usd, cost_eur))
            content = data["choices"][0]["message"]["content"]
            return json.loads(content)
        except AuthenticationError as exc:
            self.auth_failed = True
            self.calls.append(AICallRecord(role, self.model, "auth_error", 0, 0, 0.0, 0.0, str(exc)))
            raise
        except (ProviderError, KeyError, json.JSONDecodeError, ValidationError) as exc:
            self.calls.append(AICallRecord(role, self.model, "error", 0, 0, 0.0, 0.0, str(exc)))
            raise
