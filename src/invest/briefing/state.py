"""Dated, atomic, locked briefing state for point-in-time comparison.

Layout under ``root/state/``: ``latest.json`` (pointer to the last committed
authoritative briefing), ``history.json`` (index of persisted records),
``<as_of>/<briefing_id>.json`` for committed runs and
``uncommitted/<briefing_id>.json`` for failed/partial/plan-only/historical
runs. Writes are atomic (unique temp file + fsync + ``os.replace``) and the
load-compare-persist section is serialized with a ``flock`` lock file.
Malformed existing state degrades to explicit warnings, never a crash.
"""

from __future__ import annotations

import contextlib
import copy
import fcntl
import json
import os
import tempfile
import threading
import time
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from datetime import time as day_time
from pathlib import Path
from typing import Any

from .contracts import DEFAULT_REPORT_DIR, STATE_SCHEMA, parse_datetime, sha256_json, utc_now, utc_now_iso

_ALWAYS_VOLATILE_KEYS = {"generated_at_utc", "elapsed_seconds", "run_id", "persisted_at_utc"}
_STATE_VOLATILE_KEYS = {"persisted", "committed", "state_path", "latest_path", "previous_briefing_id", "history_count", "error"}
_CREDENTIAL_KEY_PARTS = ("password", "secret", "api_key", "apikey", "credential", "authorization", "private_key")


class StateLockError(RuntimeError):
    """The briefing state lock could not be acquired within the timeout."""


def _clean_for_fingerprint(value: Any) -> Any:
    """Recursively drop always-volatile keys (run timestamps and run ids)."""
    if isinstance(value, dict):
        return {key: _clean_for_fingerprint(item) for key, item in value.items() if key not in _ALWAYS_VOLATILE_KEYS}
    if isinstance(value, list):
        return [_clean_for_fingerprint(item) for item in value]
    return value


def content_fingerprint(report: dict) -> str:
    """Return a deterministic fingerprint of a report's analytical content.

    Excludes ``generated_at_utc``, ``metrics.elapsed_seconds``, volatile
    ``state`` persistence fields, random run/briefing ids and per-development
    ``observed_at`` run timestamps, so identical inputs fingerprint identically.
    """
    cleaned = _clean_for_fingerprint(report if isinstance(report, dict) else {})
    if isinstance(cleaned, dict):
        cleaned.pop("briefing_id", None)
        state = cleaned.get("state")
        if isinstance(state, dict):
            for key in _STATE_VOLATILE_KEYS:
                state.pop(key, None)
        developments = cleaned.get("developments")
        if isinstance(developments, list):
            for item in developments:
                if isinstance(item, dict):
                    item.pop("observed_at", None)
    return sha256_json(cleaned)


def _scrub_credentials(value: Any) -> Any:
    """Return a copy with credential-like keys removed (state must never hold secrets)."""
    if isinstance(value, dict):
        cleaned = {}
        for key, item in value.items():
            lowered = str(key).lower()
            if any(part in lowered for part in _CREDENTIAL_KEY_PARTS):
                continue
            cleaned[key] = _scrub_credentials(item)
        return cleaned
    if isinstance(value, list):
        return [_scrub_credentials(item) for item in value]
    return value


def _compact(value: Any, *, depth: int = 0) -> Any:
    """Bound a fallback summary so state entries stay compact (no full reports)."""
    if depth >= 3:
        return value if isinstance(value, (str, int, float, bool, type(None))) else "..."
    if isinstance(value, dict):
        return {key: _compact(item, depth=depth + 1) for key, item in list(value.items())[:25]}
    if isinstance(value, list):
        return [_compact(item, depth=depth + 1) for item in value[:25]]
    return value


def _payload_section(payload: dict, *keys: str, fallback: Any = None) -> Any:
    """Return the first present payload section, falling back to ``fallback``."""
    for key in keys:
        if payload.get(key) not in (None, [], {}):
            return payload[key]
    return fallback


def _thesis_summary(report: dict) -> dict:
    """Summarize per-issuer thesis states from a report's thesis section."""
    summary = {}
    theses = report.get("theses") if isinstance(report, dict) else None
    for row in theses or []:
        if isinstance(row, dict):
            issuer = row.get("issuer_id") or row.get("ticker")
            if issuer:
                summary[str(issuer)] = row.get("state") or row.get("status")
    return summary


def build_state_entry(report: dict) -> dict:
    """Build the compact persisted state entry (schema ``STATE_SCHEMA``) for a report.

    Only ``report["state_payload"]`` (credential-scrubbed) plus small derived
    summaries are stored; the full report is never copied into state.
    """
    safe_report = report if isinstance(report, dict) else {}
    raw_payload = safe_report.get("state_payload")
    payload = _scrub_credentials(copy.deepcopy(raw_payload)) if isinstance(raw_payload, dict) else {}
    portfolio = safe_report.get("portfolio") if isinstance(safe_report.get("portfolio"), dict) else {}
    environment = safe_report.get("environment") if isinstance(safe_report.get("environment"), dict) else {}
    snapshot_identity = _payload_section(payload, "portfolio_snapshot", "portfolio_snapshot_identity", fallback=None) or {
        "snapshot_fingerprint": portfolio.get("snapshot_fingerprint") or portfolio.get("fingerprint"),
        "snapshot_as_of": portfolio.get("snapshot_as_of"),
        "stale": portfolio.get("stale"),
        "source": portfolio.get("source"),
        "positions_count": portfolio.get("positions_count"),
    }
    return {
        "schema": STATE_SCHEMA,
        "briefing_id": safe_report.get("briefing_id"),
        "content_fingerprint": safe_report.get("content_fingerprint") or content_fingerprint(safe_report),
        "generated_at_utc": safe_report.get("generated_at_utc"),
        "as_of": safe_report.get("as_of"),
        "analytical_cutoff": safe_report.get("as_of") or payload.get("analytical_cutoff"),
        "information_cutoff": safe_report.get("information_cutoff") or payload.get("information_cutoff"),
        "portfolio_snapshot": snapshot_identity,
        "market_data_timestamps": _payload_section(payload, "market_data_timestamps", "market_data", fallback=_compact(safe_report.get("data_freshness"))),
        "source_versions": _payload_section(payload, "source_versions", "sources", fallback={}),
        "company_research_versions": _payload_section(payload, "company_research_versions", "research_versions", fallback={}),
        "previous_valuations": _payload_section(payload, "previous_valuations", "valuations", fallback={}),
        "economic_assumptions": _payload_section(payload, "economic_assumptions", "assumptions", fallback={}),
        "thesis_states": _payload_section(payload, "thesis_states", fallback=_thesis_summary(safe_report)),
        "risk_findings": _payload_section(payload, "risk_findings", fallback=_compact(safe_report.get("risk"))),
        "macro_conditions": _payload_section(payload, "macro_conditions", "macro", fallback=_compact(environment.get("macro"))),
        "sector_conditions": _payload_section(payload, "sector_conditions", "sectors", fallback=_compact(environment.get("sectors"))),
        "significant_events": _payload_section(payload, "significant_events", "developments", fallback=[]),
        "missing_evidence": _payload_section(payload, "missing_evidence", fallback=_compact(safe_report.get("missing_information"))),
        "unresolved_questions": _payload_section(payload, "unresolved_questions", fallback=[]),
        "state_payload": payload,
    }


def _atomic_write_json(path: Path, payload: Any) -> None:
    """Write JSON via a unique temp file in the same directory, fsync, and replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temporary_path = Path(temporary)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        temporary_path.replace(path)
    finally:
        temporary_path.unlink(missing_ok=True)


def _entry_sort_key(entry: dict) -> tuple[str, str]:
    """Sort key ordering index entries newest-first by cutoff then generation time."""
    stamp = entry.get("analytical_cutoff") or entry.get("as_of") or entry.get("information_cutoff") or ""
    generated = entry.get("generated_at_utc") or entry.get("persisted_at_utc") or ""
    return (str(stamp), str(generated))


def _entry_day(entry: dict) -> date | None:
    """Return the analytical date of an index/state entry."""
    parsed = parse_datetime(entry.get("analytical_cutoff") or entry.get("as_of"))
    return parsed.date() if parsed else None


class BriefingStateStore:
    """Atomic, locked store for dated briefing state under ``root/state/``."""

    def __init__(self, root: str | Path = DEFAULT_REPORT_DIR) -> None:
        """Create a store rooted at ``root`` (state files live in ``root/state/``)."""
        self.root = Path(root)
        self.state_dir = self.root / "state"
        self.latest_path = self.state_dir / "latest.json"
        self.history_path = self.state_dir / "history.json"
        self.lock_path = self.state_dir / ".lock"
        self.warnings: list[str] = []
        self._lock_owner: int | None = None
        self._lock_depth = 0

    @contextlib.contextmanager
    def lock(self, timeout: float = 30.0) -> Iterator[BriefingStateStore]:
        """Serialize the load-compare-persist section with an flock lock file.

        Reentrant for the holding thread (so ``persist`` can be called inside
        an orchestrator-held lock); concurrent threads/processes wait until
        ``timeout`` seconds, then raise :class:`StateLockError`.
        """
        thread_id = threading.get_ident()
        if self._lock_owner == thread_id and self._lock_depth > 0:
            self._lock_depth += 1
            try:
                yield self
            finally:
                self._lock_depth -= 1
            return
        self.state_dir.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.lock_path, os.O_RDWR | os.O_CREAT, 0o600)
        deadline = time.monotonic() + max(0.0, float(timeout))
        acquired = False
        while not acquired:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    os.close(fd)
                    raise StateLockError(f"timed out after {timeout}s acquiring briefing state lock") from None
                time.sleep(0.02)
        self._lock_owner, self._lock_depth = thread_id, 1
        try:
            yield self
        finally:
            self._lock_owner, self._lock_depth = None, 0
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            finally:
                os.close(fd)

    def _warn(self, message: str) -> None:
        """Record a recovery warning without crashing the briefing."""
        if message not in self.warnings:
            self.warnings.append(message)

    def _read_json(self, path: Path) -> Any:
        """Read a JSON file, returning ``None`` with a recorded warning on failure."""
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            self._warn(f"unreadable state file {path}: {exc}")
            return None

    def _load_index(self) -> list[dict]:
        """Load the history index, tolerating a missing or malformed file."""
        if not self.history_path.is_file():
            return []
        payload = self._read_json(self.history_path)
        entries = payload.get("entries") if isinstance(payload, dict) else payload
        if not isinstance(entries, list):
            self._warn(f"malformed briefing history index: {self.history_path}")
            return []
        return [row for row in entries if isinstance(row, dict)]

    def _load_entry_file(self, path: Path) -> dict | None:
        """Load one state entry file, returning ``None`` when unreadable."""
        if not path.is_file():
            self._warn(f"missing state file: {path}")
            return None
        payload = self._read_json(path)
        if not isinstance(payload, dict):
            self._warn(f"malformed state entry: {path}")
            return None
        return payload

    def _entry_path(self, entry: dict) -> Path | None:
        """Resolve an index entry's stored relative state path."""
        relative = entry.get("state_path")
        if relative:
            return self.root / str(relative)
        briefing_id = entry.get("briefing_id")
        if briefing_id:
            for candidate in (self.state_dir / "uncommitted" / f"{briefing_id}.json",):
                if candidate.is_file():
                    return candidate
            matches = sorted(self.state_dir.glob(f"*/*{briefing_id}.json")) if self.state_dir.is_dir() else []
            return matches[0] if matches else None
        return None

    def _cleanup_temp_files(self) -> None:
        """Remove interrupted atomic-write temp files (called under the lock)."""
        if not self.state_dir.is_dir():
            return
        for path in self.state_dir.rglob(".*.tmp"):
            try:
                path.unlink()
            except OSError:
                continue

    def load_latest(self) -> dict | None:
        """Load the latest committed authoritative state entry, if any."""
        pointer = self._read_json(self.latest_path) if self.latest_path.is_file() else None
        if isinstance(pointer, dict) and pointer.get("state_path"):
            entry = self._load_entry_file(self.root / str(pointer["state_path"]))
            if entry is not None:
                return entry
            self._warn("latest pointer target unreadable; falling back to history index")
        for index_entry in sorted(self._load_index(), key=_entry_sort_key, reverse=True):
            if not index_entry.get("committed"):
                continue
            path = self._entry_path(index_entry)
            entry = self._load_entry_file(path) if path else None
            if entry is not None:
                return entry
        return None

    def load(self, briefing_id: str) -> dict | None:
        """Load one persisted state entry by briefing id (committed or uncommitted)."""
        for index_entry in self._load_index():
            if index_entry.get("briefing_id") == briefing_id:
                path = self._entry_path(index_entry)
                entry = self._load_entry_file(path) if path else None
                if entry is not None:
                    return entry
        dated = sorted(self.state_dir.glob(f"*/{briefing_id}.json")) if self.state_dir.is_dir() else []
        return self._load_entry_file(dated[0]) if dated else None

    def history(self, limit: int = 50) -> list[dict]:
        """Return index entries newest-first, capped at ``limit``."""
        entries = sorted(self._load_index(), key=_entry_sort_key, reverse=True)
        return entries[: max(0, int(limit))]

    def _cutoff_for(self, as_of: Any) -> datetime:
        """Resolve a point-in-time cutoff; date-only values mean end-of-day."""
        if isinstance(as_of, str) and len(as_of.strip()) == 10:
            try:
                day = date.fromisoformat(as_of.strip())
                return datetime.combine(day, day_time(23, 59, 59, 999999), tzinfo=UTC)
            except ValueError:
                pass
        return parse_datetime(as_of) or utc_now()

    def _since_target(self, since: str | None, cutoff: datetime) -> tuple[date | datetime | None, bool]:  # pylint: disable=too-many-return-statements
        """Resolve a ``since`` selector to (target date/timestamp, strictly-before-cutoff flag).

        Explicit timestamps and relative-hour windows preserve time-of-day precision so an
        intraday comparison cutoff cannot select a later briefing from the same date.
        """
        if since is None:
            return None, False
        raw_text = str(since).strip()
        text = raw_text.lower()
        if text in {"previous", "latest", "previous_successful", "previous_successful_briefing"}:
            return None, False
        if text in {"previous_session", "previous_trading_session", "previous_trading_day", "prior_trading_session"}:
            return cutoff.date(), True
        days_back: int | None = 1 if text == "yesterday" else None
        if text.endswith("d") and text[:-1].isdigit():
            days_back = int(text[:-1])
        if days_back is not None:
            return cutoff.date() - timedelta(days=days_back), False
        if text.endswith("h") and text[:-1].isdigit():
            return cutoff - timedelta(hours=int(text[:-1])), False
        parsed = parse_datetime(raw_text)
        if parsed is not None:
            if len(raw_text) == 10:
                return parsed.date(), False
            return parsed, False
        raise ValueError(f"unknown since selector: {since!r}")

    def load_previous(self, *, as_of: Any = None, since: Any = None, include_uncommitted: bool = False) -> dict | None:
        """Load a comparison baseline that never postdates ``as_of``.

        Entries whose analytical or information cutoff is later than the
        requested point in time are refused. ``since`` accepts ``yesterday``,
        ``<n>d`` (for example ``7d``), an explicit ISO date,
        ``previous_trading_session``, or ``None`` for the previous successful
        committed briefing.
        """
        cutoff = self._cutoff_for(as_of)
        target_day, strictly_before = self._since_target(since, cutoff)
        candidates = [row for row in self._load_index() if include_uncommitted or row.get("committed")]
        eligible: list[dict] = []
        for row in candidates:
            analytical = parse_datetime(row.get("analytical_cutoff") or row.get("as_of"))
            information = parse_datetime(row.get("information_cutoff"))
            if (analytical and analytical > cutoff) or (information and information > cutoff):
                continue
            entry_day = _entry_day(row)
            entry_stamp = information or analytical
            if strictly_before and entry_day is not None and entry_day >= cutoff.date():
                continue
            if isinstance(target_day, datetime):
                if entry_stamp is None or entry_stamp > target_day:
                    continue
            elif target_day is not None and (entry_day is None or entry_day > target_day):
                continue
            eligible.append(row)
        for row in sorted(eligible, key=_entry_sort_key, reverse=True):
            path = self._entry_path(row)
            entry = self._load_entry_file(path) if path else None
            if entry is not None:
                return entry
        return None

    def build_state_entry(self, report: dict) -> dict:
        """Build the compact state entry for ``report`` (see module function)."""
        return build_state_entry(report)

    def content_fingerprint(self, report: dict) -> str:
        """Return the deterministic content fingerprint for ``report``."""
        return content_fingerprint(report)

    def persist(
        self,
        report: dict,
        *,
        authoritative: bool = True,
        dry_run: bool = False,
        partial: bool = False,
        historical: bool = False,
        plan_only: bool = False,
        failed: bool = False,
    ) -> dict:
        """Persist a report's state entry atomically under the state lock.

        ``latest.json`` advances only for authoritative, successful,
        non-dry-run, non-partial, non-historical, non-plan-only runs. Other
        non-dry runs write an audit record under ``state/uncommitted/`` with
        ``commit=False`` without advancing the baseline. Dry runs write
        nothing.
        """
        briefing_id = report.get("briefing_id") if isinstance(report, dict) else None
        if not briefing_id:
            return {
                "persisted": False,
                "committed": False,
                "state_path": None,
                "latest_path": None,
                "briefing_id": None,
                "previous_briefing_id": None,
                "history_count": len(self._load_index()),
                "error": "report has no briefing_id; nothing persisted",
                "warnings": list(self.warnings),
            }
        entry = build_state_entry(report)
        commit = bool(authoritative and not dry_run and not partial and not historical and not plan_only and not failed)
        entry["commit"] = commit
        entry["commit_flags"] = {
            "authoritative": bool(authoritative),
            "dry_run": bool(dry_run),
            "partial": bool(partial),
            "historical": bool(historical),
            "plan_only": bool(plan_only),
            "failed": bool(failed),
        }
        entry["persisted_at_utc"] = utc_now_iso()
        try:
            with self.lock():
                return self._persist_locked(entry, briefing_id=str(briefing_id), commit=commit, dry_run=bool(dry_run))
        except StateLockError as exc:
            return self._persist_error(str(briefing_id), str(exc))
        except (OSError, TypeError, ValueError) as exc:
            return self._persist_error(str(briefing_id), str(exc))

    def _persist_error(self, briefing_id: str, error: str) -> dict:
        """Build a failed persist result without touching existing state."""
        return {
            "persisted": False,
            "committed": False,
            "state_path": None,
            "latest_path": None,
            "briefing_id": briefing_id,
            "previous_briefing_id": None,
            "history_count": len(self._load_index()),
            "error": error,
            "warnings": list(self.warnings),
        }

    def _persist_locked(self, entry: dict, *, briefing_id: str, commit: bool, dry_run: bool) -> dict:
        """Perform the locked persist critical section."""
        self._cleanup_temp_files()
        index = self._load_index()
        previous = self.load_latest()
        previous_id = previous.get("briefing_id") if previous else None
        result = {
            "persisted": False,
            "committed": False,
            "state_path": None,
            "latest_path": None,
            "briefing_id": briefing_id,
            "previous_briefing_id": previous_id,
            "history_count": len(index),
            "error": None,
            "warnings": list(self.warnings),
        }
        if dry_run:
            return result
        as_of_day = _entry_day(entry) or utc_now().date()
        folder = self.state_dir if commit else self.state_dir / "uncommitted"
        destination = (folder / as_of_day.isoformat() / f"{briefing_id}.json") if commit else (folder / f"{briefing_id}.json")
        _atomic_write_json(destination, entry)
        relative = destination.relative_to(self.root).as_posix()
        summary = {
            "briefing_id": briefing_id,
            "schema": entry.get("schema"),
            "as_of": entry.get("as_of"),
            "analytical_cutoff": entry.get("analytical_cutoff"),
            "information_cutoff": entry.get("information_cutoff"),
            "generated_at_utc": entry.get("generated_at_utc"),
            "persisted_at_utc": entry.get("persisted_at_utc"),
            "content_fingerprint": entry.get("content_fingerprint"),
            "snapshot_fingerprint": (entry.get("portfolio_snapshot") or {}).get("snapshot_fingerprint") if isinstance(entry.get("portfolio_snapshot"), dict) else None,
            "committed": commit,
            "state_path": relative,
        }
        if commit:
            updated_index = [row for row in index if row.get("briefing_id") != briefing_id] + [summary]
        else:
            # An uncommitted audit record must never evict an existing committed baseline
            # entry with the same briefing_id (identical-fingerprint preview/partial runs).
            updated_index = [row for row in index if not (row.get("briefing_id") == briefing_id and not row.get("committed"))] + [summary]
        _atomic_write_json(self.history_path, {"schema": STATE_SCHEMA, "entries": updated_index})
        result.update({"persisted": True, "committed": commit, "state_path": str(destination), "history_count": len(updated_index)})
        if commit:
            _atomic_write_json(
                self.latest_path,
                {
                    "briefing_id": briefing_id,
                    "state_path": relative,
                    "committed_at_utc": entry.get("persisted_at_utc"),
                    "content_fingerprint": entry.get("content_fingerprint"),
                },
            )
            result["latest_path"] = str(self.latest_path)
        result["warnings"] = list(self.warnings)
        return result


__all__ = [
    "BriefingStateStore",
    "StateLockError",
    "build_state_entry",
    "content_fingerprint",
]
