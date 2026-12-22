"""Dated event timeline and duration scenarios."""

import json
from datetime import date, datetime
from pathlib import Path

from ..artifacts import iso_utc
from ..errors import EvidenceError
from .model import DurationBranch, event_duration_metrics


def load_event_fixture(path: Path) -> dict:
    """Load a recorded event timeline fixture."""
    if not path.exists():
        raise EvidenceError(f"missing event fixture: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def build_event_duration_conditions(fixtures: Path, as_of: datetime) -> dict:
    """Build event timeline and unweighted duration scenarios at cutoff."""
    event_fixture = load_event_fixture(fixtures / "conditions" / "event_federal_register.json")
    event = event_fixture["event"]
    documents = event["documents"]
    start_document = min(documents, key=lambda doc: doc["publication_date"])
    start_date = date.fromisoformat(start_document["publication_date"])
    elapsed_months = max(0.0, (as_of.date() - start_date).days / 30.4375)
    branches = [
        DurationBranch(24.0, 1.0, "resolution scenario at month 24 from start"),
        DurationBranch(30.0, 1.0, "resolution scenario at month 30 from start"),
        DurationBranch(36.0, 1.0, "resolution scenario at month 36 from start"),
    ]
    metrics = event_duration_metrics(
        branches,
        horizons=(1.0, 3.0, 6.0, 12.0),
        survived_months=elapsed_months,
    )
    return {
        "as_of": iso_utc(as_of),
        "event_id": event["event_id"],
        "name": event["name"],
        "jurisdiction": event["jurisdiction"],
        "product_scope": event["product_scope"],
        "event_start_date": start_date.isoformat(),
        "event_age_months": elapsed_months,
        "status": "active_amended",
        "timeline": documents,
        "duration_model": metrics,
        "probability_basis": (
            "Unweighted labelled resolution scenarios, not calibrated probabilities; "
            "weights are deliberately equal rather than unsupported judgments."
        ),
        "revision_rule": (
            "If the event survives beyond a horizon, remove resolved branches and renormalize "
            "the remaining weights; retain prior versions for calibration review."
        ),
        "uncertainty": {
            "range_months": metrics["range_months"],
            "basis": "unweighted_resolution_scenarios",
        },
        "falsifiers": [
            "official repeal, suspension or replacement agreement",
            "court order invalidating the measure",
            "Commerce/ITC scope removal or exemption materially reducing covered trade",
        ],
        "sources": event_fixture["provider_metadata"],
        "limitations": [
            (
                "Event start uses the Federal Register publication date; effective dates are not "
                "uniformly present in the metadata (the September rule has an explicit effective date)."
            ),
            "This release models duration only; it does not estimate tariff incidence or company exposure.",
        ],
    }
