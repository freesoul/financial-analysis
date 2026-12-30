"""Provider quota, metrics, rate-limit and circuit-breaker state helpers."""

import contextlib
import json
import os
import threading
import uuid
from collections import deque
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

try:  # POSIX file locking gives atomic reservations across processes.
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX fallback
    fcntl = None  # type: ignore[assignment]

from ..errors import CircuitOpenError, QuotaExhaustedError
from .policies import ProviderPolicy


def _utc_now() -> datetime:
    """Return the current UTC time."""
    return datetime.now(UTC)


_SHARED_PROVIDER_QUOTA_PATHS = {
    # Equibles Free is a single account-wide daily allowance shared by CLI commands,
    # parallel workers and per-ticker analyze cache directories.
    "equibles": "INVEST_EQUIBLES_QUOTA_PATH",
}


def shared_quota_path(provider: str, *, cache_base: Path | None = None) -> Path | None:
    """Return the account-wide quota ledger path for providers whose allowance is shared globally."""
    env_name = _SHARED_PROVIDER_QUOTA_PATHS.get(provider)
    if env_name is None:
        return None
    override = os.environ.get(env_name)
    if override:
        return Path(override)
    base = cache_base or Path(os.environ.get("INVEST_CACHE_DIR") or ".cache/invest")
    return base / "http" / "quotas.json"


class QuotaStore:
    """Persistent per-provider daily and monthly API quota counters.

    Counters are shared across processes that point at the same path: every mutation reloads the file
    under an exclusive advisory lock, applies the reservation, and writes atomically. Provider-reported
    remaining quota (for example Equibles ``X-RateLimit-Remaining``) is persisted alongside local
    counters and enforced before the next request.
    """

    _STATE_FIELDS = ("provider_remaining", "provider_limit", "provider_reset", "provider_remaining_day")

    def __init__(self, path: Path | None = None) -> None:
        """Initialize counters from an optional JSON file."""
        self.path = path
        self._lock = threading.Lock()
        self._data: dict[str, dict[str, Any]] = {}
        if path is not None and path.exists():
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    self._data = loaded
            except (OSError, json.JSONDecodeError):
                self._data = {}

    @contextlib.contextmanager
    def _exclusive(self, *, reload: bool = True):
        """Serialize access across threads and processes while holding the quota state."""
        with self._lock:
            if self.path is not None and fcntl is not None:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                lock_path = self.path.with_suffix(self.path.suffix + ".lock")
                with lock_path.open("a+", encoding="utf-8") as handle:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
                    try:
                        if reload and self.path.exists():
                            try:
                                loaded = json.loads(self.path.read_text(encoding="utf-8"))
                                if isinstance(loaded, dict):
                                    self._data = loaded
                            except (OSError, json.JSONDecodeError):
                                pass
                        yield
                    finally:
                        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                return
            if reload and self.path is not None and self.path.exists():
                try:
                    loaded = json.loads(self.path.read_text(encoding="utf-8"))
                    if isinstance(loaded, dict):
                        self._data = loaded
                except (OSError, json.JSONDecodeError):
                    pass
            yield

    @staticmethod
    def _current_state(data: dict[str, dict[str, Any]], provider: str, day_key: str, month_key: str) -> dict[str, Any]:
        state = data.setdefault(
            provider,
            {"day": day_key, "day_count": 0, "month": month_key, "month_count": 0},
        )
        if state.get("day") != day_key:
            state["day"] = day_key
            state["day_count"] = 0
            for field in QuotaStore._STATE_FIELDS:
                state.pop(field, None)
        if state.get("month") != month_key:
            state["month"] = month_key
            state["month_count"] = 0
        return state

    @staticmethod
    def _provider_remaining(state: dict[str, Any], day_key: str) -> int | None:
        if state.get("provider_remaining_day") != day_key:
            return None
        value = state.get("provider_remaining")
        if value is None:
            return None
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    def consume(
        self,
        provider: str,
        policy: ProviderPolicy,
        now: datetime,
        amount: int = 1,
    ) -> None:
        """Reserve quota before an external call or raise QuotaExhaustedError."""
        with self._exclusive():
            day_key = now.astimezone(UTC).date().isoformat()
            month_key = now.astimezone(UTC).strftime("%Y-%m")
            state = self._current_state(self._data, provider, day_key, month_key)
            if policy.daily_quota is not None and state["day_count"] + amount > policy.daily_quota:
                raise QuotaExhaustedError(f"daily quota exhausted for {provider}: {state['day_count']}/{policy.daily_quota}")
            provider_remaining = self._provider_remaining(state, day_key)
            if provider_remaining is not None and provider_remaining < amount:
                raise QuotaExhaustedError(f"provider-reported daily quota exhausted for {provider}: {provider_remaining} remaining")
            if policy.monthly_quota is not None and state["month_count"] + amount > policy.monthly_quota:
                raise QuotaExhaustedError(f"monthly quota exhausted for {provider}: {state['month_count']}/{policy.monthly_quota}")
            state["day_count"] += amount
            state["month_count"] += amount
            self._persist_locked()

    def observe_provider_remaining(
        self,
        provider: str,
        *,
        remaining: int | None,
        limit: int | None = None,
        reset: int | None = None,
        now: datetime,
    ) -> None:
        """Persist provider-reported remaining daily quota when the provider sends rate-limit headers."""
        if remaining is None and limit is None and reset is None:
            return
        with self._exclusive():
            day_key = now.astimezone(UTC).date().isoformat()
            month_key = now.astimezone(UTC).strftime("%Y-%m")
            state = self._current_state(self._data, provider, day_key, month_key)
            state["provider_remaining_day"] = day_key
            if remaining is not None:
                state["provider_remaining"] = max(0, int(remaining))
            if limit is not None:
                state["provider_limit"] = int(limit)
            if reset is not None:
                state["provider_reset"] = int(reset)
            self._persist_locked()

    def _persist_locked(self) -> None:
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(self.path.suffix + f".{uuid.uuid4().hex}.tmp")
        temp.write_text(json.dumps(self._data, sort_keys=True, indent=2), encoding="utf-8")
        temp.replace(self.path)

    def snapshot(self) -> dict:
        """Return a copy of quota counters, reloading shared state from disk first."""
        with self._exclusive():
            return json.loads(json.dumps(self._data))


class HttpMetrics:
    """Thread-safe request, latency, error, cache and cost metrics collector."""

    def __init__(self, path: Path | None = None, clock=_utc_now) -> None:
        """Initialize metrics, loading persisted stats for the current UTC date."""
        self._lock = threading.Lock()
        self._data: dict[str, dict[str, Any]] = {}
        self.path = path
        self.clock = clock
        self._date = clock().astimezone(UTC).date().isoformat()
        if path is not None and path.exists():
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict) and loaded.get("date") == self._date:
                    providers = loaded.get("providers", {})
                    if isinstance(providers, dict):
                        self._data = providers
            except (OSError, json.JSONDecodeError):
                self._data = {}

    def _ensure_date_locked(self) -> None:
        today = self.clock().astimezone(UTC).date().isoformat()
        if today != self._date:
            self._date = today
            self._data = {}
            self._persist_locked()

    def _persist_locked(self) -> None:
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"date": self._date, "providers": self._data}
        temp = self.path.with_suffix(self.path.suffix + f".{uuid.uuid4().hex}.tmp")
        temp.write_text(json.dumps(payload, sort_keys=True, indent=2), encoding="utf-8")
        temp.replace(self.path)

    @staticmethod
    def _blank() -> dict[str, Any]:
        return {
            "requests": 0,
            "external_calls": 0,
            "retries": 0,
            "cache_hits": 0,
            "fresh_cache_hits": 0,
            "stale_cache_hits": 0,
            "negative_cache_hits": 0,
            "deduplicated_requests": 0,
            "stale_served": 0,
            "errors": 0,
            "errors_by_type": {},
            "latency_ms_total": 0.0,
            "quota_rejections": 0,
            "circuit_rejections": 0,
            "estimated_cost_eur": 0.0,
        }

    def increment(self, provider: str, field: str, amount: int | float = 1) -> None:
        """Increment one metric field for a provider."""
        with self._lock:
            self._ensure_date_locked()
            entry = self._data.setdefault(provider, self._blank())
            entry[field] += amount
            self._persist_locked()

    def record_error(self, provider: str, error_name: str) -> None:
        """Record a classified error for a provider."""
        with self._lock:
            self._ensure_date_locked()
            entry = self._data.setdefault(provider, self._blank())
            entry["errors"] += 1
            errors_by_type = entry["errors_by_type"]
            errors_by_type[error_name] = errors_by_type.get(error_name, 0) + 1
            self._persist_locked()

    def add_latency(self, provider: str, latency_ms: float) -> None:
        """Record external-call latency in milliseconds."""
        with self._lock:
            self._ensure_date_locked()
            entry = self._data.setdefault(provider, self._blank())
            entry["latency_ms_total"] += latency_ms
            self._persist_locked()

    def snapshot(self) -> dict:
        """Return serializable metrics with per-provider and total rows."""
        with self._lock:
            self._ensure_date_locked()
            rows = json.loads(json.dumps(self._data))
        totals = self._blank()
        for row in rows.values():
            for field, value in row.items():
                if field == "errors_by_type":
                    for name, count in value.items():
                        totals["errors_by_type"][name] = totals["errors_by_type"].get(name, 0) + count
                else:
                    totals[field] += value
        return {"providers": rows, "totals": totals}


class RateLimiter:
    """Per-provider minimum-interval and sliding-minute rate limiter."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._timestamps: dict[str, deque[float]] = {}
        self._last: dict[str, float] = {}

    def wait_time(self, provider: str, policy: ProviderPolicy, now: float) -> float:
        """Return required wait before sending a request to a provider."""
        with self._lock:
            wait = 0.0
            last = self._last.get(provider)
            if last is not None and policy.min_interval_seconds > 0:
                wait = max(wait, policy.min_interval_seconds - (now - last))
            timestamps = self._timestamps.setdefault(provider, deque())
            while timestamps and now - timestamps[0] >= 60.0:
                timestamps.popleft()
            if policy.requests_per_minute is not None and len(timestamps) >= policy.requests_per_minute:
                wait = max(wait, 60.0 - (now - timestamps[0]))
            return max(0.0, wait)

    def record(self, provider: str, now: float) -> None:
        """Record a request timestamp for a provider."""
        with self._lock:
            timestamps = self._timestamps.setdefault(provider, deque())
            timestamps.append(now)
            self._last[provider] = now


class CircuitBreaker:
    """Per-provider closed/open/half-open circuit breaker."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._state = "closed"
        self._failures = 0
        self._opened_at = 0.0
        self._half_open_in_flight = False

    def before_request(self, policy: ProviderPolicy, now: float) -> None:
        """Allow a request or raise CircuitOpenError when the circuit is open."""
        with self._lock:
            if self._state == "open":
                if now - self._opened_at >= policy.circuit_cooldown_seconds:
                    self._state = "half_open"
                    self._half_open_in_flight = True
                    return
                raise CircuitOpenError(f"circuit open for {policy.provider}; cooldown remaining {policy.circuit_cooldown_seconds - (now - self._opened_at):.1f}s")
            if self._state == "half_open":
                if self._half_open_in_flight:
                    raise CircuitOpenError(f"circuit half-open probe already active for {policy.provider}")
                self._half_open_in_flight = True

    def record_success(self) -> None:
        """Close the circuit after a successful provider response."""
        with self._lock:
            self._state = "closed"
            self._failures = 0
            self._half_open_in_flight = False

    def record_failure(self, policy: ProviderPolicy, now: float) -> None:
        """Count a failed attempt and open the circuit at threshold."""
        with self._lock:
            if self._state == "half_open":
                self._state = "open"
                self._opened_at = now
                self._half_open_in_flight = False
                return
            self._failures += 1
            if self._failures >= policy.circuit_failure_threshold:
                self._state = "open"
                self._opened_at = now
