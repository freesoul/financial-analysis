"""Shared, domain-generic helpers for the red-flag rule packs.

Extracted from near-identical local helpers that previously lived in the accounting and
industry packs (evidence lookup, missing-evidence results, status/severity/materiality
derivation, the generic result builder and metric trend). Packs keep domain-specific
lookups local where their semantics differ (e.g. the governance pack's governance-map
evidence lookup); everything here is semantics-preserving for its callers.
"""
# pylint: disable=missing-function-docstring, missing-class-docstring, too-many-arguments, too-many-instance-attributes, invalid-name, line-too-long

from __future__ import annotations

from .context import pct_change, safe_div
from .models import ClaimCategory, Confidence, Materiality, RuleResult, Severity, Status


def evidence_for(ctx, *names):
    """Build evidence refs from fact evidence ids for the given fact names."""
    ids = ctx.evidence_ids(*names)
    return [ctx.evidence[i] for i in ids if i in ctx.evidence]


def scope_evidence(ctx, scope):
    """Build evidence refs from a business-scope dict's ``evidence_ids``."""
    if not isinstance(scope, dict):
        return []
    return [ctx.evidence[i] for i in scope.get("evidence_ids") or [] if i in ctx.evidence]


def scope_dict(ctx, name) -> dict:
    """Return the named business scope dict (``{}`` when absent)."""
    return (ctx.business or {}).get(name) or {}


def unknown_result(statement: str) -> RuleResult:
    """UNKNOWN result with a missing-evidence claim (never CLEAR on absent data)."""
    return RuleResult(status=Status.UNKNOWN, statement=statement, claim_category=ClaimCategory.MISSING_EVIDENCE)


def severity_for_status(status: Status) -> Severity:
    if status == Status.SERIOUS:
        return Severity.HIGH
    if status == Status.WARNING:
        return Severity.MEDIUM
    return Severity.NONE


def materiality_for_status(status: Status) -> Materiality:
    if status == Status.SERIOUS:
        return Materiality.HIGH
    if status == Status.WARNING:
        return Materiality.MEDIUM
    return Materiality.IMMATERIAL


def materiality_for_score(score: float) -> Materiality:
    if score >= 0.15:
        return Materiality.HIGH
    if score >= 0.07:
        return Materiality.MEDIUM
    if score > 0:
        return Materiality.LOW
    return Materiality.IMMATERIAL


def status_for(flagged: bool, serious: bool) -> Status:
    if serious:
        return Status.SERIOUS
    return Status.WARNING if flagged else Status.CLEAR


def build_result(
    status: Status,
    statement: str,
    calculations: dict,
    *,
    claim: ClaimCategory = ClaimCategory.ESTIMATE,
    confidence: Confidence = Confidence.MEDIUM,
    severity: Severity | None = None,
    materiality: Materiality | None = None,
    consequences=(),
    innocent=(),
    counter=(),
    investigation=(),
    resolution=(),
    invalidation=(),
    evidence=(),
    input_facts: dict | None = None,
    trend: dict | None = None,
) -> RuleResult:
    """Build a RuleResult with severity/materiality derived from ``status`` unless overridden."""
    return RuleResult(
        status=status,
        severity=severity_for_status(status) if severity is None else severity,
        confidence=confidence,
        materiality=materiality_for_status(status) if materiality is None else materiality,
        claim_category=claim,
        statement=statement,
        calculations=calculations,
        input_facts=input_facts or {},
        trend=trend,
        consequences=list(consequences),
        innocent_explanations=list(innocent),
        counterevidence=list(counter),
        recommended_investigation=list(investigation),
        resolution_conditions=list(resolution),
        invalidation_conditions=list(invalidation),
        evidence=list(evidence),
    )


def trend(ctx, metric_name):
    """Direction/first/last summary of a metric series (``{}`` with <2 usable points)."""
    series = ctx.series(metric_name)
    if len(series) < 2:
        return {}
    vals = [v for _, v in series if v is not None]
    if len(vals) < 2:
        return {}
    return {"direction": "up" if vals[-1] > vals[0] else ("down" if vals[-1] < vals[0] else "flat"), "first": vals[0], "last": vals[-1], "n": len(vals)}


def growth_gap(current, prior, base, prior_base) -> dict | None:
    """Current-vs-base growth gap plus share levels; ``None`` when either growth is unavailable."""
    current_growth = pct_change(current, prior)
    base_growth = pct_change(base, prior_base)
    if current_growth is None or base_growth is None:
        return None
    share = safe_div(current, base)
    prior_share = safe_div(prior, prior_base)
    return {
        "current_growth": current_growth,
        "base_growth": base_growth,
        "gap": current_growth - base_growth,
        "share": share,
        "prior_share": prior_share,
        "share_increase": share - prior_share if share is not None and prior_share is not None else None,
    }
