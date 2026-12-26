"""Data models for exploratory dependency research and deterministic transmission edges."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..errors import ValidationError
from .direction import canonical_direction, direction_components

#: Canonical period bases for a sensitivity's flow period, and how many of
#: those periods make one year (the annualisation factor used to express a
#: per-period sensitivity on an annual schedule).
PERIOD_BASIS_PERIODS_PER_YEAR: dict[str, float] = {
    "annual": 1.0,
    "quarterly": 4.0,
    "semi-annual": 2.0,
    "monthly": 12.0,
}
SUPPORTED_PERIOD_BASES = tuple(PERIOD_BASIS_PERIODS_PER_YEAR)
#: The model's flow period; a sensitivity computed for the model graph is
#: expressed per quarter unless an explicit basis says otherwise.
MODEL_PERIOD_BASIS = "quarterly"
_PERIOD_BASIS_ALIASES: dict[str, str] = {
    "annual": "annual",
    "annually": "annual",
    "yearly": "annual",
    "year": "annual",
    "per_year": "annual",
    "per-year": "annual",
    "quarterly": "quarterly",
    "quarter": "quarterly",
    "per_quarter": "quarterly",
    "per-quarter": "quarterly",
    "qtr": "quarterly",
    "semi-annual": "semi-annual",
    "semiannual": "semi-annual",
    "semi_annual": "semi-annual",
    "semi annual": "semi-annual",
    "half-yearly": "semi-annual",
    "half_yearly": "semi-annual",
    "half-year": "semi-annual",
    "per_half_year": "semi-annual",
    "monthly": "monthly",
    "month": "monthly",
    "per_month": "monthly",
    "per-month": "monthly",
}


def normalize_period_basis(value: object, *, default: str | None = None) -> str | None:
    """Normalise an explicit period-basis token to its canonical form.

    Supported bases are annual, quarterly, semi-annual and monthly (plus the
    aliases above).  ``None``/empty returns ``default``; any other non-empty
    value raises :class:`ValidationError` so an unsupported basis is never
    silently guessed at.
    """
    if value is None:
        return default
    if isinstance(value, dict):
        for key in ("period_basis", "model_period_basis", "basis", "period_type", "type"):
            if value.get(key) is not None:
                return normalize_period_basis(value.get(key), default=default)
        return default
    text = str(value).strip().lower()
    if not text:
        return default
    canonical = _PERIOD_BASIS_ALIASES.get(text) or _PERIOD_BASIS_ALIASES.get(text.replace(" ", "_"))
    if canonical is None:
        raise ValidationError(f"unsupported period_basis: {value!r}; supported period bases are {', '.join(SUPPORTED_PERIOD_BASES)}")
    return canonical


def _period_basis_token(value: object) -> str | None:
    """Leniently read a canonical basis from a possibly-prose legacy value.

    Legacy calculation audits stored free-text period-basis notes; those are
    ignored here (they carry no machine-readable basis) while short explicit
    tokens are normalised.  Unsupported short tokens also yield ``None`` so a
    legacy payload simply falls back to the model-period default instead of
    failing to load.
    """
    if value is None:
        return None
    if isinstance(value, dict):
        for key in ("period_basis", "model_period_basis"):
            token = _period_basis_token(value.get(key))
            if token is not None:
                return token
        return None
    text = str(value).strip().lower()
    if not text or len(text) > 40 or len(text.split()) > 3:
        return None
    return _PERIOD_BASIS_ALIASES.get(text) or _PERIOD_BASIS_ALIASES.get(text.replace(" ", "_"))


def annualization_factor_for_period_basis(period_basis: str | None) -> float:
    """Return how many ``period_basis`` periods make a year (annual -> x1)."""
    canonical = normalize_period_basis(period_basis)
    if canonical is None:
        raise ValidationError("period_basis is required to annualise a sensitivity; refusing to guess the period basis")
    return PERIOD_BASIS_PERIODS_PER_YEAR[canonical]


@dataclass
class DependencyEdge:  # pylint: disable=too-many-instance-attributes
    """One causal relationship between an economic factor/driver and a downstream node."""

    edge_id: str
    cause_id: str
    effect_id: str
    company_id: str
    mechanism: str
    direction: int
    financial_line: str
    factor_unit: str
    effect_unit: str
    sensitivity: dict = field(default_factory=lambda: {"low": None, "base": None, "high": None, "unit": None})
    relationship: str = "linear"
    segment_ids: list[str] = field(default_factory=list)
    affected_share: float | None = 1.0
    pass_through: float | None = 0.0
    hedge_coverage: float | None = 0.0
    hedge_basis: str | None = None
    substitution: str = "unknown"
    lag_periods: int = 0
    duration_periods: int = 1
    locked_until_period: int = 0
    thresholds: list[dict] = field(default_factory=list)
    supporting_evidence_ids: list[str] = field(default_factory=list)
    contradictory_evidence_ids: list[str] = field(default_factory=list)
    confidence: str = "medium"
    category: str = "hypothesis"
    overlap_group: str | None = None
    reconciliation_role: str = "component"
    status: str = "hypothesis"
    source: str = "ai_discovery"
    basis_label: str = "discovered_hypothesis"
    falsifier: str = ""
    materiality: dict = field(default_factory=dict)
    scenario: str = "baseline"
    route_note: str = ""
    estimation_method: str = "unspecified"
    evidence_class: str = "observed_fact"
    causal_status: str = "not_applicable"
    calculation_audit: dict = field(default_factory=dict)
    uncertainty: dict = field(default_factory=dict)
    estimation_limitations: list[str] = field(default_factory=list)
    missing_information: list[str] = field(default_factory=list)
    scenario_overrides: dict = field(default_factory=dict)
    research_origin: str = "fixture"
    direction_status: str = "unknown"
    reported_direction: int | None = None
    direction_basis: str = ""
    direction_metadata: dict = field(default_factory=dict)
    lifecycle: dict = field(default_factory=dict)
    #: Flow period the ``sensitivity`` magnitude is expressed per (e.g.
    #: "quarterly" for a model-period flow, "annual" for an annual
    #: sensitivity).  Always explicit; never inferred from magnitude.
    period_basis: str = MODEL_PERIOD_BASIS
    #: Period basis of the source evidence before any explicit conversion
    #: recorded in ``calculation_audit`` (e.g. "annual" for a filing
    #: sensitivity divided by ``quarters_per_year`` to a quarterly edge).
    source_period_basis: str | None = None

    def __post_init__(self) -> None:
        self.period_basis = normalize_period_basis(self.period_basis, default=MODEL_PERIOD_BASIS) or MODEL_PERIOD_BASIS
        self.source_period_basis = normalize_period_basis(self.source_period_basis)

    def annualization_factor(self) -> float:
        """Periods per year for this edge's explicit ``period_basis``."""
        return annualization_factor_for_period_basis(self.period_basis)

    def to_dict(self) -> dict:
        """Return a serializable edge."""
        return {
            "edge_id": self.edge_id,
            "cause_id": self.cause_id,
            "effect_id": self.effect_id,
            "company_id": self.company_id,
            "mechanism": self.mechanism,
            "direction": self.direction,
            "direction_status": self.direction_status,
            "direction_components": direction_components(self.direction, self.direction_status, self.effect_id, self.financial_line),
            "reported_direction": self.reported_direction,
            "direction_basis": self.direction_basis,
            "direction_metadata": dict(self.direction_metadata),
            "financial_line": self.financial_line,
            "factor_unit": self.factor_unit,
            "effect_unit": self.effect_unit,
            "sensitivity": dict(self.sensitivity),
            "relationship": self.relationship,
            "segment_ids": list(self.segment_ids),
            "affected_share": self.affected_share,
            "pass_through": self.pass_through,
            "hedge_coverage": self.hedge_coverage,
            "hedge_basis": self.hedge_basis,
            "substitution": self.substitution,
            "lag_periods": self.lag_periods,
            "duration_periods": self.duration_periods,
            "locked_until_period": self.locked_until_period,
            "thresholds": list(self.thresholds),
            "supporting_evidence_ids": list(self.supporting_evidence_ids),
            "contradictory_evidence_ids": list(self.contradictory_evidence_ids),
            "confidence": self.confidence,
            "category": self.category,
            "overlap_group": self.overlap_group,
            "reconciliation_role": self.reconciliation_role,
            "status": self.status,
            "source": self.source,
            "basis_label": self.basis_label,
            "falsifier": self.falsifier,
            "materiality": dict(self.materiality),
            "scenario": self.scenario,
            "route_note": self.route_note,
            "estimation_method": self.estimation_method,
            "evidence_class": self.evidence_class,
            "causal_status": self.causal_status,
            "calculation_audit": dict(self.calculation_audit),
            "uncertainty": dict(self.uncertainty),
            "estimation_limitations": list(self.estimation_limitations),
            "missing_information": list(self.missing_information),
            "scenario_overrides": dict(self.scenario_overrides),
            "research_origin": self.research_origin,
            "lifecycle": dict(self.lifecycle or {}),
            "period_basis": self.period_basis,
            "source_period_basis": self.source_period_basis,
        }

    @classmethod
    def from_dict(cls, payload: dict) -> DependencyEdge:
        """Build an edge from fixture or AI output and validate essential fields."""
        required = ("edge_id", "cause_id", "effect_id", "company_id", "mechanism", "financial_line", "factor_unit", "effect_unit")
        missing = [name for name in required if not str(payload.get(name, "")).strip()]
        if missing:
            raise ValidationError(f"dependency edge missing required fields: {', '.join(missing)}")
        direction, direction_status = canonical_direction(payload.get("direction"))
        if payload.get("direction_status") in {"positive", "negative", "unknown", "ambiguous"}:
            direction_status = str(payload["direction_status"])
            if direction_status == "positive":
                direction = 1
            elif direction_status == "negative":
                direction = -1
            elif direction_status in {"unknown", "ambiguous"}:
                direction = 0
        reported_raw = payload.get("reported_direction")
        reported_direction = canonical_direction(reported_raw)[0] if reported_raw is not None else None
        sensitivity = payload.get("sensitivity") or {"low": None, "base": None, "high": None, "unit": payload["effect_unit"]}
        if not isinstance(sensitivity, dict):
            raise ValidationError(f"edge {payload['edge_id']} sensitivity must be an object")
        sensitivity.setdefault("unit", payload["effect_unit"])
        for key in ("low", "base", "high"):
            if key in sensitivity and sensitivity[key] is not None:
                sensitivity[key] = float(sensitivity[key])
        calculation_audit = dict(payload.get("calculation_audit") or {})
        audit_info = calculation_audit.get("period_basis_info") if isinstance(calculation_audit.get("period_basis_info"), dict) else {}
        # Explicit period basis: top-level field wins; otherwise a short
        # machine-readable token in the calculation audit / sensitivity.
        # Legacy free-text audit notes carry no basis and fall back to the
        # model-period (quarterly) schema default -- never a magnitude guess.
        if payload.get("period_basis") is not None:
            period_basis = normalize_period_basis(payload.get("period_basis"), default=MODEL_PERIOD_BASIS) or MODEL_PERIOD_BASIS
        else:
            period_basis = (
                _period_basis_token(audit_info.get("period_basis") or audit_info.get("model_period_basis"))
                or _period_basis_token(calculation_audit.get("period_basis"))
                or _period_basis_token(sensitivity.get("period_basis") if isinstance(sensitivity, dict) else None)
                or MODEL_PERIOD_BASIS
            )
        if payload.get("source_period_basis") is not None:
            source_period_basis = normalize_period_basis(payload.get("source_period_basis"))
        else:
            source_period_basis = (
                _period_basis_token(audit_info.get("source_period_basis") or audit_info.get("source_basis"))
                or _period_basis_token(calculation_audit.get("source_period_basis"))
                or _period_basis_token(payload.get("period", {}).get("period_type") if isinstance(payload.get("period"), dict) else None)
            )
        return cls(
            edge_id=str(payload["edge_id"]),
            cause_id=str(payload["cause_id"]),
            effect_id=str(payload["effect_id"]),
            company_id=str(payload["company_id"]),
            mechanism=str(payload["mechanism"]),
            direction=int(direction),
            direction_status=str(direction_status),
            reported_direction=reported_direction,
            direction_basis=str(payload.get("direction_basis", "")),
            direction_metadata=dict(payload.get("direction_metadata") or {}),
            financial_line=str(payload["financial_line"]),
            factor_unit=str(payload["factor_unit"]),
            effect_unit=str(payload["effect_unit"]),
            sensitivity=sensitivity,
            relationship=str(payload.get("relationship", "linear")),
            segment_ids=list(payload.get("segment_ids") or []),
            affected_share=payload.get("affected_share", 1.0),
            pass_through=payload.get("pass_through", 0.0),
            hedge_coverage=payload.get("hedge_coverage", 0.0),
            hedge_basis=payload.get("hedge_basis"),
            substitution=str(payload.get("substitution", "unknown")),
            lag_periods=int(payload.get("lag_periods", 0)),
            duration_periods=int(payload.get("duration_periods", 1)),
            locked_until_period=int(payload.get("locked_until_period", 0)),
            thresholds=list(payload.get("thresholds") or []),
            supporting_evidence_ids=list(payload.get("supporting_evidence_ids") or []),
            contradictory_evidence_ids=list(payload.get("contradictory_evidence_ids") or []),
            confidence=str(payload.get("confidence", "medium")),
            category=str(payload.get("category", "hypothesis")),
            overlap_group=payload.get("overlap_group"),
            reconciliation_role=str(payload.get("reconciliation_role", "component")),
            status=str(payload.get("status", "hypothesis")),
            source=str(payload.get("source", "ai_discovery")),
            basis_label=str(payload.get("basis_label", "discovered_hypothesis")),
            falsifier=str(payload.get("falsifier", "")),
            materiality=dict(payload.get("materiality") or {}),
            scenario=str(payload.get("scenario", "baseline")),
            route_note=str(payload.get("route_note", "")),
            estimation_method=str(payload.get("estimation_method", "unspecified")),
            evidence_class=str(payload.get("evidence_class", "observed_fact")),
            causal_status=str(payload.get("causal_status", "not_applicable")),
            calculation_audit=calculation_audit,
            uncertainty=dict(payload.get("uncertainty") or {}),
            estimation_limitations=list(payload.get("estimation_limitations") or []),
            missing_information=list(payload.get("missing_information") or []),
            scenario_overrides=dict(payload.get("scenario_overrides") or {}),
            research_origin=str(payload.get("research_origin", "fixture")),
            lifecycle=dict(payload.get("lifecycle") or {}),
            period_basis=period_basis,
            source_period_basis=source_period_basis,
        )


@dataclass
class BusinessNode:
    """Company-specific segment, operating driver or financial line node."""

    node_id: str
    company_id: str
    name: str
    kind: str
    unit: str
    baseline_value: float | None = None
    financial_line: str | None = None
    segment_id: str | None = None
    evidence_ids: list[str] = field(default_factory=list)
    notes: str = ""

    def to_dict(self) -> dict:
        """Return a serializable node."""
        return {
            "node_id": self.node_id,
            "company_id": self.company_id,
            "name": self.name,
            "kind": self.kind,
            "unit": self.unit,
            "baseline_value": self.baseline_value,
            "financial_line": self.financial_line,
            "segment_id": self.segment_id,
            "evidence_ids": list(self.evidence_ids),
            "notes": self.notes,
        }

    @classmethod
    def from_dict(cls, payload: dict) -> BusinessNode:
        """Construct a business node from fixture data."""
        return cls(
            node_id=str(payload["node_id"]),
            company_id=str(payload["company_id"]),
            name=str(payload.get("name", payload["node_id"])),
            kind=str(payload.get("kind", "business_driver")),
            unit=str(payload["unit"]),
            baseline_value=float(payload["baseline_value"]) if payload.get("baseline_value") is not None else None,
            financial_line=payload.get("financial_line"),
            segment_id=payload.get("segment_id"),
            evidence_ids=list(payload.get("evidence_ids") or []),
            notes=str(payload.get("notes", "")),
        )


@dataclass
class CompanyBusinessMap:
    """Business map for one company used as discovery seed and simulation target."""

    company_id: str
    name: str
    reporting_currency: str
    unit: str = "EUR_m"
    region: str = "global"
    sector_id: str = "unknown"
    financial_estimates: dict = field(default_factory=dict)
    segments: list[dict] = field(default_factory=list)
    evidence_ids: list[str] = field(default_factory=list)
    evidence: list[dict] = field(default_factory=list)
    notes: str = ""

    def to_dict(self) -> dict:
        """Return a serializable company business map."""
        return {
            "company_id": self.company_id,
            "name": self.name,
            "reporting_currency": self.reporting_currency,
            "unit": self.unit,
            "region": self.region,
            "sector_id": self.sector_id,
            "financial_estimates": dict(self.financial_estimates),
            "segments": list(self.segments),
            "evidence_ids": list(self.evidence_ids),
            "notes": self.notes,
        }

    @classmethod
    def from_dict(cls, payload: dict) -> CompanyBusinessMap:
        """Construct a company map from fixture data."""
        return cls(
            company_id=str(payload["company_id"]),
            name=str(payload["name"]),
            reporting_currency=str(payload["reporting_currency"]),
            unit=str(payload.get("unit", f"{payload['reporting_currency']}_m")),
            region=str(payload.get("region", "global")),
            sector_id=str(payload.get("sector_id", "unknown")),
            financial_estimates=dict(payload.get("financial_estimates") or {}),
            segments=list(payload.get("segments") or []),
            evidence_ids=list(payload.get("evidence_ids") or []),
            evidence=list(payload.get("evidence") or []),
            notes=str(payload.get("notes", "")),
        )


@dataclass
class DiscoveryConfig:
    """Configurable recursion, materiality and budget controls."""

    max_depth: int = 3
    max_new_nodes: int = 40
    max_model_calls: int = 12
    max_cost_eur: float = 3.0
    max_edges_per_node: int = 8
    min_impact_pct_operating_profit: float = 2.0
    min_impact_pct_equity_value: float = 1.0
    max_branches_per_node: int = 4
    include_hypothesis_edges_in_calculation: bool = False

    def to_dict(self) -> dict:
        """Return serializable configuration."""
        return {
            "max_depth": self.max_depth,
            "max_new_nodes": self.max_new_nodes,
            "max_model_calls": self.max_model_calls,
            "max_cost_eur": self.max_cost_eur,
            "max_edges_per_node": self.max_edges_per_node,
            "min_impact_pct_operating_profit": self.min_impact_pct_operating_profit,
            "min_impact_pct_equity_value": self.min_impact_pct_equity_value,
            "max_branches_per_node": self.max_branches_per_node,
            "include_hypothesis_edges_in_calculation": self.include_hypothesis_edges_in_calculation,
        }
