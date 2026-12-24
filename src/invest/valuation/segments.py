"""Multi-archetype / segment classification and sum-of-the-parts reconciliation (§4).

A company is not assumed to have exactly one business archetype. Segments may have
different models, revenue mechanisms, geographic exposure, capital needs and
cyclical sensitivities. This module:

* defines an explicit :class:`Segment` model and a :class:`SegmentPlan` that can
  carry a primary archetype plus secondary archetypes and segment-specific
  business models;
* reconciles segment evidence to the *consolidated* statements (segment revenue
  must not exceed consolidated revenue; shared assets must not be double-counted;
  corporate costs / minorities / taxes are deducted once) and raises on
  inconsistencies rather than inventing numbers;
* decides whether segment-level valuation / SOTP is defensible; when segment
  evidence is insufficient it returns a ``consolidated`` decision with a disclosed
  limitation instead of forcing segmentation.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..errors import ValidationError


@dataclass
class Segment:
    """One business segment with its own economics."""

    name: str
    business_model: str = "unknown"
    revenue: float | None = None
    ebitda: float | None = None
    capex: float | None = None
    capital_intensity: str = "unknown"
    cyclicality: str = "unknown"
    geographic_exposure: dict[str, float] = field(default_factory=dict)
    evidence_ids: list = field(default_factory=list)
    shared_asset_share: float = 0.0

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "business_model": self.business_model,
            "revenue": self.revenue,
            "ebitda": self.ebitda,
            "capex": self.capex,
            "capital_intensity": self.capital_intensity,
            "cyclicality": self.cyclicality,
            "geographic_exposure": dict(self.geographic_exposure),
            "evidence_ids": list(self.evidence_ids),
            "shared_asset_share": self.shared_asset_share,
        }


@dataclass
class SegmentPlan:
    """Company-level segment plan: primary + secondary archetypes and segments."""

    primary_archetype: str
    secondary_archetypes: list = field(default_factory=list)
    segments: list = field(default_factory=list)

    @property
    def is_multi_business(self) -> bool:
        return len(self.segments) > 1 or bool(self.secondary_archetypes)

    def to_dict(self) -> dict:
        return {
            "primary_archetype": self.primary_archetype,
            "secondary_archetypes": list(self.secondary_archetypes),
            "segments": [s.to_dict() if isinstance(s, Segment) else dict(s) for s in self.segments],
            "is_multi_business": self.is_multi_business,
        }


def _num(value) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def reconcile_segments_to_consolidated(plan: SegmentPlan, consolidated: dict, *, tolerance: float = 0.02) -> dict:
    """Validate segment evidence against consolidated statements.

    ``consolidated`` carries at least ``revenue`` (and optionally ``ebitda``,
    ``assets``). Returns a reconciliation report; raises ValidationError on a
    double-count or an overlap that cannot be reconciled. Segment revenues that
    exceed consolidated revenue (beyond tolerance) indicate double counting; the
    excess is reported as an explicit ``unallocated`` residual only when segments
    sum *below* consolidated (a normal "corporate/other" bucket).
    """
    consolidated_revenue = _num(consolidated.get("revenue"))
    consolidated_ebitda = _num(consolidated.get("ebitda"))
    seg_revenue = sum(_num(s.revenue) or 0.0 for s in plan.segments)
    seg_ebitda = sum(_num(s.ebitda) or 0.0 for s in plan.segments)
    issues = []
    if consolidated_revenue is not None and consolidated_revenue > 0:
        if seg_revenue > consolidated_revenue * (1.0 + tolerance):
            issues.append(
                f"segment_revenue_exceeds_consolidated:{seg_revenue:.1f}>{consolidated_revenue:.1f} (double counting or overlapping revenue)"
            )
    if consolidated_ebitda is not None and consolidated_ebitda > 0 and seg_ebitda > consolidated_ebitda * (1.0 + tolerance):
        issues.append(f"segment_ebitda_exceeds_consolidated:{seg_ebitda:.1f}>{consolidated_ebitda:.1f}")
    # Shared assets counted in more than one segment.
    shared_total = sum(_num(s.shared_asset_share) or 0.0 for s in plan.segments)
    if shared_total > 1.0 + tolerance:
        issues.append(f"shared_assets_double_counted:sum(shared_asset_share)={shared_total:.2f}>1")
    if issues:
        raise ValidationError("; ".join(issues))
    unallocated = None
    if consolidated_revenue is not None and seg_revenue > 0:
        unallocated = max(0.0, consolidated_revenue - seg_revenue)
    return {
        "consolidated_revenue": consolidated_revenue,
        "segment_revenue_sum": seg_revenue,
        "segment_ebitda_sum": seg_ebitda,
        "unallocated_revenue": unallocated,
        "shared_asset_share_sum": shared_total,
        "issues": issues,
        "ok": not issues,
    }


def assess_segmentation(plan: SegmentPlan, consolidated: dict) -> dict:
    """Decide whether SOTP is defensible or a consolidated method must be used.

    Returns ``{"approach": "sum_of_the_parts"|"consolidated", "reason", "parts",
    "limitation"}``. SOTP requires >1 segment each with a sourced value driver
    (revenue or EBITDA) and a passing reconciliation; otherwise consolidated.
    """
    if not plan.is_multi_business or len(plan.segments) < 2:
        return {"approach": "consolidated", "reason": "single_business", "parts": [], "limitation": None}
    valued = [s for s in plan.segments if _num(s.revenue) is not None or _num(s.ebitda) is not None]
    if len(valued) < 2:
        return {
            "approach": "consolidated",
            "reason": "insufficient_segment_evidence",
            "parts": [],
            "limitation": "fewer than two segments have a sourced revenue/EBITDA driver; using a consolidated methodology and disclosing the limitation",
        }
    try:
        reconciliation = reconcile_segments_to_consolidated(plan, consolidated)
    except ValidationError as exc:
        return {
            "approach": "consolidated",
            "reason": "reconciliation_failed",
            "parts": [],
            "limitation": f"segment evidence does not reconcile to consolidated statements ({exc}); using consolidated methodology",
        }
    parts = []
    for seg in valued:
        # A part carries a value only if it can be sourced; otherwise it is a
        # named segment without an invented multiple (won't be valued by SOTP).
        parts.append(
            {
                "name": seg.name,
                "basis": "enterprise_value",
                "value": _num(seg.ebitda) if _num(seg.ebitda) is not None else _num(seg.revenue),
                "value_driver": "ebitda" if _num(seg.ebitda) is not None else "revenue",
                "ownership": 1.0,
                "method": "segment_placeholder_requires_multiple",
                "source": "segments_from_evidence",
            }
        )
    return {
        "approach": "sum_of_the_parts",
        "reason": "multi_segment_reconciled",
        "parts": parts,
        "reconciliation": reconciliation,
        "limitation": "segment part values are placeholders pending segment-specific multiples; corporate costs/minorities/taxes are deducted once in the parent bridge",
    }


__all__ = [
    "Segment",
    "SegmentPlan",
    "assess_segmentation",
    "reconcile_segments_to_consolidated",
]
