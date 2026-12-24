"""Milestone 7.2E — finding model for the red-flag service.

Severity, confidence and economic materiality are deliberately independent axes. The
finding model is large because every finding must be auditable: evidence, exact
calculations, input facts, trend, peer comparison, consequences, innocent explanations,
counterevidence, recommended investigation, resolution/invalidation conditions and
valuation/eligibility effects. Missing evidence is represented as ``UNKNOWN`` and never as
``CLEAR``.

Everything here is JSON-serialisable via :meth:`Finding.to_dict`.
"""
# pylint: disable=missing-function-docstring, missing-class-docstring, import-outside-toplevel, too-many-arguments, too-few-public-methods, too-many-instance-attributes, too-many-boolean-expressions, invalid-name, redefined-outer-name, chained-comparison, unused-argument, line-too-long

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from enum import StrEnum


class Status(StrEnum):
    CLEAR = "clear"
    INFORMATIONAL = "informational"
    WARNING = "warning"
    SERIOUS = "serious"
    CRITICAL = "critical"
    UNKNOWN = "unknown"
    NOT_APPLICABLE = "not_applicable"


class Lifecycle(StrEnum):
    NEW = "new"
    PERSISTENT = "persistent"
    WORSENING = "worsening"
    IMPROVING = "improving"
    DISPUTED = "disputed"
    RESOLVED = "resolved"
    SUPERSEDED = "superseded"


class Severity(StrEnum):
    NONE = "none"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class Confidence(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class Materiality(StrEnum):
    IMMATERIAL = "immaterial"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    UNKNOWN = "unknown"


class ClaimCategory(StrEnum):
    CONFIRMED_FACT = "confirmed_fact"
    STATISTICAL_ANOMALY = "statistical_anomaly"
    ALLEGATION = "allegation"
    HYPOTHESIS = "hypothesis"
    ESTIMATE = "estimate"
    MISSING_EVIDENCE = "missing_evidence"
    UNKNOWN = "unknown"


class Detection(StrEnum):
    DETERMINISTIC_RULE = "deterministic_rule"
    DIAGNOSTIC_MODEL = "diagnostic_model"
    PEER_COMPARISON = "peer_comparison"
    HISTORICAL_TREND = "historical_trend"
    AI_INVESTIGATION = "ai_investigation"


class EligibilityEffect(StrEnum):
    NONE = "none"
    REDUCED_CONFIDENCE = "reduced_confidence"
    ADDITIONAL_EVIDENCE = "additional_evidence"
    MANUAL_REVIEW = "manual_review"
    BLOCK_INITIATION = "block_initiation"


@dataclass
class EvidenceRef:
    """A citable evidence reference (structured fact or document excerpt)."""

    evidence_id: str
    source_url: str | None = None
    locator: str | None = None
    quote: str | None = None
    kind: str = "structured_fact"
    published_at: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Finding:
    """A single, auditable red-flag finding."""

    finding_id: str
    issuer_id: str
    rule_id: str
    rule_version: str
    category: str
    subcategory: str
    segment: str | None
    detection: str
    status: Status
    severity: Severity
    confidence: Confidence
    materiality: Materiality
    claim_category: ClaimCategory
    lifecycle: Lifecycle
    statement: str
    valuation_impact: EligibilityEffect
    observation_date: str | None = None
    availability_date: str | None = None
    first_detected: str | None = None
    last_verified: str | None = None
    calculations: dict = field(default_factory=dict)
    input_facts: dict = field(default_factory=dict)
    trend: dict = field(default_factory=dict)
    peer_comparison: dict = field(default_factory=dict)
    consequences: list = field(default_factory=list)
    innocent_explanations: list = field(default_factory=list)
    counterevidence: list = field(default_factory=list)
    recommended_investigation: list = field(default_factory=list)
    resolution_conditions: list = field(default_factory=list)
    invalidation_conditions: list = field(default_factory=list)
    evidence: list = field(default_factory=list)
    missing_inputs: list = field(default_factory=list)

    def to_dict(self) -> dict:
        out = asdict(self)
        for key in ("status", "severity", "confidence", "materiality", "claim_category", "lifecycle", "valuation_impact"):
            value = getattr(self, key)
            out[key] = value.value if isinstance(value, StrEnum) else value
        return out

    @classmethod
    def from_dict(cls, data: dict) -> Finding:
        data = dict(data)
        for key, enum in (
            ("status", Status),
            ("severity", Severity),
            ("confidence", Confidence),
            ("materiality", Materiality),
            ("claim_category", ClaimCategory),
            ("lifecycle", Lifecycle),
            ("valuation_impact", EligibilityEffect),
        ):
            if isinstance(data.get(key), str):
                data[key] = enum(data[key])
        return cls(**data)


# Severity ordering used for aggregation and portfolio prioritisation.
SEVERITY_RANK = {Severity.NONE: 0, Severity.LOW: 1, Severity.MEDIUM: 2, Severity.HIGH: 3, Severity.CRITICAL: 4}
CONFIDENCE_RANK = {Confidence.LOW: 1, Confidence.MEDIUM: 2, Confidence.HIGH: 3}
MATERIALITY_RANK = {Materiality.UNKNOWN: 0, Materiality.IMMATERIAL: 1, Materiality.LOW: 2, Materiality.MEDIUM: 3, Materiality.HIGH: 4}
# Statuses that represent an actual concern (vs benign/absent information).
ACTIONABLE_STATUSES = frozenset({Status.WARNING, Status.SERIOUS, Status.CRITICAL})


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


@dataclass(frozen=True)
class RuleDefinition:
    """Metadata + evaluator for one red-flag rule."""

    rule_id: str
    version: str
    category: str
    subcategory: str
    description: str
    required_inputs: tuple[str, ...]
    thresholds: dict
    evaluator: Callable
    applicable_industries: frozenset | None = None  # None = all; else set of industry tags
    excluded_industries: frozenset = frozenset()
    history_window: int | None = None
    industry_adjustments: dict = field(default_factory=dict)
    evidence_requirement: str = "one_or_more_required_inputs"
    diagnostic_model: bool = False  # True for Beneish/Altman/Piotroski/etc.

    def applies_to(self, industry: str | None) -> bool:
        tag = (industry or "").strip().lower()
        if self.applicable_industries is not None and tag not in self.applicable_industries:
            return False
        return tag not in self.excluded_industries

    def adjusted_thresholds(self, industry: str | None) -> dict:
        tag = (industry or "").strip().lower()
        adjusted = dict(self.thresholds)
        adjusted.update(self.industry_adjustments.get(tag, {}))
        return adjusted
