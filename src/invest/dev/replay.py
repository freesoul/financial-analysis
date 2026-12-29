"""Lightweight development utilities: frozen-artifact replay, checkpoints, isolated-stage execution.

Milestone 7.3.5 development-workflow addendum. These helpers let a developer re-run a single downstream stage
against frozen production inputs WITHOUT re-acquiring provider data or calling the AI:

- ``regenerate_report``  — Markdown report from a frozen ``analyze`` report (zero external calls).
- ``regenerate_html``    — interactive structured HTML report from a frozen ``analyze`` report.
- ``recompute_valuation`` — re-run the valuation engine from frozen profile/assumptions/cost-of-capital, with
  optional assumption overrides (e.g. change revenue growth or margins) — zero external calls.
- ``rerun_redflags``      — re-run the deterministic red-flag engine on a frozen analysis result.
- ``save_checkpoint`` / ``load_checkpoint`` — versioned, fingerprint-guarded stage checkpoints for stage resume.

They are deliberately thin wrappers over the existing production functions rather than a parallel
implementation. Checkpoints always carry provenance (schema version, timestamp, config, input/output
fingerprints) and refuse to load when the inputs do not match the recorded provenance.
"""

# Deferred production imports keep invest.dev light and avoid import cycles; pylint: disable=import-outside-toplevel

from __future__ import annotations

import copy
import hashlib
import json
import os
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..artifacts import iso_utc

CHECKPOINT_SCHEMA_VERSION = 1


class CheckpointError(RuntimeError):
    """Raised when a checkpoint is missing, malformed, or incompatible with the requested inputs."""


def canonical_fingerprint(payload: Any) -> str:
    """Return a stable SHA-256 fingerprint over a JSON-serializable payload."""
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def _now_iso() -> str:
    """Return the current UTC time as an ISO-8601 Z-suffixed string."""
    return iso_utc(datetime.now(UTC))


@dataclass(frozen=True)
class Checkpoint:
    """A versioned, provenance-tagged intermediate production artifact."""

    stage: str
    schema_version: int
    created_at: str
    config: dict
    inputs_fingerprint: str
    output_fingerprint: str
    payload: dict

    def to_dict(self) -> dict:
        """Return the checkpoint as a plain JSON-serializable dict."""
        return {
            "stage": self.stage,
            "schema_version": self.schema_version,
            "created_at": self.created_at,
            "config": self.config,
            "inputs_fingerprint": self.inputs_fingerprint,
            "output_fingerprint": self.output_fingerprint,
            "payload": self.payload,
        }


def _checkpoint_path(root: Path, stage: str) -> Path:
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in stage)
    return Path(root) / f"{safe}.checkpoint.json"


def save_checkpoint(
    root: Path | str,
    stage: str,
    payload: dict,
    *,
    inputs_fingerprint: str,
    config: dict | None = None,
    schema_version: int = CHECKPOINT_SCHEMA_VERSION,
) -> Path:
    """Persist a stage checkpoint with provenance and fingerprints (atomic write)."""
    checkpoint = Checkpoint(
        stage=stage,
        schema_version=schema_version,
        created_at=_now_iso(),
        config=dict(config or {}),
        inputs_fingerprint=inputs_fingerprint,
        output_fingerprint=canonical_fingerprint(payload),
        payload=payload,
    )
    path = _checkpoint_path(Path(root), stage)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(checkpoint.to_dict(), sort_keys=True), encoding="utf-8")
    tmp.replace(path)
    return path


def load_checkpoint(
    root: Path | str,
    stage: str,
    *,
    expect_inputs_fingerprint: str | None = None,
    expect_schema_version: int = CHECKPOINT_SCHEMA_VERSION,
) -> Checkpoint:
    """Load a checkpoint, refusing silently-incompatible reuse.

    Raises ``CheckpointError`` if the file is missing/malformed, the schema version differs, the recorded
    output fingerprint does not match its payload (corruption/tampering), or (when supplied) the current
    inputs fingerprint differs from the recorded one.
    """
    path = _checkpoint_path(Path(root), stage)
    if not path.exists():
        raise CheckpointError(f"checkpoint not found for stage {stage!r}: {path}")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CheckpointError(f"checkpoint unreadable for stage {stage!r}: {exc}") from exc
    if int(raw.get("schema_version", -1)) != expect_schema_version:
        raise CheckpointError(f"checkpoint {stage!r} schema_version {raw.get('schema_version')} != expected {expect_schema_version}")
    payload = raw.get("payload")
    if not isinstance(payload, dict):
        raise CheckpointError(f"checkpoint {stage!r} has no payload dict")
    if canonical_fingerprint(payload) != raw.get("output_fingerprint"):
        raise CheckpointError(f"checkpoint {stage!r} payload does not match its recorded output fingerprint")
    if expect_inputs_fingerprint is not None and expect_inputs_fingerprint != raw.get("inputs_fingerprint"):
        raise CheckpointError(f"checkpoint {stage!r} inputs fingerprint mismatch: recorded {raw.get('inputs_fingerprint')} != current {expect_inputs_fingerprint}")
    return Checkpoint(
        stage=raw["stage"],
        schema_version=int(raw["schema_version"]),
        created_at=raw["created_at"],
        config=raw.get("config") or {},
        inputs_fingerprint=raw["inputs_fingerprint"],
        output_fingerprint=raw["output_fingerprint"],
        payload=payload,
    )


def load_analysis_report(path: Path | str) -> dict:
    """Load an exported report or the single result stored in a company cache."""
    report = json.loads(Path(path).read_text(encoding="utf-8"))
    if "results" not in report and isinstance(report.get("ticker"), str) and "financial_package" in report:
        return {"as_of": report.get("as_of"), "results": [report]}
    return report


def select_result(report: dict, ticker: str | None = None) -> dict:
    """Return the single result for ``ticker`` (or the sole result) from a frozen report."""
    results = report.get("results") or []
    if ticker:
        matches = [r for r in results if str(r.get("ticker", "")).upper() == ticker.upper()]
        if not matches:
            raise CheckpointError(f"ticker {ticker!r} not found in report")
        return matches[0]
    if len(results) != 1:
        raise CheckpointError(f"report has {len(results)} results; pass ticker to select one")
    return results[0]


def regenerate_report(report: dict) -> str:
    """Regenerate the Markdown report from a frozen report dict (zero external calls)."""
    from ..analysis.reporting import render_analysis_markdown

    return render_analysis_markdown(report.get("results") or [], report.get("errors"))


def regenerate_html(report: dict, *, title: str | None = None) -> str:
    """Regenerate the interactive HTML report from a frozen report dict (zero external calls)."""
    from ..reporting.research_html import render_analysis_html

    return render_analysis_html(report, title=title, errors=report.get("errors"))


def recompute_valuation(
    report: dict,
    *,
    ticker: str | None = None,
    assumption_overrides: dict[str, list[float]] | None = None,
) -> dict:
    """Re-run the valuation engine from a frozen ``analyze`` result with optional assumption overrides.

    Only the valuation stage is executed (no acquisition, no AI). ``assumption_overrides`` maps a forecast
    assumption metric (e.g. ``revenue_growth``) to a replacement value sequence; the length is adapted to
    the folded assumption's horizon. Returns ``{"base_value_per_share_before", "base_value_per_share_after",
    "valuation", "overrides"}``.
    """
    from ..valuation.revaluation import RevaluationError, recompute_analysis_valuation

    result = select_result(report, ticker)
    try:
        recomputed = recompute_analysis_valuation(result, assumption_overrides=assumption_overrides)
    except RevaluationError as exc:
        raise CheckpointError(str(exc)) from exc
    return {
        "ticker": result.get("ticker"),
        "base_value_per_share_before": recomputed.get("base_value_per_share_before"),
        "base_value_per_share_after": recomputed.get("base_value_per_share_after"),
        "overrides": recomputed.get("overrides") or {},
        "valuation": recomputed.get("valuation"),
    }


def rerun_redflags(report: dict, *, ticker: str | None = None) -> dict:
    """Re-run the deterministic red-flag engine on a frozen analysis result (zero external calls)."""
    from ..redflags.context_builder import attach_redflags_to_analysis

    result = select_result(report, ticker)
    return attach_redflags_to_analysis(result)
