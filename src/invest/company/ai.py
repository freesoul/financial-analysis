"""Controlled AI research client (OpenAI/OpenRouter) with budget, usage and citation validation."""

import contextlib
import contextvars
import inspect
import json
import math
import re
import threading
import time
import unicodedata
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from .. import progress
from ..ai.pricing import compute_cost_usd, usd_to_eur
from ..ai.provider import (
    AI_PROVIDER_DISPLAY_NAMES,
    AI_PROVIDER_ENDPOINTS,
    SUPPORTED_AI_PROVIDERS,
    ai_api_key_env_var,
    configured_ai_api_key,
    global_ai_reasoning_effort,
    normalize_reasoning_effort,
    resolve_ai_config,
    resolve_ai_task_config,
)
from ..ai.result_cache import POINT_IN_TIME_CACHE_FORMAT_VERSION, AIConclusionCache
from ..ai.usage_ledger import LedgerRecord, UsageLedger, utc_now_iso
from ..config import env
from ..data.http import CachedHttpClient, OfflineTransport, OfflineViolation
from ..data.policies import DEFAULT_PROVIDER_POLICIES
from ..errors import AuthenticationError, ProviderError, QuotaExhaustedError, ValidationError

OPENAI_URL = "https://api.openai.com/v1/chat/completions"
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
AI_PROVIDER_URLS = dict(AI_PROVIDER_ENDPOINTS)


class BudgetExceededError(ValidationError):
    """Raised when the reserved worst-case AI call cost would exceed budget."""


class EmptyAIResponseError(ProviderError):
    """The provider returned an empty message content (e.g. output budget consumed by reasoning)."""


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
                texts = [evidence_by_id[eid]["text"] for eid in evidence_ids if isinstance(eid, str) and eid in evidence_by_id]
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
    cached_input_tokens: int = 0
    reasoning_tokens: int = 0
    cache_source: str = "none"  # local_cache | provider_prompt_cache | none
    latency_ms: float = 0.0
    stage: str | None = None
    ticker: str | None = None
    prompt_version: str | None = None
    repair: bool = False
    provider: str = "openrouter"
    reasoning_effort: str | None = None
    context_tag: str | None = None

    def to_dict(self) -> dict:
        """Return a serializable call record."""
        return {
            "role": self.role,
            "model": self.model,
            "status": self.status,
            "input_tokens": self.input_tokens,
            "cached_input_tokens": self.cached_input_tokens,
            "output_tokens": self.output_tokens,
            "reasoning_tokens": self.reasoning_tokens,
            "cost_usd": self.cost_usd,
            "cost_eur": self.cost_eur,
            "cache_source": self.cache_source,
            "latency_ms": self.latency_ms,
            "stage": self.stage,
            "ticker": self.ticker,
            "prompt_version": self.prompt_version,
            "repair": self.repair,
            "error": self.error,
            "provider": self.provider,
            "reasoning_effort": self.reasoning_effort,
            "context_tag": self.context_tag,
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
                # Untrusted JSON: non-string entries are invalid citations, never hashed against the allow-set.
                unknown = [item for item in value if not isinstance(item, str) or item not in allowed_ids]
                if unknown:
                    raise CitationError(f"invented citation(s): {', '.join(map(str, unknown))}")
            else:
                validate_citations(value, allowed_ids)
    elif isinstance(payload, list):
        for item in payload:
            validate_citations(item, allowed_ids)


def result_cache_allowed_for(ai_client) -> bool:
    """Whether a caller may reuse the persistent AI result cache for this client.

    Offline clients (flagged ``offline`` or backed by the offline transport) never read or write
    the persistent result cache through the planner/forecast/classification stages that use this
    helper; warm HTTP/recorded replay remains available to those stages. A client whose
    ``use_result_cache`` is disabled (e.g. ``--no-ai-cache``/``--refresh``) likewise opts out.
    Stub clients without those attributes are treated as enabled (they ignore cache kwargs).
    """
    if getattr(ai_client, "offline", False):
        return False
    http = getattr(ai_client, "http", None)
    if isinstance(getattr(http, "transport", None), OfflineTransport):
        return False
    return bool(getattr(ai_client, "use_result_cache", True))


def call_chat_json(
    ai_client,
    role: str,
    system: str,
    user: str,
    *,
    max_output_tokens: int = 700,
    prompt_version: str | None = None,
    validate: Callable[[dict], None] | None = None,
    use_result_cache: bool | None = None,
    point_in_time_cache: bool = False,
    cacheable: Callable[[dict], bool] | None = None,
    reasoning_effort: str | None = None,
    stage: str | None = None,
    ticker: str | None = None,
    prompt_cache_key: str | None = None,
) -> dict:
    """Call ``ai_client.chat_json``, passing cache/validation kwargs only when supported.

    Real :class:`OpenAIClient` instances receive ``prompt_version``/``validate``/``use_result_cache``
    so validated reuse is keyed correctly; test stubs with narrower signatures receive only the
    parameters they declare (a ``**kwargs`` stub receives all of them, as before).
    """
    desired: dict = {}
    if prompt_version is not None:
        desired["prompt_version"] = prompt_version
    if validate is not None:
        desired["validate"] = validate
    if use_result_cache is not None:
        desired["use_result_cache"] = use_result_cache
    if point_in_time_cache:
        desired["point_in_time_cache"] = True
    if cacheable is not None:
        desired["cacheable"] = cacheable
    if reasoning_effort is not None:
        desired["reasoning_effort"] = reasoning_effort
    if stage is not None:
        desired["stage"] = stage
    if ticker is not None:
        desired["ticker"] = ticker
    if prompt_cache_key is not None:
        desired["prompt_cache_key"] = prompt_cache_key
    try:
        parameters = inspect.signature(ai_client.chat_json).parameters
    except (TypeError, ValueError):
        return ai_client.chat_json(role, system, user, max_output_tokens=max_output_tokens, **desired)
    accepted = desired
    if not any(parameter.kind == inspect.Parameter.VAR_KEYWORD for parameter in parameters.values()):
        accepted = {key: value for key, value in desired.items() if key in parameters}
    return ai_client.chat_json(role, system, user, max_output_tokens=max_output_tokens, **accepted)


def _parse_cutoff(value: str | None):
    """Parse an ISO cutoff (date or datetime, ``Z`` suffix tolerated) to an aware datetime, or None."""
    if not value:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00") if text.endswith("Z") else text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def _stricter_cutoff(explicit: str | None, scoped: str | None) -> str | None:
    """Stricter (earlier) of two cutoff bounds; scoped wins when either side is unparseable."""
    if not explicit:
        return scoped
    if not scoped:
        return explicit
    explicit_dt = _parse_cutoff(explicit)
    scoped_dt = _parse_cutoff(scoped)
    if explicit_dt is None or scoped_dt is None:
        return scoped
    return explicit if explicit_dt <= scoped_dt else scoped


class OpenAIClient:
    """Minimal JSON-structured AI client (OpenAI/OpenRouter) with budget and usage controls.

    The class name is retained for compatibility with existing isinstance checks and call sites;
    ``provider`` selects the fixed endpoint, priced models and the only credential env var that may
    be used. Resolution is fail-closed: an unsupported provider or a model that is not priced for
    the selected provider raises ``ValueError`` instead of falling back to the other provider.
    Per-call task routes may select a different provider/model/effort within the shared budget;
    authentication failure is tracked per provider (``auth_failed`` reflects the baseline provider).
    """

    @property
    def auth_failed(self) -> bool:
        """Whether the baseline provider has previously denied authentication on this client."""
        lock = getattr(self, "_state_lock", None)
        if lock is None:
            return self.provider in getattr(self, "_auth_failed_providers", set())
        with lock:
            return self.provider in getattr(self, "_auth_failed_providers", set())

    @auth_failed.setter
    def auth_failed(self, value: bool) -> None:
        providers = getattr(self, "_auth_failed_providers", None)
        if providers is None:
            providers = set()
            self._auth_failed_providers = providers
        lock = getattr(self, "_state_lock", None)
        if lock is None:
            if value:
                providers.add(self.provider)
            else:
                providers.discard(self.provider)
            return
        with lock:
            if value:
                providers.add(self.provider)
            else:
                providers.discard(self.provider)

    def _mark_auth_failed(self, provider: str) -> None:
        lock = getattr(self, "_state_lock", None)
        if lock is None:
            self._auth_failed_providers.add(provider)
            return
        with lock:
            self._auth_failed_providers.add(provider)

    def _record_call(self, record: AICallRecord) -> None:
        with self._state_lock:
            self.calls.append(record)

    @contextlib.contextmanager
    def job_context(self, tag: str | None) -> Iterator[None]:
        """Bind a thread-local job tag recorded on every call made in this thread/context.

        Supports concurrent portfolio jobs sharing one client: each worker thread carries its
        own tag, so per-job call provenance never depends on call tickers or shared lists.
        """
        previous = getattr(self._context_local, "tag", None) if hasattr(self, "_context_local") else None
        self._context_local.tag = tag
        try:
            yield
        finally:
            self._context_local.tag = previous

    def _current_context_tag(self) -> str | None:
        return getattr(self._context_local, "tag", None) if hasattr(self, "_context_local") else None

    def __init__(
        self,
        api_key: str | None = None,
        *,
        provider: str | None = None,
        model: str | None = None,
        budget_eur: float | None = None,
        eur_per_usd: float = 1.0 / 1.0707,
        http: CachedHttpClient | None = None,
        cache_dir: Path | None = None,
        max_output_tokens: int = 2500,
        usage_root: Path | None = None,
        result_cache_root: Path | None = None,
        prompt_cache_key: str | None = None,
        reasoning_effort: str | None = None,
        verbosity: str | None = None,
        max_calls: int | None = None,
    ) -> None:
        self._state_lock = threading.RLock()
        self._context_local = threading.local()
        self._auth_failed_providers: set[str] = set()
        # Explicit provider > INVEST_AI_PROVIDER > provider inferred from an explicit model > built-in default.
        # Explicit api_key (tests/stubs) is honoured as before; otherwise only the matching
        # provider's env var is read — never the other provider's key.
        _config = resolve_ai_config(provider, model=model)
        self.provider = _config.provider
        self.model = _config.model
        self.endpoint = _config.endpoint
        self.url = _config.endpoint
        self.api_key_env_var = _config.api_key_env_var
        self.display_name = _config.display_name
        # Credential binding: a legacy explicit api_key without an explicit provider binding may
        # only ever be used for OpenAI (the historical default). It must never be sent to the
        # built-in default (or env-selected) OpenRouter, nor to a model-inferred provider other
        # than OpenAI; such constructions fail closed until provider= binds the credential.
        _provider_bound = provider is not None and str(provider).strip() != ""
        _explicit_key = api_key is not None and str(api_key).strip() != ""
        if _explicit_key and not _provider_bound and self.provider != "openai":
            raise ValueError(
                "explicit api_key requires an explicit provider binding for non-OpenAI providers; "
                "pass provider=... matching the credential, or omit api_key to use the configured provider key"
            )
        # An explicit non-empty key (bound tests/stubs, scripted pipelines) is honoured; otherwise
        # only the matching provider's env var is read (legacy empty-key fallback, scoped).
        self.api_key = str(api_key).strip() if api_key is not None else ""
        if not self.api_key:
            self.api_key = configured_ai_api_key(self.provider)
        self.budget_eur = float(budget_eur if budget_eur is not None else env("INVEST_AI_ALLOWANCE_EUR", "15"))
        self.eur_per_usd = eur_per_usd
        self.max_output_tokens = max_output_tokens
        self.calls: list[AICallRecord] = []
        self.spent_eur = 0.0
        self.max_calls = max_calls
        # Offline/hermetic mode: allow cache-only operation without a real key; any cache miss hits the
        # OfflineTransport and fails explicitly instead of going live. The invariant is enforced at the
        # client boundary: offline mode requires the offline HTTP transport (a live transport is refused).
        self.offline = str(env("INVEST_OFFLINE", "") or "").strip().lower() in {"1", "true", "yes", "on"}
        if self.offline and http is not None and not isinstance(getattr(http, "transport", None), OfflineTransport):
            raise OfflineViolation("offline mode requires the offline HTTP transport; refusing a live transport")
        if self.offline and not self.api_key:
            self.api_key = "offline-placeholder"
        # Thread-safe reservation so concurrent in-flight calls cannot jointly exceed the budget.
        self._budget_lock = threading.Lock()
        self._reserved_eur = 0.0
        self._dispatched_calls = 0
        self.as_of_cutoff: str | None = None
        # Per-client scoped analysis cutoff (ContextVar: thread/async-safe, entered via analysis_cutoff()).
        self._analysis_cutoff_var: contextvars.ContextVar[str | None] = contextvars.ContextVar(
            f"invest_analysis_cutoff_{id(self):x}", default=None
        )
        # Per-call context set by callers to attribute cost to a stage/ticker without changing signatures.
        self.stage: str | None = None
        self.ticker: str | None = None
        self.prompt_cache_key = prompt_cache_key
        # Baseline reasoning: explicit constructor argument wins, else the global env default.
        self.reasoning_effort = normalize_reasoning_effort(reasoning_effort) if reasoning_effort is not None else global_ai_reasoning_effort()
        self.verbosity = verbosity
        if http is None:
            http = CachedHttpClient(
                cache_dir=cache_dir,
                user_agent="PersonalResearchInvest/0.1",
                policies={provider_id: DEFAULT_PROVIDER_POLICIES[provider_id] for provider_id in SUPPORTED_AI_PROVIDERS},
                min_interval_seconds=0,
            )
        elif isinstance(getattr(http, "policies", None), dict):
            # Accommodate task-routed providers on an injected client without clobbering its
            # caller-supplied policies: only fill in missing AI provider policies.
            for provider_id in SUPPORTED_AI_PROVIDERS:
                http.policies.setdefault(provider_id, DEFAULT_PROVIDER_POLICIES[provider_id])
        self.http = http
        # Usage ledger root: explicit > INVEST_AI_USAGE_ROOT env > the cache_dir (ephemeral if a temp dir).
        ledger_root: Path | None = None
        if usage_root is not None:
            ledger_root = Path(usage_root)
        else:
            env_root = env("INVEST_AI_USAGE_ROOT")
            if env_root:
                ledger_root = Path(env_root)
            elif cache_dir is not None:
                ledger_root = Path(cache_dir)
        self.ledger = UsageLedger(ledger_root) if ledger_root is not None else None
        self.use_result_cache = True
        cache_root = Path(result_cache_root) if result_cache_root is not None else ledger_root
        self.result_cache = AIConclusionCache(cache_root) if cache_root is not None else None

    @property
    def effective_as_of_cutoff(self) -> str | None:
        """Effective point-in-time bound for this client in the current scope.

        The stricter (earlier) of the explicit ``as_of_cutoff`` attribute and any active
        :meth:`analysis_cutoff` scope wins, so a scope can narrow but never widen an explicit
        bound, and a later explicit bound never overrides an earlier scoped bound. This is the
        cutoff used in point-in-time result-cache keys. Legacy cache paths keep using the explicit
        attribute only (see ``chat_json``), preserving historical semantics.
        """
        scoped = self._analysis_cutoff_var.get() if hasattr(self, "_analysis_cutoff_var") else None
        return _stricter_cutoff(self.as_of_cutoff, scoped)

    @contextlib.contextmanager
    def analysis_cutoff(self, cutoff: str | None) -> Iterator["OpenAIClient"]:
        """Scope a per-analysis as-of cutoff for this client (thread/async-safe, per-client).

        Entering the scope sets a ContextVar (never mutates shared client state, so parallel
        analyses sharing one client stay isolated); exiting restores the previous value.
        Nested scopes compose by stricter-bound-wins via :attr:`effective_as_of_cutoff`.
        ``cutoff=None`` is a no-op scope. Accepts an ISO date/datetime string (a ``datetime``
        is rendered with ``isoformat()``).
        """
        if cutoff is None:
            yield self
            return
        value = cutoff.isoformat() if hasattr(cutoff, "isoformat") else str(cutoff)
        token = self._analysis_cutoff_var.set(value)
        try:
            yield self
        finally:
            self._analysis_cutoff_var.reset(token)

    def usage_summary(self) -> dict:
        """Return token usage, cache breakdown and estimated cost totals for this run."""
        with self._state_lock:
            calls = list(self.calls)
        input_tokens = sum(call.input_tokens for call in calls)
        cached_input_tokens = sum(call.cached_input_tokens for call in calls)
        output_tokens = sum(call.output_tokens for call in calls)
        reasoning_tokens = sum(call.reasoning_tokens for call in calls)
        cost_usd = sum(call.cost_usd for call in calls)
        cost_eur = sum(call.cost_eur for call in calls)
        local_cache_calls = sum(1 for c in calls if c.cache_source in {"local_cache", "ai_result_cache"})
        prompt_cache_calls = sum(1 for c in calls if c.cache_source == "provider_prompt_cache")
        # "savings" = what would have been spent if locally-cached calls were billed at the exact same usage.
        local_cache_savings_eur = None
        provider_breakdown: dict[str, dict] = {}
        for call in calls:
            bucket = provider_breakdown.setdefault(call.provider, {"calls": 0, "cost_eur": 0.0, "models": {}})
            bucket["calls"] += 1
            bucket["cost_eur"] = round(bucket["cost_eur"] + call.cost_eur, 6)
            bucket["models"][call.model] = bucket["models"].get(call.model, 0) + 1
        if len(provider_breakdown) > 1:
            pricing_note = (
                "Mixed providers (task-routed): each call is priced at its own provider/model rates "
                "(OpenRouter reported usage.cost when present); cached input billed at the cached rate. Verify against provider invoices."
            )
        elif self.provider == "openrouter":
            pricing_note = (
                "OpenRouter: uses provider-reported usage.cost (USD) when present in a live response, "
                "otherwise estimated from provider-reported token usage with configured OpenRouter prices "
                "and EUR/USD rate; cached input billed at the cached rate. Verify against the provider invoice."
            )
        else:
            pricing_note = "Estimated from provider-reported token usage with configured prices and EUR/USD rate; cached input billed at the cached rate. Verify against the provider invoice."
        return {
            "provider": self.provider,
            "model": self.model,
            "provider_breakdown": provider_breakdown,
            "calls": len(calls),
            "successful_calls": sum(1 for c in calls if c.status in {"ok", "cached"}),
            "cached_calls": sum(1 for c in calls if c.status == "cached"),
            "local_cache_calls": local_cache_calls,
            "provider_prompt_cache_calls": prompt_cache_calls,
            "input_tokens": input_tokens,
            "cached_input_tokens": cached_input_tokens,
            "output_tokens": output_tokens,
            "reasoning_tokens": reasoning_tokens,
            "total_tokens": input_tokens + output_tokens,
            "cached_input_share": round(cached_input_tokens / input_tokens, 4) if input_tokens else 0.0,
            "estimated_cost_usd": round(cost_usd, 6),
            "estimated_cost_eur": round(cost_eur, 6),
            "local_cache_savings_eur": local_cache_savings_eur,
            "budget_eur": self.budget_eur,
            "pricing_note": pricing_note,
            "call_records": [call.to_dict() for call in calls],
        }

    def _estimate_input_tokens_upper(self, system: str, user: str) -> int:
        """Conservative upper-bound prompt-token estimate from character count.

        The provider does not expose a token count before the request. English/JSON is typically ~3.5-4
        chars/token but dense JSON/punctuation can be nearer ~2.5, so ``chars // 3 + 64`` is used as a
        deliberately conservative worst-case for the budget reservation (limitation: it is not an exact
        tokenizer and non-Latin text can still exceed it; reservations are guardrails, not invoices).
        """
        return max(1, (len(system) + len(user) + 2) // 3 + 64)

    def _api_key_for_provider(self, provider: str) -> str:
        """Resolve the credential for one (possibly task-routed) provider, never cross-using keys.

        The baseline provider uses this client's resolved baseline key (explicit bound key or its
        env key). Any other provider uses only its own configured env key — the baseline explicit
        key is never sent elsewhere. Offline mode uses the placeholder for every provider because
        the offline transport blocks any cache miss before dispatch.
        """
        if provider == self.provider:
            return self.api_key
        if self.offline:
            return "offline-placeholder"
        return configured_ai_api_key(provider)

    def _reserve_eur(self, estimated_input_tokens: int, max_output_tokens: int | None = None, *, model: str | None = None) -> float:
        output_tokens = max_output_tokens or self.max_output_tokens
        worst_usd = compute_cost_usd(model or self.model, input_tokens=max(1, estimated_input_tokens), output_tokens=output_tokens)
        return usd_to_eur(worst_usd, self.eur_per_usd)

    def _acquire_budget(self, reserve: float) -> None:
        """Atomically reserve worst-case cost against the budget (accounts for in-flight calls)."""
        with self._budget_lock:
            if self.max_calls is not None and self._dispatched_calls >= self.max_calls:
                raise BudgetExceededError(f"AI call cap reached ({self.max_calls}); refusing further calls")
            if self.spent_eur + self._reserved_eur + reserve > self.budget_eur:
                raise BudgetExceededError(f"AI budget guard: spent €{self.spent_eur:.4f} + reserved €{self._reserved_eur:.4f} + reserve €{reserve:.4f} exceeds cap €{self.budget_eur:.2f}")
            self._reserved_eur += reserve
            self._dispatched_calls += 1

    def _release_budget(self, reserve: float, actual_eur: float) -> None:
        """Release a reservation, converting it to actual spend."""
        with self._budget_lock:
            self._reserved_eur = max(0.0, self._reserved_eur - reserve)
            self.spent_eur += actual_eur

    def chat_json(  # pylint: disable=too-many-statements,too-many-branches
        self,
        role: str,
        system: str,
        user: str,
        *,
        max_output_tokens: int = 700,
        repair: bool = False,
        prompt_version: str | None = None,
        validate: Callable[[dict], None] | None = None,
        stage: str | None = None,
        ticker: str | None = None,
        prompt_cache_key: str | None = None,
        reasoning_effort: str | None = None,
        use_result_cache: bool | None = None,
        point_in_time_cache: bool = False,
        cacheable: Callable[[dict], bool] | None = None,
    ) -> dict:
        """Call the selected AI provider and return parsed JSON; validates budget before requesting.

        A deterministic result cache is consulted first when a ``validate`` callable is supplied,
        so an identical repeated analytical request is served locally at zero cost independent of
        the HTTP TTL. Legacy callers keep the historical v1 key (explicit ``as_of_cutoff`` only,
        no provider); explicitly point-in-time callers (``point_in_time_cache=True``, new validated
        stages) use the versioned v2 key (provider + :attr:`effective_as_of_cutoff`). In both
        formats ``max_created_at`` does not evict (isolation is by key inclusion).
        ``use_result_cache`` overrides the client-level setting for this call only (``None`` keeps
        the client setting, preserving offline warm-replay for callers that do not pass it).
        ``cacheable``, when supplied, gates only the cache *write* (refusal/placeholder payloads are
        returned live but never persisted); it never affects the returned payload. Exactly one
        usage record is recorded per call: a 200 response whose body fails parsing/validation
        retains its billed token usage in that single error record. Error messages never include
        response bodies or credentials.
        """
        repair = repair or role.endswith("_repair")
        stage = stage if stage is not None else self.stage
        ticker = ticker if ticker is not None else self.ticker
        # Per-task routing: matched INVEST_AI_TASK_ROUTES fields override this client's baseline
        # (route reasoning wins over the per-call argument, which wins over the baseline).
        _task = resolve_ai_task_config(
            role,
            self.provider,
            self.model,
            baseline_reasoning_effort=self.reasoning_effort,
            call_reasoning_effort=reasoning_effort,
        )
        effective_provider = _task.provider
        effective_model = _task.model
        effective_reasoning_effort = _task.reasoning_effort
        # An earlier authentication denial for this provider must not be masked by serving a
        # cached result: fail closed before any result-cache read (other providers unaffected).
        with self._state_lock:
            auth_blocked = effective_provider in self._auth_failed_providers
        if auth_blocked:
            raise AuthenticationError(f"previous {AI_PROVIDER_DISPLAY_NAMES[effective_provider]} authentication failed")
        prompt_cache_key = prompt_cache_key if prompt_cache_key is not None else self.prompt_cache_key
        # OpenRouter (for the configured Muse model) does not support verbosity/prompt_cache_key;
        # omitting them from both the payload and the result-cache key keeps requests coherent.
        effective_verbosity = self.verbosity if effective_provider == "openai" else None
        supports_prompt_cache_key = effective_provider == "openai"
        effective_use_result_cache = self.use_result_cache if use_result_cache is None else bool(use_result_cache)
        # Point-in-time stages key on the effective (scoped, stricter-bound-wins) cutoff; legacy
        # stages keep the historical explicit-only cutoff in their v1 key, byte-for-byte.
        cache_as_of_cutoff = self.effective_as_of_cutoff if point_in_time_cache else self.as_of_cutoff
        cache_key = None
        if effective_use_result_cache and self.result_cache is not None and validate is not None and not role.startswith("portfolio_"):
            cache_key = self.result_cache.key(
                provider=effective_provider,
                model=effective_model,
                role=role,
                prompt_version=prompt_version,
                system=system,
                user=user,
                max_output_tokens=max_output_tokens,
                reasoning_effort=effective_reasoning_effort,
                verbosity=effective_verbosity,
                as_of_cutoff=cache_as_of_cutoff,
                point_in_time=point_in_time_cache,
            )
            cached_payload = self.result_cache.get(cache_key, max_created_at=cache_as_of_cutoff)
            if cached_payload is not None:
                try:
                    validate(cached_payload)
                except (ValidationError, ValueError, KeyError, TypeError, AttributeError):
                    # Stale/invalid cached payload: never return it unvalidated; fall through to a
                    # fresh request (which re-validates and overwrites the cache entry on success).
                    cached_payload = None
            if cached_payload is not None:
                record = AICallRecord(
                    role,
                    effective_model,
                    "cached",
                    input_tokens=0,
                    output_tokens=0,
                    cost_usd=0.0,
                    cost_eur=0.0,
                    cache_source="ai_result_cache",
                    stage=stage,
                    ticker=ticker,
                    prompt_version=prompt_version,
                    repair=repair,
                    provider=effective_provider,
                    reasoning_effort=effective_reasoning_effort,
                    context_tag=self._current_context_tag(),
                )
                self._record_call(record)
                self._record_ledger(record, purpose=role)
                ticker_suffix = f" [{ticker}]" if ticker else ""
                progress.info(f"AI cache hit: {role}{ticker_suffix} (0 tokens, EUR 0.00)")
                return cached_payload
        effective_api_key = self._api_key_for_provider(effective_provider)
        if not effective_api_key:
            raise AuthenticationError(f"{ai_api_key_env_var(effective_provider)} is not configured")
        estimated_input_tokens = self._estimate_input_tokens_upper(system, user)
        reserve = self._reserve_eur(estimated_input_tokens, max_output_tokens, model=effective_model)
        payload = {
            "model": effective_model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "response_format": {"type": "json_object"},
            "max_completion_tokens": max_output_tokens,
        }
        if prompt_cache_key and supports_prompt_cache_key:
            payload["prompt_cache_key"] = prompt_cache_key
        if effective_reasoning_effort:
            payload["reasoning_effort"] = effective_reasoning_effort
        if effective_verbosity:
            payload["verbosity"] = effective_verbosity
        started = time.monotonic()
        cost_eur = 0.0
        response_meta: dict = {}
        self._acquire_budget(reserve)
        ticker_suffix = f" [{ticker}]" if ticker else ""
        progress.info(f"AI request: {role}{ticker_suffix} (provider={effective_provider}, model={effective_model}, max_output_tokens={max_output_tokens}, budget_reserved=EUR {reserve:.4f})")
        try:
            response = self.http.post_json(
                _task.endpoint,
                payload,
                headers={"Authorization": f"Bearer {effective_api_key}"},
                provider=effective_provider,
            )
            latency_ms = (time.monotonic() - started) * 1000.0
            if response.status in (401, 403):
                self._mark_auth_failed(effective_provider)
                raise AuthenticationError(f"{AI_PROVIDER_DISPLAY_NAMES[effective_provider]} authentication failed (401/403)")
            if response.status == 429:
                retry_after = getattr(response, "retry_after_seconds", None)
                headers = getattr(response, "headers", None)
                if retry_after is None and isinstance(headers, dict):
                    raw_retry_after = next((value for key, value in headers.items() if str(key).lower() == "retry-after"), None)
                    if raw_retry_after is not None:
                        try:
                            retry_after = float(str(raw_retry_after).strip())
                        except ValueError:
                            retry_after = None
                raise QuotaExhaustedError(
                    f"{AI_PROVIDER_DISPLAY_NAMES[effective_provider]} HTTP 429 rate limit",
                    retry_after_seconds=retry_after,
                )
            if response.status != 200:
                # Status only: never echo a provider error body (it could contain echoed credentials).
                raise ProviderError(f"{AI_PROVIDER_DISPLAY_NAMES[effective_provider]} HTTP {response.status}")
            data = response.json()
            usage = data.get("usage", {}) or {}
            input_tokens = int(usage.get("prompt_tokens", 0) or 0)
            output_tokens = int(usage.get("completion_tokens", 0) or 0)
            prompt_details = usage.get("prompt_tokens_details") or {}
            completion_details = usage.get("completion_tokens_details") or {}
            cached_input_tokens = int(prompt_details.get("cached_tokens", 0) or usage.get("cached_tokens", 0) or 0)
            reasoning_tokens = int(completion_details.get("reasoning_tokens", 0) or usage.get("reasoning_tokens", 0) or 0)
            local_cache = bool(getattr(response, "from_cache", False))
            if local_cache:
                cache_source = "local_cache"
                cost_usd = 0.0  # never billed when served from the local HTTP cache
            else:
                # OpenRouter may report the billed USD cost directly; prefer it when it is a
                # finite non-negative number, otherwise price the reported tokens locally.
                # OpenAI accounting is unchanged (token-priced estimates).
                reported_cost_usd = None
                if effective_provider == "openrouter" and "cost" in usage:
                    try:
                        _reported = float(usage.get("cost"))  # type: ignore[arg-type]
                    except (TypeError, ValueError):
                        _reported = None
                    if _reported is not None and math.isfinite(_reported) and _reported >= 0:
                        reported_cost_usd = _reported
                if reported_cost_usd is not None:
                    cost_usd = reported_cost_usd
                else:
                    cost_usd = compute_cost_usd(
                        effective_model,
                        input_tokens=input_tokens,
                        cached_input_tokens=cached_input_tokens,
                        output_tokens=output_tokens,
                        reasoning_tokens=reasoning_tokens,
                    )
                cache_source = "provider_prompt_cache" if cached_input_tokens > 0 else "none"
            cost_eur = 0.0 if local_cache else usd_to_eur(cost_usd, self.eur_per_usd)
            response_meta = {
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "cached_input_tokens": cached_input_tokens,
                "reasoning_tokens": reasoning_tokens,
                "cost_usd": cost_usd,
                "cost_eur": cost_eur,
                "cache_source": cache_source,
                "latency_ms": round(latency_ms, 2),
            }
            choice = (data.get("choices") or [{}])[0] or {}
            message = choice.get("message") or {}
            content = message.get("content")
            if not isinstance(content, str) or not content.strip():
                raise EmptyAIResponseError(
                    f"empty AI content (finish_reason={choice.get('finish_reason')!r}, reasoning_tokens={reasoning_tokens}, output_tokens={output_tokens}, cap={max_output_tokens})"
                )
            parsed = json.loads(content)
            if not isinstance(parsed, dict):
                raise ValidationError(f"AI response must be a JSON object, got {type(parsed).__name__}")
            ticker_suffix = f" [{ticker}]" if ticker else ""
            progress.info(f"AI response: {role}{ticker_suffix} ({latency_ms:.0f}ms, {input_tokens}+{output_tokens} tokens, estimated EUR {cost_eur:.4f}, source={cache_source})")
            if validate is not None:
                validate(parsed)
            # Hermetic replay is read-only for the persistent result cache: never write/overwrite entries offline.
            offline_transport = isinstance(getattr(self.http, "transport", None), OfflineTransport)
            # Cacheable gate (point-in-time stages): refusal/placeholder payloads are returned live
            # but never persisted, so a later identical run can re-attempt instead of replaying a refusal.
            cacheable_ok = True
            if cacheable is not None:
                try:
                    cacheable_ok = bool(cacheable(parsed))
                except (TypeError, ValueError, KeyError, AttributeError):
                    cacheable_ok = False
            if cache_key is not None and cacheable_ok and not self.offline and not offline_transport:
                self.result_cache.put(
                    cache_key,
                    role=role,
                    model=effective_model,
                    prompt_version=prompt_version,
                    payload=parsed,
                    provider=effective_provider,
                    format_version=POINT_IN_TIME_CACHE_FORMAT_VERSION if point_in_time_cache else None,
                )
            record = AICallRecord(
                role,
                effective_model,
                "cached" if local_cache else "ok",
                input_tokens,
                output_tokens,
                cost_usd,
                cost_eur,
                cached_input_tokens=cached_input_tokens,
                reasoning_tokens=reasoning_tokens,
                cache_source=cache_source,
                latency_ms=round(latency_ms, 2),
                stage=stage,
                ticker=ticker,
                prompt_version=prompt_version,
                repair=repair,
                provider=effective_provider,
                reasoning_effort=effective_reasoning_effort,
                context_tag=self._current_context_tag(),
            )
            self._record_call(record)
            self._record_ledger(record, purpose=role)
            return parsed
        except BudgetExceededError:
            # Raised before the request; nothing was reserved.
            raise
        except AuthenticationError as exc:
            self._mark_auth_failed(effective_provider)
            record = AICallRecord(
                role, effective_model, "auth_error", 0, 0, 0.0, 0.0, type(exc).__name__,
                stage=stage, ticker=ticker, prompt_version=prompt_version, repair=repair, provider=effective_provider,
                reasoning_effort=effective_reasoning_effort,
                context_tag=self._current_context_tag(),
            )
            self._record_call(record)
            self._record_ledger(record, purpose=role)
            raise
        except (ProviderError, KeyError, json.JSONDecodeError, ValidationError, ValueError) as exc:
            # One record per call: a billable 200 response whose content failed parsing/validation keeps
            # its actual tokens/cost/cache provenance (so failed-but-billed usage is accounted honestly).
            record = AICallRecord(
                role,
                effective_model,
                "error",
                int(response_meta.get("input_tokens", 0)),
                int(response_meta.get("output_tokens", 0)),
                float(response_meta.get("cost_usd", 0.0)),
                float(response_meta.get("cost_eur", 0.0)),
                type(exc).__name__,
                cached_input_tokens=int(response_meta.get("cached_input_tokens", 0)),
                reasoning_tokens=int(response_meta.get("reasoning_tokens", 0)),
                cache_source=str(response_meta.get("cache_source", "none")),
                latency_ms=float(response_meta.get("latency_ms", 0.0)),
                stage=stage,
                ticker=ticker,
                prompt_version=prompt_version,
                repair=repair,
                provider=effective_provider,
                reasoning_effort=effective_reasoning_effort,
                context_tag=self._current_context_tag(),
            )
            self._record_call(record)
            self._record_ledger(record, purpose=role)
            raise
        except Exception as exc:  # pylint: disable=broad-exception-caught
            # Untrusted response structures (e.g. an unhashable evidence_ids entry) must not drop the single
            # usage record for a billed call. Record with the captured usage (if any) and re-raise.
            record = AICallRecord(
                role,
                effective_model,
                "error",
                int(response_meta.get("input_tokens", 0)),
                int(response_meta.get("output_tokens", 0)),
                float(response_meta.get("cost_usd", 0.0)),
                float(response_meta.get("cost_eur", 0.0)),
                type(exc).__name__,
                cached_input_tokens=int(response_meta.get("cached_input_tokens", 0)),
                reasoning_tokens=int(response_meta.get("reasoning_tokens", 0)),
                cache_source=str(response_meta.get("cache_source", "none")),
                latency_ms=float(response_meta.get("latency_ms", 0.0)),
                stage=stage,
                ticker=ticker,
                prompt_version=prompt_version,
                repair=repair,
                provider=effective_provider,
                reasoning_effort=effective_reasoning_effort,
                context_tag=self._current_context_tag(),
            )
            self._record_call(record)
            self._record_ledger(record, purpose=role)
            raise
        finally:
            self._release_budget(reserve, cost_eur)

    def _record_ledger(self, record: AICallRecord, *, purpose: str | None) -> None:
        """Persist a call to the cross-run usage ledger (privacy-safe), if configured."""
        if self.ledger is None:
            return
        with contextlib.suppress(OSError):  # ledger is best-effort; never break analysis
            self.ledger.append(
                LedgerRecord(
                    timestamp=utc_now_iso(),
                    role=record.role,
                    model=record.model,
                    status=record.status,
                    ticker=record.ticker,
                    stage=record.stage,
                    purpose=purpose,
                    input_tokens=record.input_tokens,
                    cached_input_tokens=record.cached_input_tokens,
                    output_tokens=record.output_tokens,
                    reasoning_tokens=record.reasoning_tokens,
                    cost_usd=record.cost_usd,
                    cost_eur=record.cost_eur,
                    cache_source=record.cache_source,
                    latency_ms=record.latency_ms,
                    prompt_version=record.prompt_version,
                    repair=record.repair,
                    error=record.error,
                    provider=record.provider,
                    reasoning_effort=record.reasoning_effort,
                )
            )
