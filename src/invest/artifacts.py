"""Deterministic hashing, timestamps, cost summaries and manifest helpers."""

import hashlib
import json
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .errors import EvidenceError, ValidationError


def sha256_file(path: Path) -> str:
    """Return the SHA-256 hex digest of a file."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sha256_text(text: str) -> str:
    """Return the SHA-256 hex digest of UTF-8 text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def file_digests(paths: Iterable[Path], *, root: Path, require_all: bool = False) -> dict[str, str]:
    """Return relative-path SHA-256 digests for existing files; ``require_all`` fails on gaps."""
    resolved = list(paths)
    if require_all:
        missing = next((path for path in resolved if not path.exists()), None)
        if missing is not None:
            raise FileNotFoundError(missing)
    return {str(path.relative_to(root)): sha256_file(path) for path in resolved if path.exists()}


def load_json(path: Path, *, missing: str = "fixture") -> Any:
    """Load a JSON fixture, raising EvidenceError when the file is absent."""
    if not path.exists():
        raise EvidenceError(f"missing {missing}: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def load_json_or(path: Path, default: Any) -> Any:
    """Load JSON from ``path`` when it exists, otherwise return ``default``."""
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return default


def write_json_atomic(
    path: Path,
    payload: Any,
    *,
    indent: int | None = 2,
    ensure_ascii: bool = False,
    sort_keys: bool = False,
) -> None:
    """Write JSON to a temporary sibling and atomically replace the destination."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=indent, ensure_ascii=ensure_ascii, sort_keys=sort_keys), encoding="utf-8")
    tmp.replace(path)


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


def iso_utc_optional(value: datetime | None) -> str | None:
    """Format an optional datetime as a UTC ISO-8601 string, preserving None."""
    return iso_utc(value) if value else None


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


def verify_digests(checks, message: str, *, require_exists: bool = True) -> None:
    """Verify ``(path, expected_digest, label)`` checks, failing on the first mismatch.

    ``message`` is formatted with the failing check's label as ``{name}``. With
    ``require_exists`` false, a missing path propagates ``sha256_file``'s error
    instead of the mismatch error (preserving the original per-case behaviour).
    """
    for path, expected, label in checks:
        if require_exists and not Path(path).exists():
            raise EvidenceError(message.format(name=label))
        if sha256_file(Path(path)) != expected:
            raise EvidenceError(message.format(name=label))


def verify_relative_digests(expected: dict, base: Path, *, message: str, parent_prefixes: tuple[str, ...] = ()) -> None:
    """Verify manifest digests keyed by paths relative to ``base`` (or its parent for prefixed keys)."""
    verify_digests(
        ((base.parent / relative if relative.startswith(parent_prefixes) else base / relative, digest, relative) for relative, digest in expected.items()),
        message,
    )


def replay_report(report: dict, rebuild, *, diagnostic: str, fingerprint_subject: str, verify=None) -> dict:
    """Verify digests, rebuild via ``rebuild(as_of, manifest)``, and check the fingerprint."""
    manifest, fingerprint, as_of = prepare_replay(report)
    if verify is not None:
        verify(manifest)
    replayed = rebuild(as_of, manifest)
    if replayed["manifest"]["fingerprint"] != fingerprint:
        raise EvidenceError(f"replay fingerprint mismatch: recomputed {fingerprint_subject} differs from manifest")
    return attach_replay_verification(replayed, manifest, fingerprint, diagnostic)
