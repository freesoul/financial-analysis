"""Selective downstream invalidation and point-in-time replay for shared factor consumers."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

from ..errors import ValidationError
from .factors import EconomicFactorRegistry


def _signature(payload: dict) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


@dataclass
class ConsumerRecord:
    """A downstream cached calculation and the shared factors it depends on."""

    consumer_key: str
    company_id: str | None
    factor_ids: list[str]
    label: str = ""
    depends_on_consumers: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        """Return a serializable consumer declaration."""
        return {
            "consumer_key": self.consumer_key,
            "company_id": self.company_id,
            "factor_ids": list(self.factor_ids),
            "label": self.label,
            "depends_on_consumers": list(self.depends_on_consumers),
        }


class DependencyResultCache:
    """Cache computed exposures keyed by shared factor observations with scoped invalidation."""

    def __init__(self) -> None:
        """Initialize an empty dependency cache."""
        self._consumers: dict[str, ConsumerRecord] = {}
        self._results: dict[str, dict] = {}
        self._history: dict[str, list[dict]] = {}
        self.invalidation_log: list[dict] = []

    def register_consumer(
        self,
        consumer_key: str,
        factor_ids: list[str],
        *,
        company_id: str | None = None,
        label: str = "",
        depends_on_consumers: list[str] | None = None,
    ) -> ConsumerRecord:
        """Register a downstream calculation and its direct shared-factor dependencies."""
        record = ConsumerRecord(
            consumer_key=consumer_key,
            company_id=company_id,
            factor_ids=sorted(set(factor_ids)),
            label=label,
            depends_on_consumers=sorted(set(depends_on_consumers or [])),
        )
        self._consumers[consumer_key] = record
        return record

    def _consumer_factor_closure(self, consumer_key: str) -> set[str]:
        closure: set[str] = set()
        stack = [consumer_key]
        seen: set[str] = set()
        while stack:
            key = stack.pop()
            if key in seen:
                continue
            seen.add(key)
            record = self._consumers.get(key)
            if record is None:
                continue
            closure.update(record.factor_ids)
            stack.extend(record.depends_on_consumers)
        return closure

    def snapshot_factor_versions(self, factor_ids: list[str], registry: EconomicFactorRegistry, *, as_of: str | None = None) -> dict:
        """Capture the latest available version/value per factor for result fingerprints."""
        snapshot = {}
        for factor_id in sorted(set(factor_ids)):
            observation = registry.as_of(factor_id, as_of) if as_of else registry.latest(factor_id)
            snapshot[factor_id] = {
                "version": observation.version if observation else None,
                "value": observation.value if observation else None,
                "available_at": observation.available_at if observation else None,
            }
        return snapshot

    def put_result(self, consumer_key: str, result: dict, registry: EconomicFactorRegistry, *, scenario: str = "baseline", as_of: str | None = None) -> dict:
        """Store a computed consumer result with its factor-version signature."""
        record = self._consumers.get(consumer_key)
        if record is None:
            raise ValidationError(f"unknown cache consumer: {consumer_key}")
        factor_ids = sorted(self._consumer_factor_closure(consumer_key))
        versions = self.snapshot_factor_versions(factor_ids, registry, as_of=as_of)
        signature = _signature({"scenario": scenario, "factor_versions": versions, "result": result})
        entry = {
            "consumer_key": consumer_key,
            "company_id": record.company_id,
            "scenario": scenario,
            "factor_versions": versions,
            "signature": signature,
            "result": result,
            "stale": False,
        }
        self._results[consumer_key] = entry
        self._history.setdefault(consumer_key, []).append(entry)
        return entry

    def get_result(self, consumer_key: str) -> dict | None:
        """Return a cached result only if it has not been invalidated."""
        entry = self._results.get(consumer_key)
        return entry if entry and not entry.get("stale") else None

    def invalidate_factor(self, factor_id: str, reason: str = "factor_updated") -> list[str]:
        """Invalidate all consumers transitively dependent on a factor, preserving unrelated entries."""
        dependent = sorted(key for key in self._consumers if factor_id in self._consumer_factor_closure(key))
        for key in dependent:
            entry = self._results.get(key)
            if entry:
                entry["stale"] = True
                entry["stale_reason"] = reason
                entry["stale_factor"] = factor_id
        self.invalidation_log.append({"factor_id": factor_id, "invalidated": dependent, "reason": reason})
        return dependent

    def record_factor_update(
        self, factor_id: str, registry: EconomicFactorRegistry, *, version: str, available_at: str, value: float | None, evidence_ids: list[str] | None = None, scenario: str = "baseline"
    ) -> dict:
        """Append a new factor version then invalidate only its downstream consumers."""
        registry.add_observation(
            factor_id,
            version=version,
            available_at=available_at,
            value=value,
            scenario=scenario,
            evidence_ids=evidence_ids or [],
            source={"provider": "dependency_cache_update"},
        )
        invalidated = self.invalidate_factor(factor_id)
        return {
            "factor_id": factor_id,
            "new_version": version,
            "available_at": available_at,
            "value": value,
            "invalidated_consumers": invalidated,
            "unaffected_consumers": sorted(key for key in self._consumers if key not in invalidated),
        }

    def replay_result(self, consumer_key: str, cutoff: str, registry: EconomicFactorRegistry, *, scenario: str = "baseline") -> dict:
        """Replay the latest recorded result whose factor versions match the point-in-time cutoff."""
        record = self._consumers.get(consumer_key)
        if record is None:
            raise ValidationError(f"unknown cache consumer: {consumer_key}")
        factor_ids = sorted(self._consumer_factor_closure(consumer_key))
        versions = self.snapshot_factor_versions(factor_ids, registry, as_of=cutoff)
        matches = [entry for entry in self._history.get(consumer_key, []) if entry.get("scenario") == scenario and entry.get("factor_versions") == versions]
        if matches:
            return {
                "status": "replayed",
                "consumer_key": consumer_key,
                "as_of": cutoff,
                "factor_versions": versions,
                "result": matches[-1]["result"],
                "signature": matches[-1]["signature"],
            }
        return {
            "status": "no_recorded_result_for_cutoff",
            "consumer_key": consumer_key,
            "as_of": cutoff,
            "factor_versions": versions,
            "available_recorded_versions": [
                {"signature": entry["signature"], "factor_versions": entry["factor_versions"], "scenario": entry["scenario"]} for entry in self._history.get(consumer_key, [])
            ],
        }

    def export(self) -> dict:
        """Return a serializable cache state with history and invalidation log."""
        return {
            "consumers": [self._consumers[key].to_dict() for key in sorted(self._consumers)],
            "results": {
                key: {
                    "scenario": entry["scenario"],
                    "signature": entry["signature"],
                    "factor_versions": entry["factor_versions"],
                    "stale": entry.get("stale", False),
                    "stale_reason": entry.get("stale_reason"),
                    "stale_factor": entry.get("stale_factor"),
                }
                for key, entry in sorted(self._results.items())
            },
            "history_counts": {key: len(value) for key, value in sorted(self._history.items())},
            "invalidation_log": list(self.invalidation_log),
        }
