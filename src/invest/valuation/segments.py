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

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from ..coercion import to_float
from ..errors import ValidationError

# Generic business abbreviations used to reconcile narrative segment names with XBRL
# dimension member labels (e.g. "Small Ag & Turf" vs "Small Agriculture And Turf").
_SEGMENT_ABBREVIATIONS = {
    "ag": "agriculture",
    "agri": "agriculture",
    "agr": "agriculture",
    "fin": "financial",
    "svc": "services",
    "svcs": "services",
    "intl": "international",
    "tech": "technology",
    "sys": "systems",
    "solns": "solutions",
    "pharma": "pharmaceutical",
    "med": "medical",
    "hlth": "health",
    "mfg": "manufacturing",
    "equip": "equipment",
    "prod": "products",
    "comm": "commercial",
    "corp": "corporate",
    "ent": "entertainment",
    "auto": "automotive",
    "tel": "telecommunications",
    "chem": "chemicals",
    "ind": "industrial",
}
_SEGMENT_SUFFIX_TOKENS = {"segment", "segments", "division", "divisions", "reportable", "operating", "the", "and"}


def normalize_segment_identity(name: str) -> str:
    """Return a stable comparable key for a raw segment identity (raw name preserved by caller)."""
    text = str(name or "").strip()
    if not text:
        return ""
    # Split camelCase/concatenated labels before normalising (UnitedHealthcare -> United Healthcare).
    text = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", text)
    text = text.lower().replace("&", " and ")
    tokens = [tok for tok in re.findall(r"[a-z0-9]+", text)]
    expanded = [_SEGMENT_ABBREVIATIONS.get(tok, tok) for tok in tokens]
    expanded = [tok for tok in expanded if tok not in _SEGMENT_SUFFIX_TOKENS]
    # Restore "and" only when it is meaningful inside a segment name was already removed; keys are
    # compared without stopwords so "&" vs "and" never blocks a match.
    return "".join(expanded)


def reconcile_segment_identities(hint_names: list[str], sourced_names: list[str], *, threshold: float = 0.86) -> dict:
    """Deterministically reconcile narrative/hint segment names to sourced XBRL members.

    Preserves both raw identities, requires a unique best candidate, rejects conflicting
    many-to-one merges and returns explicit unmatched/conflict records for audit.
    """
    normalized_hints = {name: normalize_segment_identity(name) for name in hint_names if str(name or "").strip()}
    normalized_sources = {name: normalize_segment_identity(name) for name in sourced_names if str(name or "").strip()}
    scored: list[tuple[float, str, str, str]] = []
    for hint, hkey in normalized_hints.items():
        if not hkey:
            continue
        for source, skey in normalized_sources.items():
            if not skey:
                continue
            if hkey == skey:
                score = 1.0
                basis = "normalized_exact"
            else:
                ratio = SequenceMatcher(None, hkey, skey).ratio()
                # Token containment supports abbreviated/expanded forms ("ag" vs "agriculture")
                # without merging unrelated segments.
                contained = hkey in skey or skey in hkey
                score = max(ratio, 0.9 if contained and min(len(hkey), len(skey)) >= 6 else 0.0)
                basis = "normalized_fuzzy" if score >= threshold else "below_threshold"
            if score >= threshold:
                scored.append((score, hint, source, basis))
    scored.sort(key=lambda item: (-item[0], item[1], item[2]))
    # Reject any hint whose best possible source is tied/nearly tied between multiple sourced
    # members. Greedy lexicographic resolution of an equal-best tie would silently assign revenue
    # to an arbitrary member.
    best_for_hint: dict[str, float] = {}
    for score, hint, _source, _basis in scored:
        best_for_hint[hint] = max(best_for_hint.get(hint, 0.0), score)
    ambiguity_tolerance = 0.02
    ambiguous_hints: dict[str, list[str]] = {}
    for score, hint, source, _basis in scored:
        if best_for_hint.get(hint, 0.0) - score <= ambiguity_tolerance:
            ambiguous_hints.setdefault(hint, []).append(source)
    matches: dict[str, dict] = {}
    used_sources: dict[str, str] = {}
    conflicts: list[dict] = []
    recorded_ambiguous: set[str] = set()
    for score, hint, source, basis in scored:
        if hint in matches or source in used_sources:
            continue
        tied_sources = sorted(set(ambiguous_hints.get(hint, [])))
        if len(tied_sources) > 1:
            if hint not in recorded_ambiguous:
                conflicts.append({"hint": hint, "sources": tied_sources, "reason": "ambiguous_source_for_hint"})
                recorded_ambiguous.add(hint)
            continue
        # If another hint has an equal/better claim on this source, flag conflict rather than guess.
        competing = [row for row in scored if row[2] == source and row[1] != hint and row[0] >= score - 1e-9]
        if competing:
            conflicts.append({"source": source, "hints": sorted({hint, *[row[1] for row in competing]}), "reason": "ambiguous_segment_identity"})
            continue
        matches[hint] = {"source": source, "score": round(score, 4), "basis": basis, "normalized": normalized_hints[hint]}
        used_sources[source] = hint
    return {
        "matches": matches,
        "unmatched_hints": [name for name in normalized_hints if name not in matches],
        "unmatched_sources": [name for name in normalized_sources if name not in used_sources],
        "conflicts": conflicts,
        "normalized": {**{f"hint:{k}": v for k, v in normalized_hints.items()}, **{f"source:{k}": v for k, v in normalized_sources.items()}},
    }


@dataclass
class Segment:
    """One business segment with its own economics.

    ``value``/``basis``/``ownership``/``method``/``source`` are the genuinely
    valued-part fields (WP3): a segment is a valued SOTP part only when an
    explicit enterprise/equity value with provenance is supplied. Revenue or
    EBITDA drivers alone never become part values.
    """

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
    value: float | None = None
    basis: str | None = None
    ownership: float | None = None
    method: str | None = None
    source: str | None = None
    subsidiary_debt_reflected: bool | None = None
    kind: str | None = None
    local_net_claims: dict | None = None

    def valued_part_missing(self) -> list[str]:
        """Named valued-part fields this segment lacks (empty means genuinely valued)."""
        missing: list[str] = []
        if to_float(self.value) is None:
            missing.append("value")
        if str(self.basis or "") not in {"enterprise_value", "equity_value"}:
            missing.append("basis")
        ownership = to_float(self.ownership)
        if ownership is None or not 0 < ownership <= 1:
            missing.append("ownership")
        if not str(self.method or "").strip():
            missing.append("method")
        if str(self.basis or "") == "equity_value" and self.subsidiary_debt_reflected is not True:
            missing.append("subsidiary_debt_reflected")
        if str(self.basis or "") == "enterprise_value":
            # EV becomes equity only after an explicit local net-claims bridge.
            if not isinstance(self.local_net_claims, dict):
                missing.append("local_net_claims")
            else:
                for key in ("excess_cash", "total_debt", "leases", "minority_interest"):
                    if self.local_net_claims.get(key) is None:
                        missing.append(f"local_net_claims.{key}")
        return missing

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
            "value": self.value,
            "basis": self.basis,
            "ownership": self.ownership,
            "method": self.method,
            "source": self.source,
            "subsidiary_debt_reflected": self.subsidiary_debt_reflected,
            "kind": self.kind,
            "local_net_claims": dict(self.local_net_claims) if isinstance(self.local_net_claims, dict) else None,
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


def reconcile_segments_to_consolidated(plan: SegmentPlan, consolidated: dict, *, tolerance: float = 0.02) -> dict:
    """Validate segment evidence against consolidated statements.

    ``consolidated`` carries at least ``revenue`` (and optionally ``ebitda``,
    ``assets``). Returns a reconciliation report; raises ValidationError on a
    double-count or an overlap that cannot be reconciled. Segment revenues that
    exceed consolidated revenue (beyond tolerance) indicate double counting; the
    excess is reported as an explicit ``unallocated`` residual only when segments
    sum *below* consolidated (a normal "corporate/other" bucket).
    """
    consolidated_revenue = to_float(consolidated.get("revenue"))
    consolidated_ebitda = to_float(consolidated.get("ebitda"))
    seg_revenue = sum(to_float(s.revenue) or 0.0 for s in plan.segments)
    seg_ebitda = sum(to_float(s.ebitda) or 0.0 for s in plan.segments)
    issues = []
    if consolidated_revenue is not None and consolidated_revenue > 0 and seg_revenue > consolidated_revenue * (1.0 + tolerance):
        issues.append(f"segment_revenue_exceeds_consolidated:{seg_revenue:.1f}>{consolidated_revenue:.1f} (double counting or overlapping revenue)")
    if consolidated_ebitda is not None and consolidated_ebitda > 0 and seg_ebitda > consolidated_ebitda * (1.0 + tolerance):
        issues.append(f"segment_ebitda_exceeds_consolidated:{seg_ebitda:.1f}>{consolidated_ebitda:.1f}")
    # Shared assets counted in more than one segment.
    shared_total = sum(to_float(s.shared_asset_share) or 0.0 for s in plan.segments)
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
    "limitation"}``. The legacy approach decision (sourced revenue/EBITDA
    drivers + passing reconciliation) is preserved for reporting compatibility,
    but WP3 separates *valued parts* from placeholders: only segments with an
    explicit value/basis/ownership/method appear in ``valued_parts`` and set
    ``sotp_valuation_ready``. Driver-only segments remain listed as
    placeholders with a per-segment ``missing_parts`` diagnosis and must never
    be consumed as part values by a sum-of-the-parts calculation.
    """
    valued_parts: list[dict] = []
    missing_parts: list[dict] = []
    for seg in plan.segments:
        missing = seg.valued_part_missing() if isinstance(seg, Segment) else ["value", "basis", "ownership", "method"]
        if missing:
            missing_parts.append({"name": seg.name, "missing": missing})
        else:
            valued_parts.append(
                {
                    "name": seg.name,
                    "basis": seg.basis,
                    "value": to_float(seg.value),
                    "ownership": to_float(seg.ownership),
                    "method": seg.method,
                    "source": seg.source or "segments_from_evidence",
                    "subsidiary_debt_reflected": seg.subsidiary_debt_reflected,
                    "kind": seg.kind,
                    "local_net_claims": dict(seg.local_net_claims) if isinstance(seg.local_net_claims, dict) else None,
                    "valued": True,
                }
            )
    diagnosis = {
        "valued_parts": valued_parts,
        "unvalued_segments": [entry["name"] for entry in missing_parts],
        "missing_parts": missing_parts,
        # Valuation-ready only when every detected segment is genuinely valued.
        "sotp_valuation_ready": bool(valued_parts) and not missing_parts and len(valued_parts) >= 2,
    }
    if not plan.is_multi_business or len(plan.segments) < 2:
        return {"approach": "consolidated", "reason": "single_business", "parts": [], "limitation": None, **diagnosis}
    valued = [s for s in plan.segments if to_float(s.revenue) is not None or to_float(s.ebitda) is not None]
    if len(valued) < 2:
        return {
            "approach": "consolidated",
            "reason": "insufficient_segment_evidence",
            "parts": [],
            "limitation": "fewer than two segments have a sourced revenue/EBITDA driver; using a consolidated methodology and disclosing the limitation",
            **diagnosis,
        }
    try:
        reconciliation = reconcile_segments_to_consolidated(plan, consolidated)
    except ValidationError as exc:
        return {
            "approach": "consolidated",
            "reason": "reconciliation_failed",
            "parts": [],
            "limitation": f"segment evidence does not reconcile to consolidated statements ({exc}); using consolidated methodology",
            **diagnosis,
        }
    if diagnosis["sotp_valuation_ready"]:
        parts = list(valued_parts)
        limitation = "all segments carry genuinely valued parts; parent bridge (ownership, eliminations, parent debt/costs/minorities/taxes) is applied once by the sum-of-the-parts calculator"
    else:
        parts = []
        for seg in valued:
            # Legacy reporting placeholder: a named segment with a sourced driver
            # but no sourced value. Explicitly not a valuation part value.
            parts.append(
                {
                    "name": seg.name,
                    "basis": "enterprise_value",
                    "value": to_float(seg.ebitda) if to_float(seg.ebitda) is not None else to_float(seg.revenue),
                    "value_driver": "ebitda" if to_float(seg.ebitda) is not None else "revenue",
                    "ownership": 1.0,
                    "method": "segment_placeholder_requires_multiple",
                    "source": "segments_from_evidence",
                    "valued": False,
                }
            )
        limitation = (
            "segment parts are placeholders pending genuinely valued segment inputs (value/basis/ownership/method); "
            "placeholder drivers must not be summed as values; corporate costs/minorities/taxes are deducted once in the parent bridge"
        )
    return {
        "approach": "sum_of_the_parts",
        "reason": "multi_segment_reconciled",
        "parts": parts,
        "reconciliation": reconciliation,
        "limitation": limitation,
        **diagnosis,
    }


__all__ = [
    "Segment",
    "SegmentPlan",
    "assess_segmentation",
    "normalize_segment_identity",
    "reconcile_segment_identities",
    "reconcile_segments_to_consolidated",
]
