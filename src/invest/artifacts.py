"""Deterministic hashing, timestamps, cost summaries and manifest helpers."""

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .errors import EvidenceError, ValidationError


def sha256_file(path: Path) -> str:
    """Return the SHA-256 hex digest of a file."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_json(path: Path, *, missing: str = "fixture") -> Any:
    """Load a JSON fixture, raising EvidenceError when the file is absent."""
    if not path.exists():
        raise EvidenceError(f"missing {missing}: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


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


def dedupe_and_sort(items: list, *, key_func, sort_key) -> list:
    """Deduplicate items by key and sort them deterministically."""
    unique = {}
    for item in items:
        unique[key_func(item)] = item
    return sorted(unique.values(), key=sort_key)


def build_core_payload(
    milestone: str,
    as_of: str,
    configuration: dict,
    formulas: dict,
    model_identifiers: dict,
    extra: dict | None = None,
) -> dict:
    """Build the deterministic core payload used for fingerprinting."""
    payload = {
        "milestone": milestone,
        "as_of": as_of,
        "configuration": configuration,
        "formulas": formulas,
        "model_identifiers": model_identifiers,
        "prompt_versions": {},
    }
    if extra:
        payload.update(extra)
    return payload


def report_envelope(
    *,
    title: str,
    milestone: str,
    run_id: str,
    as_of: str,
    diagnostics: list,
    costs: dict,
    manifest: dict,
    sections: dict,
) -> dict:
    """Build a report dictionary with common metadata fields."""
    report = {
        "title": title,
        "milestone": milestone,
        "run_id": run_id,
        "as_of": as_of,
        "currency": "EUR",
    }
    report.update(sections)
    report.update(
        {
            "diagnostics": diagnostics,
            "cost_summary": costs,
            "manifest": manifest,
        }
    )
    return report


def attach_replay_verification(
    replayed: dict,
    manifest: dict,
    source_fingerprint: str,
    diagnostic: str,
) -> dict:
    """Attach replay verification metadata and diagnostic to a replayed report."""
    replayed["diagnostics"].append(diagnostic)
    replayed["manifest"]["diagnostics"] = replayed["diagnostics"]
    replayed["manifest"]["replay_verification"] = {
        "source_run_id": manifest.get("run_id"),
        "source_fingerprint": source_fingerprint,
        "verified": True,
        "external_calls": 0,
        "input_digests_verified": True,
    }
    return replayed


def report_meta(
    manifest: dict,
    as_of: str,
    diagnostics: list,
    costs: dict,
) -> dict:
    """Return shared report envelope keyword arguments."""
    return {
        "run_id": manifest["run_id"],
        "as_of": as_of,
        "diagnostics": diagnostics,
        "costs": costs,
        "manifest": manifest,
    }


def prepare_replay(report: dict) -> tuple[dict, str, Any]:
    """Extract manifest, fingerprint and cutoff for a replay operation."""
    try:
        manifest = report["manifest"]
        report_fingerprint = manifest["fingerprint"]
        as_of = parse_iso(manifest["as_of"])
    except (KeyError, TypeError, ValueError) as exc:
        raise EvidenceError(f"invalid report for replay: {exc}") from exc
    return manifest, report_fingerprint, as_of
