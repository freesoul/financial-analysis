"""Milestone 7.2E-A — rule evaluation engine.

The engine evaluates the applicable rules against a :class:`CompanyContext`, turning each
:class:`RuleResult` into a :class:`Finding`. It enforces the framework invariants:

* missing required inputs -> ``UNKNOWN`` (never ``CLEAR``);
* a rule that is not applicable to the industry -> ``NOT_APPLICABLE``;
* deterministic, stable finding IDs (issuer + rule + subcategory + segment), so the same
  evidence always yields the same ID across runs (enabling append-only lifecycle diffing).
"""

from __future__ import annotations

import hashlib

from .context import CompanyContext
from .models import (
    SEVERITY_RANK,
    ClaimCategory,
    Confidence,
    Detection,
    EligibilityEffect,
    Finding,
    Lifecycle,
    Materiality,
    Severity,
    Status,
)
from .registry import RuleRegistry, build_default_registry


def _stable_id(issuer_id: str, rule_id: str, subcategory: str, segment: str | None) -> str:
    key = f"{issuer_id}|{rule_id}|{subcategory}|{segment or '-'}"
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]
    return f"RF-{rule_id}-{digest}"


class RuleResult:
    """What a rule evaluator returns (before it becomes a Finding)."""

    def __init__(
        self,
        *,
        status: Status,
        severity: Severity = Severity.NONE,
        confidence: Confidence = Confidence.MEDIUM,
        materiality: Materiality = Materiality.UNKNOWN,
        claim_category: ClaimCategory = ClaimCategory.STATISTICAL_ANOMALY,
        statement: str = "",
        calculations: dict | None = None,
        input_facts: dict | None = None,
        trend: dict | None = None,
        peer_comparison: dict | None = None,
        consequences: list | None = None,
        innocent_explanations: list | None = None,
        counterevidence: list | None = None,
        recommended_investigation: list | None = None,
        resolution_conditions: list | None = None,
        invalidation_conditions: list | None = None,
        evidence: list | None = None,
        segment: str | None = None,
        subcategory: str | None = None,
        valuation_impact: EligibilityEffect | None = None,
    ) -> None:
        self.status = status
        self.severity = severity
        self.confidence = confidence
        self.materiality = materiality
        self.claim_category = claim_category
        self.statement = statement
        self.calculations = calculations or {}
        self.input_facts = input_facts or {}
        self.trend = trend or {}
        self.peer_comparison = peer_comparison or {}
        self.consequences = consequences or []
        self.innocent_explanations = innocent_explanations or []
        self.counterevidence = counterevidence or []
        self.recommended_investigation = recommended_investigation or []
        self.resolution_conditions = resolution_conditions or []
        self.invalidation_conditions = invalidation_conditions or []
        self.evidence = evidence or []
        self.segment = segment
        self.subcategory = subcategory
        self.valuation_impact = valuation_impact


def _default_effect(status: Status, severity: Severity) -> EligibilityEffect:
    if status == Status.CRITICAL or severity == Severity.CRITICAL:
        return EligibilityEffect.BLOCK_INITIATION
    if status == Status.SERIOUS or severity == Severity.HIGH:
        return EligibilityEffect.MANUAL_REVIEW
    if status == Status.WARNING:
        return EligibilityEffect.REDUCED_CONFIDENCE
    return EligibilityEffect.NONE


def evaluate_rule(rule, ctx: CompanyContext) -> Finding:
    """Evaluate one rule and build its Finding, honouring the missing/applicability rules."""
    industry = ctx.industry
    base = {
        "issuer_id": ctx.issuer_id,
        "rule_id": rule.rule_id,
        "rule_version": rule.version,
        "category": rule.category,
        "observation_date": ctx.period_end,
        "availability_date": ctx.as_of,
    }
    missing = ctx.missing(rule.required_inputs)
    if not rule.applies_to(industry):
        return _finding(rule, ctx, RuleResult(status=Status.NOT_APPLICABLE, statement=f"Rule not applicable to industry {industry!r}.", claim_category=ClaimCategory.UNKNOWN), base, industry)
    if missing and rule.diagnostic_model is False:
        # Missing evidence for an ordinary rule is unknown, never clear.
        return _finding(
            rule,
            ctx,
            RuleResult(status=Status.UNKNOWN, statement=f"Required inputs missing: {', '.join(missing)}.", claim_category=ClaimCategory.MISSING_EVIDENCE),
            base,
            industry,
            missing=missing,
        )
    try:
        result = rule.evaluator(ctx, rule.adjusted_thresholds(industry))
    except (TypeError, ZeroDivisionError, ValueError):
        result = RuleResult(status=Status.UNKNOWN, statement="Evaluation failed due to incompatible inputs.", claim_category=ClaimCategory.MISSING_EVIDENCE)
    if not isinstance(result, RuleResult):
        raise TypeError(f"rule {rule.rule_id} did not return a RuleResult")
    if missing:
        result.input_facts.setdefault("_missing", missing)
    return _finding(rule, ctx, result, base, industry, missing=missing if result.claim_category == ClaimCategory.MISSING_EVIDENCE else [])


def _finding(rule, ctx, result: RuleResult, base: dict, industry, *, missing=None) -> Finding:
    base["segment"] = result.segment
    base["subcategory"] = result.subcategory or rule.subcategory
    finding_id = _stable_id(ctx.issuer_id, rule.rule_id, base["subcategory"], result.segment)
    detection = Detection.DIAGNOSTIC_MODEL.value if rule.diagnostic_model else Detection.DETERMINISTIC_RULE.value
    effect = result.valuation_impact or _default_effect(result.status, result.severity)
    return Finding(
        finding_id=finding_id,
        issuer_id=ctx.issuer_id,
        rule_id=rule.rule_id,
        rule_version=rule.version,
        category=rule.category,
        subcategory=base["subcategory"],
        segment=result.segment,
        detection=detection,
        status=result.status,
        severity=result.severity,
        confidence=result.confidence,
        materiality=result.materiality,
        claim_category=result.claim_category,
        lifecycle=Lifecycle.NEW,  # provisional; lifecycle set by store.diff
        statement=result.statement,
        valuation_impact=effect,
        observation_date=base["observation_date"],
        availability_date=base["availability_date"],
        first_detected=ctx.as_of,
        last_verified=ctx.as_of,
        calculations=result.calculations,
        input_facts=result.input_facts,
        trend=result.trend,
        peer_comparison=result.peer_comparison,
        consequences=result.consequences,
        innocent_explanations=result.innocent_explanations,
        counterevidence=result.counterevidence,
        recommended_investigation=result.recommended_investigation,
        resolution_conditions=result.resolution_conditions,
        invalidation_conditions=result.invalidation_conditions,
        evidence=result.evidence,
        missing_inputs=missing or [],
    )


def evaluate_all(ctx: CompanyContext, registry: RuleRegistry | None = None) -> list[Finding]:
    """Evaluate every applicable rule and return findings ordered stably."""
    registry = registry or build_default_registry()
    findings = [evaluate_rule(rule, ctx) for rule in registry.applicable(ctx.industry)]
    findings.sort(key=lambda f: (f.category, f.rule_id, f.subcategory, f.segment or ""))
    return findings


def summarise(findings: list[Finding]) -> dict:
    """Aggregate a set of findings into counts and the highest-severity concerns."""
    by_status: dict[str, int] = {}
    actionable = []
    for f in findings:
        by_status[f.status.value] = by_status.get(f.status.value, 0) + 1
        if f.status in (Status.WARNING, Status.SERIOUS, Status.CRITICAL):
            actionable.append(f)
    actionable.sort(key=lambda f: SEVERITY_RANK[f.severity], reverse=True)
    return {
        "total": len(findings),
        "by_status": by_status,
        "actionable_count": len(actionable),
        "highest_severity": actionable[0].severity.value if actionable else Severity.NONE.value,
        "unknown_count": by_status.get(Status.UNKNOWN.value, 0),
        "not_applicable_count": by_status.get(Status.NOT_APPLICABLE.value, 0),
    }


__all__ = ["RuleResult", "evaluate_all", "evaluate_rule", "summarise"]
