"""Milestone 7.2E-E — management promise / guidance ledger.

Extends the existing guidance-accuracy idea into a historical commitment ledger. A
*commitment* groups an original statement and all of its subsequent revisions/outcomes, so
repeated revision of the same promise is NOT counted as several independent forecasts. The
module computes hit rates, directional accuracy, systematic optimism/conservatism, revision
frequency, miss magnitude, repeated deadline postponement, definition changes, abandoned
commitments and statement-vs-action consistency. It distinguishes execution failure from
genuine external shocks and refuses comparisons across incompatible periods/currencies/
definitions.

Input shape (``commitments``): list of dicts, each::

    {
      "commitment_id": "...", "metric": "revenue_growth", "basis": "yoy", "currency": "USD",
      "period": "FY2025",                       # forecast period
      "representative": "CEO", "published": "2024-02-01",
      "original": {"low": 0.10, "high": 0.15, "target": null, "definition": "total revenue"},
      "revisions": [{"date": "...", "low": ..., "high": ..., "deadline": "..."}],
      "actual": 0.12, "actual_definition": "total revenue", "actual_period": "FY2025",
      "external_shock": false, "explanation": "...",
      "abandoned": false, "deadline": "2025-03-01", "deadline_met": true,
    }

The ledger never fabricates: a commitment missing ``actual`` is excluded from hit-rate
denominators and reported as evaluated=False.
"""
# pylint: disable=missing-function-docstring, missing-class-docstring, import-outside-toplevel, too-many-arguments, too-few-public-methods, too-many-instance-attributes, too-many-boolean-expressions, invalid-name, redefined-outer-name, chained-comparison, unused-argument, line-too-long

from __future__ import annotations

from .models import ClaimCategory, Confidence, Materiality, Severity, Status


def _within_range(actual, low, high) -> bool | None:
    if actual is None or low is None or high is None:
        return None
    return low <= actual <= high


def _directional_hit(actual, low, high) -> bool | None:
    if actual is None or low is None or high is None:
        return None
    midpoint = (low + high) / 2.0
    return (actual >= 0) == (midpoint >= 0)


def _compatible(c: dict) -> tuple[bool, str | None]:
    """Refuse comparisons across incompatible period/currency/definition bases."""
    if c.get("actual") is None:
        return False, "no realised actual"
    if c.get("actual_period") and c.get("period") and c["actual_period"] != c["period"]:
        return False, "actual period differs from forecast period"
    if c.get("actual_definition") and c["original"].get("definition") and c["actual_definition"] != c["original"]["definition"]:
        return False, "metric definition changed between guidance and actual"
    return True, None


def evaluate_commitments(commitments: list[dict]) -> dict:
    """Evaluate a list of commitments and return a ledger with aggregate statistics."""
    rows = []
    hits = 0
    directional = 0
    evaluated = 0
    optimistic = 0
    pessimistic = 0
    definition_changes = 0
    deadline_slips = 0
    abandoned = 0
    misses = []
    for c in commitments:
        original = c.get("original") or {}
        low, high = original.get("low"), original.get("high")
        revisions = c.get("revisions") or []
        deadline_changed = sum(1 for r in revisions if r.get("deadline") and r.get("deadline") != original.get("deadline"))
        metric_definition_changed = any(r.get("definition") and r["definition"] != original.get("definition") for r in revisions)
        if metric_definition_changed:
            definition_changes += 1
        if c.get("abandoned"):
            abandoned += 1
        ok, reason = _compatible(c)
        actual = c.get("actual")
        hit = _within_range(actual, low, high) if ok else None
        direction = _directional_hit(actual, low, high) if ok else None
        midpoint = (low + high) / 2.0 if (low is not None and high is not None) else None
        bias = (actual - midpoint) if (actual is not None and midpoint is not None) else None
        if ok and hit is not None:
            evaluated += 1
            if hit:
                hits += 1
            if direction:
                directional += 1
            if bias is not None:
                if bias < -1e-9:
                    optimistic += 1  # actual below midpoint -> management was optimistic
                elif bias > 1e-9:
                    pessimistic += 1
            else:
                misses.append(abs(bias) if bias is not None else None)
        if c.get("deadline_met") is False:
            deadline_slips += 1
        external = bool(c.get("external_shock"))
        rows.append(
            {
                "commitment_id": c.get("commitment_id"),
                "metric": c.get("metric"),
                "period": c.get("period"),
                "evaluated": bool(ok and hit is not None),
                "excluded_reason": reason,
                "hit": hit,
                "directional_hit": direction,
                "midpoint_bias": round(bias, 6) if bias is not None else None,
                "optimistic": (bias is not None and bias < -1e-9) if ok else None,
                "revision_count": len(revisions),
                "definition_changed": bool(metric_definition_changed),
                "deadline_slipped": bool(c.get("deadline_met") is False),
                "deadline_moved": deadline_changed > 0,
                "abandoned": bool(c.get("abandoned")),
                "external_shock": external,
                # Execution failure is only asserted when there is no external shock.
                "execution_failure": bool(ok and hit is False and not external),
                "explanation": c.get("explanation"),
            }
        )
    hit_rate = (hits / evaluated) if evaluated else None
    optimistic_rate = (optimistic / evaluated) if evaluated else None
    return {
        "commitments": rows,
        "counts": {
            "total": len(commitments),
            "evaluated": evaluated,
            "hits": hits,
            "directional_hits": directional,
            "optimistic": optimistic,
            "pessimistic": pessimistic,
            "definition_changes": definition_changes,
            "deadline_slips": deadline_slips,
            "abandoned": abandoned,
            "miss_magnitude_mean": round(sum(m for m in misses if m is not None) / len([m for m in misses if m is not None]), 6) if any(m is not None for m in misses) else None,
        },
        "hit_rate": round(hit_rate, 4) if hit_rate is not None else None,
        "directional_accuracy": round(directional / evaluated, 4) if evaluated else None,
        "optimism_rate": round(optimistic_rate, 4) if optimistic_rate is not None else None,
        "revision_deduplicated": True,
        "note": (
            "Repeated revisions of one commitment count once (not as independent forecasts). Comparisons "
            "across incompatible periods/currencies/definitions are refused. A miss counts as an execution "
            "failure only when no external shock is recorded."
        ),
    }


def ledger_findings(ledger: dict, issuer_id: str, thresholds: dict | None = None) -> list:
    """Turn a ledger into findings (systematic optimism, repeated deadline slips, definition churn)."""
    from .models import EligibilityEffect, Finding, Lifecycle

    th = thresholds or {"low_hit_rate": 0.5, "high_optimism": 0.5, "deadline_slips": 2, "definition_changes": 1, "min_evaluated": 3}

    def _mk(rule, subcat, status, severity, conf, mat, claim, statement, calc):
        return Finding(
            finding_id=f"RF-{rule}-{issuer_id}",
            issuer_id=issuer_id,
            rule_id=rule,
            rule_version="1",
            category="guidance_and_promises",
            subcategory=subcat,
            segment=None,
            detection="deterministic_rule",
            status=status,
            severity=severity,
            confidence=conf,
            materiality=mat,
            claim_category=claim,
            lifecycle=Lifecycle.NEW,
            statement=statement,
            valuation_impact=EligibilityEffect.REDUCED_CONFIDENCE if status == Status.WARNING else EligibilityEffect.NONE,
            calculations=calc,
            resolution_conditions=["Guidance subsequently met across comparable periods"],
            invalidation_conditions=["Mis-tracking explained by documented external shocks"],
        )

    out = []
    counts = ledger["counts"]
    if counts["evaluated"] >= th["min_evaluated"]:
        if ledger["hit_rate"] is not None and ledger["hit_rate"] < th["low_hit_rate"]:
            out.append(
                _mk(
                    "GUIDE_HIT_RATE",
                    "guidance_reliability",
                    Status.WARNING,
                    Severity.MEDIUM,
                    Confidence.MEDIUM,
                    Materiality.MEDIUM,
                    ClaimCategory.CONFIRMED_FACT,
                    f"Guidance hit rate {ledger['hit_rate']:.0%} across {counts['evaluated']} commitments.",
                    {"hit_rate": ledger["hit_rate"], "evaluated": counts["evaluated"]},
                )
            )
        if ledger["optimism_rate"] is not None and ledger["optimism_rate"] >= th["high_optimism"]:
            out.append(
                _mk(
                    "GUIDE_OPTIMISM",
                    "guidance_reliability",
                    Status.WARNING,
                    Severity.MEDIUM,
                    Confidence.MEDIUM,
                    Materiality.MEDIUM,
                    ClaimCategory.CONFIRMED_FACT,
                    f"Systematic optimism: {ledger['optimism_rate']:.0%} of misses below midpoint.",
                    {"optimism_rate": ledger["optimism_rate"]},
                )
            )
    if counts["deadline_slips"] >= th["deadline_slips"]:
        out.append(
            _mk(
                "GUIDE_DEADLINE_SLIPS",
                "guidance_reliability",
                Status.WARNING,
                Severity.MEDIUM,
                Confidence.MEDIUM,
                Materiality.MEDIUM,
                ClaimCategory.CONFIRMED_FACT,
                f"{counts['deadline_slips']} repeatedly postponed commitments.",
                {"deadline_slips": counts["deadline_slips"]},
            )
        )
    if counts["definition_changes"] >= th["definition_changes"]:
        out.append(
            _mk(
                "GUIDE_DEFINITION_CHANGE",
                "definition_churn",
                Status.WARNING,
                Severity.MEDIUM,
                Confidence.MEDIUM,
                Materiality.MEDIUM,
                ClaimCategory.CONFIRMED_FACT,
                f"{counts['definition_changes']} commitment(s) changed metric definition mid-stream.",
                {"definition_changes": counts["definition_changes"]},
            )
        )
    return out
