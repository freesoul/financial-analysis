"""Milestone 7.2E-G — investment thesis monitoring.

A persistent, per-issuer thesis records rationale, counter-thesis, valuation assumptions,
expected developments, dependencies, competitive advantages, management expectations, critical
financial thresholds, falsifiable assumptions, monitoring indicators and invalidation
conditions. User-authored and AI-generated theses are stored with distinct origins and never
rewritten — updates append a new dated revision. On each update the new evidence is compared to
the original thesis and the evolution is classified:

* strengthened / intact / under_pressure / partially_invalidated / invalidated /
  insufficient_evidence.

The module also distinguishes, using price and fundamental evidence:
* ``price_down_fundamentals_intact``
* ``price_down_thesis_deteriorated``
* ``price_up_overheated``
* ``improved_fundamentals_justify_higher_value``
* ``discount_rate_driven``

and produces a human-readable ``material_changes`` explanation.
"""
# pylint: disable=missing-function-docstring, missing-class-docstring, import-outside-toplevel, too-many-arguments, too-few-public-methods, too-many-instance-attributes, too-many-boolean-expressions, invalid-name, redefined-outer-name, chained-comparison, unused-argument, too-many-return-statements, line-too-long

from __future__ import annotations

import json
from pathlib import Path

from .models import ClaimCategory, Materiality, Severity, Status

EVOLUTION_STATES = ("strengthened", "intact", "under_pressure", "partially_invalidated", "invalidated", "insufficient_evidence")


def _load(path: Path) -> dict:
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"schema": 1, "issuers": {}}


def _save(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def create_thesis(path: Path, thesis: dict) -> dict:
    """Create a new thesis revision. ``thesis`` must include issuer_id, origin, rationale, as_of.

    Origin is preserved: ``user`` vs ``ai`` theses are flagged and never merged/overwritten. A
    new creation appends a revision (history is append-only).
    """
    if thesis.get("origin") not in ("user", "ai"):
        raise ValueError("thesis origin must be 'user' or 'ai'")
    for key in ("issuer_id", "rationale", "as_of"):
        if not thesis.get(key):
            raise ValueError(f"thesis requires {key}")
    data = _load(path)
    issuer = data["issuers"].setdefault(thesis["issuer_id"], {"revisions": []})
    revision = {
        "as_of": thesis["as_of"],
        "origin": thesis["origin"],
        "rationale": thesis["rationale"],
        "counter_thesis": thesis.get("counter_thesis", ""),
        "valuation_assumptions": thesis.get("valuation_assumptions", {}),
        "expected_developments": thesis.get("expected_developments", []),
        "dependencies": thesis.get("dependencies", []),
        "competitive_advantages": thesis.get("competitive_advantages", []),
        "management_expectations": thesis.get("management_expectations", []),
        "critical_thresholds": thesis.get("critical_thresholds", {}),
        "falsifiable_assumptions": thesis.get("falsifiable_assumptions", []),
        "monitoring_indicators": thesis.get("monitoring_indicators", []),
        "invalidation_conditions": thesis.get("invalidation_conditions", []),
    }
    issuer["revisions"].append(revision)
    _save(path, data)
    return revision


def latest_thesis(path: Path, issuer_id: str, *, origin: str | None = None) -> dict | None:
    data = _load(path)
    revs = (data["issuers"].get(issuer_id) or {}).get("revisions") or []
    if origin:
        revs = [r for r in revs if r.get("origin") == origin]
    return revs[-1] if revs else None


def thesis_history(path: Path, issuer_id: str) -> list[dict]:
    data = _load(path)
    revs = (data["issuers"].get(issuer_id) or {}).get("revisions") or []
    return [rev for rev in revs if rev.get("origin") in ("user", "ai")]


def append_evidence_snapshot(path: Path, issuer_id: str, snapshot: dict, *, as_of: str) -> dict:
    """Append a dated evidence snapshot (append-only; never rewrites thesis history).

    Snapshots share the append-only revision chain but are tagged ``origin="evidence"`` so they
    are not mistaken for thesis revisions by :func:`thesis_history`. Repeated monitoring calls can
    therefore compare the current evidence to the previous dated snapshot without hindsight.
    """
    data = _load(path)
    issuer = data["issuers"].setdefault(issuer_id, {"revisions": []})
    revision = {"as_of": as_of, "origin": "evidence", "evidence_basis": snapshot}
    issuer["revisions"].append(revision)
    _save(path, data)
    return revision


def latest_evidence_snapshot(path: Path, issuer_id: str, *, before: str | None = None) -> dict | None:
    data = _load(path)
    revs = (data["issuers"].get(issuer_id) or {}).get("revisions") or []
    snaps = [rev for rev in revs if rev.get("origin") == "evidence"]
    if before:
        snaps = [rev for rev in snaps if str(rev.get("as_of")) < str(before)]
    return snaps[-1].get("evidence_basis") if snaps else None


def assess_thesis(original: dict, evidence: dict) -> dict:
    """Compare current evidence to the original thesis and classify evolution.

    ``evidence`` keys (all optional):
      - ``invalidated_conditions_met``: list of thesis invalidation conditions that are met.
      - ``falsified_assumptions``: list of falsifiable assumptions now shown false.
      - ``confirmed_assumptions``: list of falsifiable assumptions now confirmed.
      - ``critical_threshold_breaches``: list of breached critical thresholds.
      - ``fundamentals_change``: -1 (deteriorated), 0 (intact), +1 (improved).
      - ``price_change``: fractional price move since thesis.
      - ``discount_rate_change``: fractional change in the applicable discount rate.
      - ``implied_value_change``: fractional change in estimate of intrinsic value.

    Returns evolution state, the price-vs-fundamental classification and material changes.
    """
    invalidated = list(evidence.get("invalidated_conditions_met") or [])
    falsified = list(evidence.get("falsified_assumptions") or [])
    confirmed = list(evidence.get("confirmed_assumptions") or [])
    breaches = list(evidence.get("critical_threshold_breaches") or [])
    fundamentals = evidence.get("fundamentals_change")
    price_change = evidence.get("price_change")
    discount_change = evidence.get("discount_rate_change", 0.0) or 0.0
    value_change = evidence.get("implied_value_change")

    evidence_present = any(v is not None for v in (fundamentals, price_change, value_change)) or bool(invalidated or falsified or confirmed or breaches)

    state = "insufficient_evidence"
    if evidence_present:
        if invalidated or breaches:
            state = "invalidated" if (len(invalidated) >= 1 and (falsified or breaches)) or len(breaches) >= 2 else "partially_invalidated"
        elif falsified and not confirmed:
            state = "invalidated" if len(falsified) >= 2 else "partially_invalidated"
        elif falsified:
            state = "under_pressure"
        elif fundamentals is not None and fundamentals > 0 and not falsified:
            state = "strengthened" if confirmed else "intact"
        elif fundamentals is not None and fundamentals < 0:
            state = "under_pressure"
        elif confirmed:
            state = "strengthened"
        else:
            state = "intact"

    classification = _price_vs_fundamentals(price_change, fundamentals, discount_change, value_change)
    material = []
    if invalidated:
        material.append(f"Invalidation conditions met: {', '.join(map(str, invalidated))}")
    if breaches:
        material.append(f"Critical thresholds breached: {', '.join(map(str, breaches))}")
    if falsified:
        material.append(f"Falsified assumptions: {', '.join(map(str, falsified))}")
    if confirmed:
        material.append(f"Confirmed assumptions: {', '.join(map(str, confirmed))}")
    if fundamentals is not None:
        material.append({1: "Fundamentals improved", 0: "Fundamentals intact", -1: "Fundamentals deteriorated"}.get(fundamentals, "Fundamentals unchanged"))
    if classification:
        material.append(f"Price-vs-fundamental: {classification}")
    return {
        "evolution": state,
        "price_vs_fundamentals": classification,
        "material_changes": material,
        "origin": original.get("origin"),
        "confidence": "medium" if evidence_present else "low",
        "claim_category": ClaimCategory.ESTIMATE.value if evidence_present else ClaimCategory.UNKNOWN.value,
    }


def _price_vs_fundamentals(price_change, fundamentals, discount_change, value_change):
    if price_change is None:
        return None
    down = price_change < 0
    if down and fundamentals is not None and fundamentals >= 0:
        return "price_down_fundamentals_intact"
    if down and fundamentals is not None and fundamentals < 0:
        return "price_down_thesis_deteriorated"
    if not down:
        # Price up: distinguish justified by improved fundamentals, discount-rate driven, or overheated.
        if value_change is not None and price_change > value_change + 0.10:
            return "price_up_overheated"
        if discount_change < 0 and value_change is not None and abs(price_change - value_change) <= 0.10:
            return "discount_rate_driven"
        if fundamentals is not None and fundamentals > 0:
            return "improved_fundamentals_justify_higher_value"
        return "price_up_unclassified"
    return None


def thesis_finding(issuer_id: str, assessment: dict) -> dict:
    """Convert an assessment into a finding-like dict for portfolio/CLI aggregation."""
    state = assessment["evolution"]
    sev = {
        "invalidated": Severity.CRITICAL,
        "partially_invalidated": Severity.HIGH,
        "under_pressure": Severity.MEDIUM,
        "insufficient_evidence": Severity.NONE,
        "intact": Severity.NONE,
        "strengthened": Severity.NONE,
    }.get(state, Severity.NONE)
    status = {
        "invalidated": Status.CRITICAL,
        "partially_invalidated": Status.SERIOUS,
        "under_pressure": Status.WARNING,
        "insufficient_evidence": Status.UNKNOWN,
        "intact": Status.CLEAR,
        "strengthened": Status.CLEAR,
    }.get(state, Status.UNKNOWN)
    return {
        "finding_id": f"RF-THESIS-{issuer_id}",
        "issuer_id": issuer_id,
        "rule_id": "THESIS_MONITORING",
        "category": "investment_thesis",
        "subcategory": state,
        "status": status.value,
        "severity": sev.value,
        "confidence": assessment.get("confidence", "medium"),
        "materiality": Materiality.HIGH.value if sev in (Severity.HIGH, Severity.CRITICAL) else Materiality.MEDIUM.value,
        "claim_category": assessment.get("claim_category", "estimate"),
        "statement": f"Thesis {state}" + (f"; {assessment['price_vs_fundamentals']}" if assessment.get("price_vs_fundamentals") else ""),
        "material_changes": assessment.get("material_changes", []),
        "origin": assessment.get("origin"),
    }
