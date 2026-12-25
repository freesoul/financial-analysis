"""Deterministic AI-result cache (Milestone 7.3.5, Work Packages D/F).

A small, durable cache of validated structured AI responses keyed by the *effective analytical identity* of
the request rather than a volatile HTTP TTL:

    key = sha256(model | role | prompt_version | system | user)

The key hashes the full prompt content (which embeds the evidence — canonical ids or the compact short
references with their source table — and the instructions) plus the generation controls (max output tokens,
reasoning effort, verbosity) and the as-of cutoff. An unchanged analytical request yields an identical key and
is served locally; a changed evidence set, prompt version, control or model yields a different key and is
re-requested. Only validated payloads are stored (when a validator is supplied) and cached payloads are
re-validated on hit. This gives 95-100% savings on identical repeated analyses and makes price-only /
macro-only refreshes free, independent of the HTTP response cache's 1-day TTL. Offline replay never writes
the cache.

The local, gitignored cache stores model outputs and provenance. Outputs may paraphrase inputs or evidence;
do not cache portfolio-sensitive requests. Point-in-time callers must set the client's as_of_cutoff.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

CACHE_FORMAT_VERSION = 1


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ResultCacheEntry:
    """One cached AI result with minimal provenance (privacy-safe)."""

    key: str
    role: str
    model: str
    prompt_version: str | None
    created_at: str
    payload: dict


class AIConclusionCache:
    """File-backed, versioned cache of validated AI JSON payloads."""

    def __init__(self, root: Path | str) -> None:
        """Create a cache rooted at ``root`` (entries live under ``ai/results``)."""
        self.root = Path(root) / "ai" / "results"
        self.enabled = True

    def key(
        self,
        *,
        model: str,
        role: str,
        prompt_version: str | None,
        system: str,
        user: str,
        max_output_tokens: int = 700,
        reasoning_effort: str | None = None,
        verbosity: str | None = None,
        as_of_cutoff: str | None = None,
    ) -> str:
        """Return the deterministic analytical-identity cache key for a request."""
        material = json.dumps([CACHE_FORMAT_VERSION, model, role, prompt_version, system, user, max_output_tokens, reasoning_effort, verbosity, as_of_cutoff])
        return _sha(material)

    def _path(self, key: str) -> Path:
        """Return the on-disk path for a cache key (2-char shard)."""
        return self.root / key[:2] / f"{key}.json"

    def get(self, key: str, max_created_at: str | None = None) -> dict | None:
        """Return the cached payload for ``key`` or ``None`` on miss/corruption."""
        path = self._path(key)
        if not path.exists():
            return None
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        if not isinstance(entry, dict) or entry.get("cache_format_version") != CACHE_FORMAT_VERSION:
            return None
        # Point-in-time isolation is enforced by including the as_of cutoff in the KEY (a run with a
        # different cutoff has a different key), not by wall-clock creation time: a historical analysis
        # executed today is legitimately reused for another run of the SAME cutoff. ``max_created_at`` is
        # accepted for API compatibility but is not used to evict, because the evidence pipeline (not the
        # AI cache) is responsible for point-in-time evidence selection.
        del max_created_at
        payload = entry.get("payload")
        return payload if isinstance(payload, dict) else None

    def put(self, key: str, *, role: str, model: str, prompt_version: str | None, payload: dict) -> None:
        """Store a validated payload under ``key`` (atomic, best-effort)."""
        if not self.enabled:
            return
        path = self._path(key)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            record = {
                "cache_format_version": CACHE_FORMAT_VERSION,
                "role": role,
                "model": model,
                "prompt_version": prompt_version,
                "created_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
                "payload": payload,
            }
            tmp = path.with_suffix(f".{uuid.uuid4().hex}.tmp")
            tmp.write_text(json.dumps(record, sort_keys=True), encoding="utf-8")
            tmp.replace(path)
        except OSError:  # pragma: no cover - cache is best-effort
            pass

    def stats(self) -> dict:
        """Return entry count and total bytes of the cache."""
        if not self.root.exists():
            return {"entries": 0, "bytes": 0}
        entries = 0
        total = 0
        for path in self.root.rglob("*.json"):
            entries += 1
            try:
                total += path.stat().st_size
            except OSError:  # pragma: no cover
                continue
        return {"entries": entries, "bytes": total}


__all__ = ["CACHE_FORMAT_VERSION", "AIConclusionCache", "ResultCacheEntry"]
