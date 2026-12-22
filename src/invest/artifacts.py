"""Deterministic hashing, timestamps, cost summaries and manifest helpers."""

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .errors import ValidationError


def sha256_file(path: Path) -> str:
    """Return the SHA-256 hex digest of a file."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def canonical_json(payload: Any) -> str:
    """Serialize a payload as deterministic compact JSON."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def fingerprint(payload: dict) -> str:
    """Return a deterministic SHA-256 fingerprint for a payload."""
    return hashlib.sha256(canonical_json(payload).encode()).hexdigest()


def parse_iso(value: str) -> datetime:
    """Parse an ISO-8601 timestamp into UTC."""
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValidationError("timestamp requires an explicit timezone")
    return parsed.astimezone(UTC)


def iso_utc(value: datetime) -> str:
    """Format a datetime as a UTC ISO-8601 string."""
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def cost_summary(
    *,
    external_calls: int = 0,
    cache_hits: int = 0,
    replay: bool = False,
    recorded_probe_retrieved_at: str | None = None,
) -> dict:
    """Return a standard zero-cost summary for offline and recorded runs."""
    summary = {
        "external_calls": external_calls,
        "cache_hits": cache_hits,
        "paid_provider_calls": 0,
        "ai_calls": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "estimated_cost_eur": 0.0,
        "budget_cap_eur": 50.0,
        "replay": replay,
    }
    if recorded_probe_retrieved_at is not None:
        summary["recorded_probe_retrieved_at"] = recorded_probe_retrieved_at
    return summary


def manifest_from_core(
    core_payload: dict,
    *,
    run_prefix: str,
    timestamps: dict,
    costs: dict,
    diagnostics: list,
    skipped: list,
    rights: str,
    extra: dict | None = None,
) -> dict:
    """Build a manifest from a deterministic core payload and case extras."""
    manifest_fingerprint = fingerprint(core_payload)
    manifest = {
        "manifest_version": 1,
        "milestone": core_payload["milestone"],
        "run_id": f"{run_prefix}-{manifest_fingerprint[:12]}",
        "fingerprint": manifest_fingerprint,
        "as_of": core_payload["as_of"],
        "reporting_currency": "EUR",
        "scenario": "base",
        "offline": True,
        "configuration": core_payload["configuration"],
        "timestamps": timestamps,
        "formulas": core_payload["formulas"],
        "model_identifiers": core_payload["model_identifiers"],
        "prompt_versions": {},
        "costs": costs,
        "errors": [],
        "diagnostics": diagnostics,
        "skipped": skipped,
        "rights": rights,
    }
    if extra:
        manifest.update(extra)
    return manifest
