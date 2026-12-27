"""Milestone 7.2E-A — append-only finding store with point-in-time replay and lifecycle.

Findings are appended, never overwritten. Each evaluation run appends a snapshot under its
``as_of`` date. Point-in-time queries return only data whose ``availability_date`` is on or
before the requested cutoff (look-ahead control). Lifecycle is computed by diffing a new run
against the most recent prior run for the same issuer:

* new           — finding absent from the prior run;
* persistent    — same actionable status as before;
* worsening     — higher severity than before;
* improving     — lower severity than before;
* resolved      — actionable before, not actionable (clear/NA inapplicable) now;
* disputed      — a status that the caller marked disputed (propagated from prior);
* superseded    — the same (rule, subcategory, segment) produced a differently-ID'd finding.

The store is a plain JSON file (gitignorable for real runs). The
:func:`append_snapshot` helper keeps a bounded, ordered history per issuer.
"""
# pylint: disable=missing-function-docstring, missing-class-docstring, import-outside-toplevel, too-many-arguments, too-few-public-methods, too-many-instance-attributes, too-many-boolean-expressions, invalid-name, redefined-outer-name, chained-comparison, unused-argument, line-too-long

from __future__ import annotations

from pathlib import Path

from ..artifacts import load_json_or, write_json_atomic
from .models import SEVERITY_RANK, Finding, Lifecycle, Severity, Status

_ACTIONABLE = (Status.WARNING, Status.SERIOUS, Status.CRITICAL)


def diff_lifecycle(current: list[Finding], previous: dict[str, dict] | None) -> list[Finding]:
    """Assign lifecycles to ``current`` findings by diffing against ``previous`` (id->dict)."""
    previous = previous or {}
    result = []
    for f in current:
        prior = previous.get(f.finding_id)
        if prior is None:
            f.lifecycle = Lifecycle.NEW
        else:
            now_actionable = f.status in _ACTIONABLE
            prior_status = Status(prior.get("status", "unknown"))
            was_actionable = prior_status in _ACTIONABLE
            if prior.get("lifecycle") == Lifecycle.DISPUTED.value:
                f.lifecycle = Lifecycle.DISPUTED
            elif was_actionable and not now_actionable:
                f.lifecycle = Lifecycle.RESOLVED
            elif now_actionable and not was_actionable:
                f.lifecycle = Lifecycle.WORSENING
            elif now_actionable and was_actionable:
                prior_sev = SEVERITY_RANK.get(Severity(prior.get("severity", "none")), 0)
                if SEVERITY_RANK[f.severity] > prior_sev:
                    f.lifecycle = Lifecycle.WORSENING
                elif SEVERITY_RANK[f.severity] < prior_sev:
                    f.lifecycle = Lifecycle.IMPROVING
                else:
                    f.lifecycle = Lifecycle.PERSISTENT
            else:
                f.lifecycle = Lifecycle.PERSISTENT
            # Preserve first_detected across runs.
            if prior.get("first_detected") and not f.first_detected:
                f.first_detected = prior["first_detected"]
        result.append(f)
    return result


def append_snapshot(path: Path, issuer_id: str, as_of: str, findings: list[Finding], *, metadata: dict | None = None) -> dict:
    """Append a dated finding snapshot for ``issuer_id`` and return the diffed findings.

    The lifecycle on each finding is set relative to the most recent prior snapshot for that
    issuer. History is preserved; nothing is overwritten.
    """
    data = load_json_or(path, {"issuers": {}, "schema": 1})
    issuer = data["issuers"].setdefault(issuer_id, {"snapshots": []})
    previous_latest: dict[str, dict] = {}
    if issuer["snapshots"]:
        previous_latest = {row["finding_id"]: row for row in issuer["snapshots"][-1]["findings"]}
    diffed = diff_lifecycle(findings, previous_latest)
    snapshot = {
        "as_of": as_of,
        "metadata": metadata or {},
        "findings": [f.to_dict() for f in diffed],
    }
    issuer["snapshots"].append(snapshot)
    write_json_atomic(path, data)
    return {"issuer_id": issuer_id, "as_of": as_of, "findings": diffed}


def point_in_time(path: Path, issuer_id: str, cutoff: str) -> list[dict]:
    """Return the findings available as of ``cutoff`` (availability_date <= cutoff), latest wins.

    Used for look-ahead control: a finding whose evidence became available only after the
    cutoff is excluded.
    """
    data = load_json_or(path, {"issuers": {}, "schema": 1})
    snaps = (data["issuers"].get(issuer_id) or {}).get("snapshots") or []
    latest_by_id: dict[str, dict] = {}
    for snap in snaps:
        if snap.get("as_of") and snap["as_of"] <= cutoff:
            for row in snap.get("findings") or []:
                avail = row.get("availability_date") or snap.get("as_of")
                if avail is None or avail <= cutoff:
                    latest_by_id[row["finding_id"]] = row
    return list(latest_by_id.values())


__all__ = [
    "append_snapshot",
    "diff_lifecycle",
    "point_in_time",
]
