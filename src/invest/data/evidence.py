"""Append-only point-in-time evidence records, cache and selection."""

import json
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

from ..errors import EvidenceError


def to_iso(value: datetime) -> str:
    """Format a datetime as a UTC ISO-8601 string."""
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _from_iso(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise EvidenceError(f"timestamp requires timezone: {value!r}")
    return parsed.astimezone(UTC)


@dataclass(frozen=True)
class EvidenceRecord:
    """Versioned evidence fact with source provenance and dates."""

    evidence_id: str
    factor_key: str
    metric: str
    entity: str
    value: float
    unit: str
    currency: str | None
    available_at: datetime
    retrieved_at: datetime
    source_document_id: str
    source_url: str
    locator: str
    publisher: str
    content_digest: str
    version: int
    supersedes: str | None = None
    rights: str = "synthetic-fixture"

    def to_dict(self) -> dict:
        """Return a JSON-serializable dictionary representation."""
        return {
            "evidence_id": self.evidence_id,
            "factor_key": self.factor_key,
            "metric": self.metric,
            "entity": self.entity,
            "value": self.value,
            "unit": self.unit,
            "currency": self.currency,
            "available_at": to_iso(self.available_at),
            "retrieved_at": to_iso(self.retrieved_at),
            "source_document_id": self.source_document_id,
            "source_url": self.source_url,
            "locator": self.locator,
            "publisher": self.publisher,
            "content_digest": self.content_digest,
            "version": self.version,
            "supersedes": self.supersedes,
            "rights": self.rights,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "EvidenceRecord":
        """Build an instance from a dictionary."""
        return cls(
            evidence_id=data["evidence_id"],
            factor_key=data["factor_key"],
            metric=data["metric"],
            entity=data["entity"],
            value=float(data["value"]),
            unit=data["unit"],
            currency=data.get("currency"),
            available_at=_from_iso(data["available_at"]),
            retrieved_at=_from_iso(data["retrieved_at"]),
            source_document_id=data["source_document_id"],
            source_url=data["source_url"],
            locator=data["locator"],
            publisher=data["publisher"],
            content_digest=data["content_digest"],
            version=int(data["version"]),
            supersedes=data.get("supersedes"),
            rights=data.get("rights", "synthetic-fixture"),
        )


class EvidenceStore:
    """Append-only store for point-in-time evidence selection."""

    def __init__(self, records: Iterable[EvidenceRecord] = ()) -> None:
        self._by_id: dict[str, EvidenceRecord] = {}
        self._by_factor: dict[str, list[EvidenceRecord]] = {}
        for record in records:
            self.add(record)

    def add(self, record: EvidenceRecord) -> None:
        """Append an evidence record to the store."""
        if record.evidence_id in self._by_id:
            raise EvidenceError(f"duplicate evidence id: {record.evidence_id}")
        self._by_id[record.evidence_id] = record
        self._by_factor.setdefault(record.factor_key, []).append(record)

    def versions(self, factor_key: str) -> list[EvidenceRecord]:
        """Return evidence versions for a factor in publication order."""
        return sorted(
            self._by_factor.get(factor_key, ()),
            key=lambda record: (record.available_at, record.retrieved_at, record.version),
        )

    def select(self, factor_key: str, as_of: datetime, strict: bool = True) -> EvidenceRecord:
        """Select an available rate, fact or evidence record at a cutoff."""
        if as_of.tzinfo is None:
            raise EvidenceError("as_of requires an explicit timezone")
        as_of = as_of.astimezone(UTC)
        candidates = []
        for record in self.versions(factor_key):
            if record.available_at > as_of:
                continue
            if strict and record.retrieved_at > as_of:
                continue
            candidates.append(record)
        if not candidates:
            raise EvidenceError(f"no evidence for {factor_key!r} available at {to_iso(as_of)}")
        return max(candidates, key=lambda record: (record.available_at, record.version))


class EvidenceProvider(Protocol):
    """Protocol for fetching evidence records by factor key."""

    provider_id: str

    def fetch(self, factor_key: str) -> list[EvidenceRecord]:
        """Fetch evidence records for a factor key."""
        ...


class FixtureProvider:
    """In-memory evidence provider used by the offline case."""

    provider_id = "offline-fixture"

    def __init__(self, records: Iterable[EvidenceRecord]) -> None:
        self._store = EvidenceStore(records)

    def fetch(self, factor_key: str) -> list[EvidenceRecord]:
        """Fetch evidence or data from a provider."""
        records = self._store.versions(factor_key)
        if not records:
            raise EvidenceError(f"provider has no records for {factor_key!r}")
        return list(records)


class EvidenceCache:
    """In-memory or JSON-file cache of selected evidence."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path
        self._data: dict[str, dict] = {}
        if path is not None and path.exists():
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                self._data = loaded

    @staticmethod
    def key(provider_id: str, factor_key: str, as_of: datetime) -> str:
        """Return a cache key for a provider factor and cutoff."""
        return f"{provider_id}|{factor_key}|{to_iso(as_of)}"

    def get(self, key: str) -> EvidenceRecord | None:
        """Get a cached or freshly fetched item."""
        payload = self._data.get(key)
        return EvidenceRecord.from_dict(payload) if payload is not None else None

    def put(self, key: str, record: EvidenceRecord) -> None:
        """Store an evidence record in the cache."""
        self._data[key] = record.to_dict()
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self._data, sort_keys=True, indent=2), encoding="utf-8")


class EvidenceService:
    """Evidence service that caches provider fetches."""

    def __init__(self, provider: EvidenceProvider, cache: EvidenceCache) -> None:
        self.provider = provider
        self.cache = cache
        self.external_calls = 0
        self.cache_hits = 0

    def get(self, factor_key: str, as_of: datetime) -> EvidenceRecord:
        """Get a cached or freshly fetched item."""
        as_of = as_of.astimezone(UTC)
        key = EvidenceCache.key(self.provider.provider_id, factor_key, as_of)
        cached = self.cache.get(key)
        if cached is not None:
            if cached.factor_key != factor_key:
                raise EvidenceError(f"cache key collision for {factor_key!r}")
            self.cache_hits += 1
            return cached
        self.external_calls += 1
        records = self.provider.fetch(factor_key)
        store = EvidenceStore(records)
        selected = store.select(factor_key, as_of)
        self.cache.put(key, selected)
        return selected
