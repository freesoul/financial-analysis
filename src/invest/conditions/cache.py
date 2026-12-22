"""Shared-condition dependency cache with scoped invalidation."""

from dataclasses import dataclass


@dataclass(frozen=True)
class CachedConditionResult:
    """A derived result cached against specific condition versions."""

    key: str
    dependencies: tuple[str, ...]
    condition_versions: tuple[tuple[str, str], ...]
    value: object


class ConditionDependencyCache:
    """In-memory dependency cache demonstrating targeted invalidation."""

    def __init__(self) -> None:
        """Initialize empty condition versions and cached results."""
        self._versions: dict[str, str] = {}
        self._entries: dict[str, CachedConditionResult] = {}

    def set_condition(self, condition_id: str, version: str) -> list[str]:
        """Update a shared condition and return only invalidated cache keys."""
        self._versions[condition_id] = version
        invalidated = []
        for key, entry in self._entries.items():
            if condition_id in entry.dependencies:
                cached_version = dict(entry.condition_versions).get(condition_id)
                if cached_version != version:
                    invalidated.append(key)
        return sorted(invalidated)

    def put(self, key: str, dependencies: tuple[str, ...], value: object) -> None:
        """Cache a derived result keyed to current dependency versions."""
        self._entries[key] = CachedConditionResult(
            key=key,
            dependencies=tuple(sorted(dependencies)),
            condition_versions=tuple(
                (condition_id, self._versions.get(condition_id, "missing")) for condition_id in sorted(dependencies)
            ),
            value=value,
        )

    def get(self, key: str) -> object | None:
        """Return a cached value only when all dependency versions still match."""
        entry = self._entries.get(key)
        if entry is None:
            return None
        current = tuple(
            (condition_id, self._versions.get(condition_id, "missing")) for condition_id in entry.dependencies
        )
        if current != entry.condition_versions:
            return None
        return entry.value

    def invalidated(self) -> list[str]:
        """Return keys whose dependency versions no longer match."""
        stale = []
        for key, entry in self._entries.items():
            current = tuple(
                (condition_id, self._versions.get(condition_id, "missing")) for condition_id in entry.dependencies
            )
            if current != entry.condition_versions:
                stale.append(key)
        return sorted(stale)

    def snapshot(self) -> dict:
        """Return a serializable cache/version summary."""
        return {
            "versions": dict(self._versions),
            "entries": sorted(self._entries),
            "invalidated": self.invalidated(),
        }
