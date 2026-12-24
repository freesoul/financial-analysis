# pylint: disable=cell-var-from-loop,consider-using-enumerate,expression-not-assigned,import-outside-toplevel,line-too-long,missing-function-docstring,redefined-outer-name,too-many-arguments,too-many-branches,too-many-locals,too-many-return-statements,too-many-statements,unused-argument,use-maxsplit-arg
"""Milestone 7.3A-3b — explicit dated analyst-review decisions.

A model must never clear its own critical finding or partial-coverage block merely to make an
investment eligible.  Analyst-review decisions are therefore stored separately, are explicit
(issuer + action + rationale + evidence), dated, expiring and versioned, and are recorded as
``analyst`` origin.  AI-originated decisions are rejected for eligibility upgrades.

The store is append-only JSON; expired or superseded decisions never apply.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

DEFAULT_DECISIONS_FILE = Path(".cache/redflags/review_decisions.json")
UPGRADE_ACTIONS = {"increase_existing_position", "open_new_position", "valuation_driven_optimization", "mandatory_manual_review"}


def _now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def load_decisions(path: str | Path | None = None) -> list[dict]:
    target = Path(path) if path else DEFAULT_DECISIONS_FILE
    if not target.is_file():
        return []
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if isinstance(payload, dict):
        return list(payload.get("decisions") or [])
    return list(payload or [])


def save_decisions(decisions: list[dict], path: str | Path | None = None) -> Path:
    target = Path(path) if path else DEFAULT_DECISIONS_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps({"decisions": decisions, "updated_at": _now()}, indent=2, sort_keys=True), encoding="utf-8")
    return target


def _validate(decision: dict) -> list[str]:
    errors = []
    if not decision.get("issuer_id"):
        errors.append("issuer_id is required")
    if decision.get("action") not in UPGRADE_ACTIONS:
        errors.append(f"action must be one of {sorted(UPGRADE_ACTIONS)}")
    if not decision.get("analyst"):
        errors.append("an explicit analyst identifier is required")
    if not decision.get("rationale"):
        errors.append("a rationale is required")
    if not decision.get("evidence_ids"):
        errors.append("at least one evidence id is required")
    if not decision.get("expires_at"):
        errors.append("an expiration date is required")
    origin = str(decision.get("origin") or "analyst")
    if origin == "ai":
        errors.append("AI-originated decisions cannot upgrade eligibility")
    return errors


def record_decision(
    decision: dict,
    *,
    path: str | Path | None = None,
    invalidation_conditions: list[str] | None = None,
) -> dict:
    """Append a validated analyst-review decision. Returns a record with a decision id."""
    errors = _validate(decision)
    if errors:
        return {"status": "rejected", "errors": errors}
    decisions = load_decisions(path)
    decision_id = decision.get("decision_id") or f"review_{len(decisions) + 1:04d}_{decision['issuer_id']}_{decision['action']}"
    record = {
        "decision_id": decision_id,
        "issuer_id": decision["issuer_id"],
        "action": decision["action"],
        "analyst": decision["analyst"],
        "origin": decision.get("origin") or "analyst",
        "rationale": decision["rationale"],
        "evidence_ids": list(decision["evidence_ids"]),
        "decided_at": decision.get("decided_at") or _now(),
        "expires_at": decision["expires_at"],
        "invalidation_conditions": invalidation_conditions or decision.get("invalidation_conditions") or [],
        "conditions": decision.get("conditions") or [],
        "supersedes": decision.get("supersedes"),
    }
    decisions.append(record)
    save_decisions(decisions, path)
    return {"status": "recorded", "decision": record}


def decisions_for_issuer(decisions: list[dict], issuer_id: str, *, as_of: str | None = None) -> list[dict]:
    """Return unexpired decisions for an issuer, annotated for the current as-of."""
    as_of = str(as_of or "")[:10]
    out = []
    for decision in decisions or []:
        if decision.get("issuer_id") != issuer_id:
            continue
        expires = str(decision.get("expires_at") or "")[:10]
        expired = bool(expires and as_of and expires < as_of)
        superseded = any(other.get("supersedes") == decision.get("decision_id") for other in decisions or [])
        # Every loaded decision is re-validated before it can apply: a malformed or manipulated file
        # (missing expiry, evidence, analyst, or AI origin) can never clear an eligibility block.
        invalid = _validate(decision)
        out.append({**decision, "expired": expired, "validation_errors": invalid, "rejected": expired or superseded or bool(invalid)})
    return out


__all__ = [
    "DEFAULT_DECISIONS_FILE",
    "UPGRADE_ACTIONS",
    "decisions_for_issuer",
    "load_decisions",
    "record_decision",
    "save_decisions",
]
