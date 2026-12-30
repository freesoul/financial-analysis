"""Persistent, concurrency-safe AI usage ledger (Milestone 7.3.5).

Every successful (or billed/estimated) AI call appends one JSON line to
``<root>/ai/usage/ledger.jsonl``. The append takes a cross-process ``fcntl`` lock on a sidecar
``ledger.lock`` so concurrent processes (e.g. the red-flag portfolio threadpool, or two CLI runs) cannot
interleave or lose records. Reads take a shared lock and are resilient to a torn final line.

Records are **privacy-safe**: they contain only role, model, public ticker slug, stage, token counts, cost
and cache provenance — never prompts, evidence text, holdings, balances or credentials.

The ledger is the source of truth for `invest ai usage/budget`; the in-memory ``OpenAIClient.spent_eur`` is
only the per-process guard. Aggregations distinguish:
- ``local_cache``  — the request never left the machine (HTTP response cache hit); zero billed cost.
- ``provider_prompt_cache`` — the provider billed input at the cached rate (prompt cache hit).
- ``none``         — a normal billed request.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterable
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

try:  # pragma: no cover - platform guard
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX
    fcntl = None  # type: ignore[assignment]


def utc_now_iso() -> str:
    """Return the current UTC time as an ISO-8601 string with a Z suffix."""
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class LedgerRecord:
    """One AI call as persisted in the usage ledger."""

    timestamp: str
    role: str
    model: str
    status: str
    ticker: str | None
    stage: str | None
    purpose: str | None
    input_tokens: int
    cached_input_tokens: int
    output_tokens: int
    reasoning_tokens: int
    cost_usd: float
    cost_eur: float
    cache_source: str  # local_cache | provider_prompt_cache | none
    latency_ms: float | None
    prompt_version: str | None
    repair: bool
    error: str
    # Default keeps pre-provider (OpenAI-only) ledger lines readable.
    provider: str = "openai"
    reasoning_effort: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return the record as a plain dict."""
        return asdict(self)


def _period_bucket(timestamp: str, period: str) -> str:
    """Return the grouping bucket for ``timestamp`` given ``period`` (day|week|month|all)."""
    try:
        when = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))  # noqa: FURB162 - parse ISO-8601 with trailing Z
    except ValueError:  # pragma: no cover - defensive
        return "unknown"
    if period == "day":
        return when.date().isoformat()
    if period == "month":
        return f"{when.year:04d}-{when.month:02d}"
    if period == "week":
        iso = when.isocalendar()
        return f"{iso[0]:04d}-W{iso[1]:02d}"
    return "all"


class UsageLedger:
    """Append-only JSONL ledger of AI call usage with cross-process locking."""

    def __init__(self, root: Path | str) -> None:
        self.root = Path(root) / "ai" / "usage"
        self.path = self.root / "ledger.jsonl"
        self.lock_path = self.root / "ledger.lock"

    def _ensure_dir(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)

    def append(self, record: LedgerRecord) -> None:
        """Append one record under an exclusive cross-process lock (atomic, crash-tolerant)."""
        self._ensure_dir()
        if record.error:
            record = replace(record, error="error")
        line = (json.dumps(record.to_dict(), sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
        if fcntl is None:  # pragma: no cover - non-POSIX fallback
            with self.path.open("a+b") as handle:
                handle.seek(0, os.SEEK_END)
                if handle.tell():
                    handle.seek(-1, os.SEEK_END)
                    if handle.read(1) != b"\n":
                        handle.write(b"\n")
                handle.write(line)
            return
        lock_fd = os.open(self.lock_path, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX)
            with self.path.open("a+b") as handle:
                handle.seek(0, os.SEEK_END)
                if handle.tell():
                    handle.seek(-1, os.SEEK_END)
                    if handle.read(1) != b"\n":
                        handle.write(b"\n")
                handle.write(line)
                handle.flush()
                os.fsync(handle.fileno())
        finally:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
            os.close(lock_fd)

    def read(self) -> list[LedgerRecord]:
        """Read all valid records; a torn/invalid trailing line is skipped, not fatal."""
        if not self.path.exists():
            return []
        records: list[LedgerRecord] = []
        with self.lock_path.open("a+b") as lock, self.path.open("rb") as handle:
            if fcntl is not None:
                fcntl.flock(lock.fileno(), fcntl.LOCK_SH)
            try:
                for raw in handle:
                    raw = raw.strip()
                    if not raw:
                        continue
                    try:
                        payload = json.loads(raw)
                        records.append(LedgerRecord(**payload))
                    except (json.JSONDecodeError, TypeError):
                        # A partially-written final line (process killed mid-write) is ignored.
                        continue
            finally:
                if fcntl is not None:
                    fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
        return records


def _empty_totals() -> dict[str, float]:
    return {
        "calls": 0,
        "billed_calls": 0,
        "local_cache_calls": 0,
        "provider_prompt_cache_calls": 0,
        "input_tokens": 0,
        "cached_input_tokens": 0,
        "billed_input_tokens": 0,
        "billed_cached_input_tokens": 0,
        "replayed_input_tokens": 0,
        "output_tokens": 0,
        "reasoning_tokens": 0,
        "retry_calls": 0,
        "cost_eur": 0.0,
        "cost_usd": 0.0,
        "latency_ms_total": 0.0,
    }


def _add(totals: dict[str, float], record: LedgerRecord) -> None:
    totals["calls"] += 1
    if record.cache_source in {"local_cache", "ai_result_cache"}:
        totals["local_cache_calls"] += 1
        totals["replayed_input_tokens"] += record.input_tokens
    else:
        if record.status in {"ok", "cached"} or record.cost_eur or record.cost_usd:
            totals["billed_calls"] += 1
        totals["cost_eur"] += record.cost_eur
        totals["cost_usd"] += record.cost_usd
        totals["billed_input_tokens"] += record.input_tokens
        totals["billed_cached_input_tokens"] += record.cached_input_tokens
    if record.cache_source == "provider_prompt_cache":
        totals["provider_prompt_cache_calls"] += 1
    totals["input_tokens"] += record.input_tokens
    totals["cached_input_tokens"] += record.cached_input_tokens
    totals["output_tokens"] += record.output_tokens
    totals["reasoning_tokens"] += record.reasoning_tokens
    if record.repair:
        totals["retry_calls"] += 1
    totals["latency_ms_total"] += float(record.latency_ms or 0.0)


def aggregate(
    records: Iterable[LedgerRecord],
    *,
    group_by: str | None = None,
    period: str = "all",
) -> dict[str, Any]:
    """Aggregate ledger records into a totals block plus optional grouped breakdown.

    ``group_by`` may be ``role``, ``model``, ``ticker``, ``stage``, ``period`` or ``cache_source``.
    ``period`` filters to a bucket (``day``|``week``|``month``|``all``); with ``period != all`` a record
    outside the current UTC bucket is excluded.
    """
    records = list(records)
    if period and period != "all":
        current = _period_bucket(utc_now_iso(), period)
        records = [r for r in records if _period_bucket(r.timestamp, period) == current]
    totals = _empty_totals()
    groups_typed: dict[str, dict[str, float]] = {}
    for record in records:
        _add(totals, record)
        if group_by:
            key = _group_key(record, group_by)
            bucket = groups_typed.setdefault(key, _empty_totals())
            _add(bucket, record)
    _finish(totals)
    for bucket in groups_typed.values():
        _finish(bucket)
    return {
        "period": period,
        "records": len(records),
        "totals": totals,
        "group_by": group_by,
        "groups": dict(sorted(groups_typed.items())),
    }


def _group_key(record: LedgerRecord, group_by: str) -> str:  # pylint: disable=too-many-return-statements
    if group_by == "provider":
        return record.provider or "openai"
    if group_by == "role":
        return record.role
    if group_by == "model":
        return record.model
    if group_by == "ticker":
        return record.ticker or "(portfolio)"
    if group_by == "stage":
        return record.stage or "(unattributed)"
    if group_by == "cache_source":
        return record.cache_source
    if group_by == "period":
        return _period_bucket(record.timestamp, "month")
    return "(unknown)"


def _finish(totals: dict[str, float]) -> None:
    calls = totals["calls"] or 1
    totals["avg_latency_ms"] = round(totals["latency_ms_total"] / calls, 2)
    totals["cost_eur"] = round(float(totals["cost_eur"]), 6)
    totals["cost_usd"] = round(float(totals["cost_usd"]), 6)
    totals["cached_input_share"] = round(totals["billed_cached_input_tokens"] / max(1, totals["billed_input_tokens"]), 4)


__all__ = ["LedgerRecord", "UsageLedger", "aggregate", "utc_now_iso"]
