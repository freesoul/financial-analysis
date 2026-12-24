"""Open-vocabulary, evidence-grounded company classification.

Replaces keyword/substring/sector-table classification (``_classify_archetype``,
``_sector_from_sic``, red-flag keyword tagging) for the generic analysis path.

Design contract (mirrors the plan §3):

* A company is described with **open vocabulary** (business model, sector,
  industry, revenue mechanism, cost structure, cyclicality, capital intensity,
  regulatory environment, operational metrics) — free text, never forced into a
  fixed enum.
* **Controlled identifiers** (canonical economic concepts, valuation template
  candidates, red-flag scope names) are a *separate* field, validated against
  existing registries. Unfamiliar companies may introduce a new descriptive
  concept without inventing aliases or duplicating existing economic factors.
* Every identifier or value the AI emits must cite an ``evidence_id`` present in
  the supplied evidence. Uncited material claims are rejected (grounding).
* When no AI client (and no recorded snapshot) is provided, a deterministic
  baseline replicates the historical keyword/SIC behaviour, tagged
  ``offline_heuristic`` so callers can distinguish it from live classification.
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field

from ..company.ai import CitationError, validate_citations
from ..errors import AuthenticationError, ProviderError

# Canonical economic concepts the framework already understands. A classification
# may map to one of these, or introduce a new free-text concept (flagged), but it
# must not fabricate an alias that duplicates an existing factor.
CANONICAL_CONCEPTS = (
    "interest_rates",
    "inflation",
    "credit",
    "oil_energy",
    "semiconductor_demand_capacity",
    "software_demand",
    "consumer_demand",
    "fx",
    "tariffs",
    "supply_chain",
    "geopolitical",
    "regulatory",
)

# Valuation template ids that exist in the registry (kept in sync at runtime by
# classification callers passing ``available_templates``; this tuple is only the
# offline default used to sanity-check an AI proposal in isolation).
KNOWN_ARCHETYPES = (
    "operating company",
    "bank",
    "insurer",
    "equity REIT",
    "commodity producer",
    "regulated utility",
    "high-growth company",
)

SYSTEM_PROMPT = (
    "You classify companies for a valuation engine. Do not restrict yourself to a fixed taxonomy; "
    "describe the company in its own terms and, separately, map it to controlled identifiers only when a "
    "genuine equivalent exists. Every controlled identifier or material claim must carry evidence_ids that "
    "appear in the supplied evidence. Never invent numbers; this output is classification only, not metrics. "
    "Return strict JSON."
)

# Deterministic baseline keyword/SIC maps — retained ONLY as the offline fallback.
_BASELINE_ARCHETYPE_TOKENS = (
    ("reit", "equity REIT"),
    ("real estate investment trust", "equity REIT"),
    ("bank", "bank"),
    ("depository", "bank"),
    ("mortgage finance", "bank"),
    ("insurance", "insurer"),
    ("insurer", "insurer"),
    ("oil", "commodity producer"),
    ("gas", "commodity producer"),
    ("mining", "commodity producer"),
    ("metals", "commodity producer"),
    ("commodity", "commodity producer"),
    ("coal", "commodity producer"),
    ("utility", "regulated utility"),
    ("utilities", "regulated utility"),
)


@dataclass
class ClassificationResult:
    """Structured classification with provenance and open/controlled split."""

    archetype: str
    sector: str
    industry: str
    descriptive: dict = field(default_factory=dict)
    canonical_concepts: list = field(default_factory=list)
    template_candidates: list = field(default_factory=list)
    segment_hints: list = field(default_factory=list)
    citations: dict = field(default_factory=dict)
    source: str = "offline_heuristic"
    new_concepts: list = field(default_factory=list)
    warnings: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "archetype": self.archetype,
            "sector": self.sector,
            "industry": self.industry,
            "descriptive": self.descriptive,
            "canonical_concepts": list(self.canonical_concepts),
            "template_candidates": list(self.template_candidates),
            "segment_hints": list(self.segment_hints),
            "citations": dict(self.citations),
            "source": self.source,
            "new_concepts": list(self.new_concepts),
            "warnings": list(self.warnings),
        }


def _offline_archetype(market: dict) -> str:
    industry = " ".join(str(market.get(key) or "") for key in ("industry", "sector")).lower()
    for token, archetype in _BASELINE_ARCHETYPE_TOKENS:
        if token in industry:
            return archetype
    return "operating company"


def baseline_classification(market: dict, *, sector_fallback: str | None = None) -> ClassificationResult:
    """Deterministic classification used when AI is unavailable or fails.

    Reproduces the previous behaviour (keyword archetype) but labels its source.
    """
    industry = str(market.get("industry") or "").strip() or "unknown"
    sector = str(market.get("sector") or sector_fallback or "unknown").strip() or "unknown"
    return ClassificationResult(
        archetype=_offline_archetype(market),
        sector=sector,
        industry=industry,
        descriptive={"business_model": "unknown", "revenue_mechanism": "unknown"},
        source="offline_heuristic",
        warnings=["offline_heuristic: AI classification not available; archetype derived from keyword/SIC baseline"],
    )


def _evidence_context(evidence: list[dict], limit: int = 12000) -> str:
    rows = []
    for record in evidence:
        text = str(record.get("text") or record.get("excerpt") or "")
        if not text:
            continue
        rows.append({"evidence_id": record.get("evidence_id"), "text": text[:1500]})
        if sum(len(row["text"]) for row in rows) >= limit:
            break
    return json.dumps({"evidence": rows}, ensure_ascii=False)


def classify_company(
    ai_client,
    evidence: list[dict],
    market: dict,
    *,
    available_templates: list[str] | None = None,
    snapshot: dict | None = None,
    sector_fallback: str | None = None,
) -> ClassificationResult:
    """Produce a classification from evidence using an AI client (or a recorded snapshot).

    Falls back to :func:`baseline_classification` when no AI is available or the
    AI output fails validation.
    """
    baseline = baseline_classification(market, sector_fallback=sector_fallback)
    if snapshot is not None:
        payload = copy.deepcopy(snapshot)
        source = "recorded_snapshot"
    elif ai_client is None or not evidence:
        return baseline
    else:
        allowed = {str(item.get("evidence_id")) for item in evidence if item.get("evidence_id")}
        templates = available_templates or list(KNOWN_ARCHETYPES)
        schema = {
            "archetype": "one of the archetype vocabulary or a new free-text archetype",
            "archetype_evidence_ids": ["ID backing the archetype choice (required when archetype differs from baseline)"],
            "sector": "free text",
            "industry": "free text",
            "descriptive": {
                "business_model": "free text",
                "revenue_mechanism": "free text",
                "cost_structure": "free text",
                "cyclicality": "free text",
                "capital_intensity": "free text",
                "regulatory_environment": "free text",
                "operational_metrics": ["free text"],
            },
            "canonical_concepts": ["subset of controlled concepts, only if genuine equivalent"],
            "template_candidates": [{"template_id": "from available_templates", "rationale": "free text", "evidence_ids": ["ID"]}],
            "segments": [{"name": "free text", "business_model": "free text", "evidence_ids": ["ID"]}],
            "claims": [{"statement": "text", "evidence_ids": ["ID"], "category": "fact|hypothesis|unknown"}],
        }
        user = (
            f"Company market metadata: {json.dumps({k: market.get(k) for k in ('name', 'sector', 'industry', 'country')})}.\n"
            f"Controlled concepts: {list(CANONICAL_CONCEPTS)}.\nAvailable valuation templates: {templates}.\n"
            f"Return a JSON object resembling {json.dumps(schema)}.\n"
            f"Cite evidence_ids for every controlled identifier. Evidence:\n{_evidence_context(evidence)}"
        )
        try:
            payload = ai_client.chat_json("classification_analyst", SYSTEM_PROMPT, user, max_output_tokens=1400)
        except (AuthenticationError, ProviderError, ValueError, KeyError):
            return baseline
        source = "ai"
        try:
            validate_citations(payload, allowed)
        except CitationError as exc:
            return ClassificationResult(
                archetype=baseline.archetype,
                sector=payload.get("sector") or baseline.sector,
                industry=payload.get("industry") or baseline.industry,
                descriptive=payload.get("descriptive") or {},
                source="ai_ungrounded",
                warnings=[f"classification rejected grounding: {exc}"],
            )
    result = _coerce_classification(payload, baseline, available_templates or list(KNOWN_ARCHETYPES), source, allowed)
    return result


def _coerce_classification(payload: dict, baseline: ClassificationResult, available_templates: list[str], source: str, allowed: set | None = None) -> ClassificationResult:
    archetype = str(payload.get("archetype") or baseline.archetype).strip() or baseline.archetype
    warnings_early = []
    # A routing archetype that differs from the deterministic baseline MUST be
    # backed by cited evidence; otherwise it could silently re-route valuation.
    if allowed is not None and archetype != baseline.archetype:
        arche_ev = [e for e in (payload.get("archetype_evidence_ids") or []) if e in allowed]
        if not arche_ev:
            warnings_early.append(f"archetype_uncited_reverted_to_baseline:{archetype}->{baseline.archetype}")
            archetype = baseline.archetype
    sector = str(payload.get("sector") or baseline.sector).strip() or baseline.sector
    industry = str(payload.get("industry") or baseline.industry).strip() or baseline.industry
    descriptive = payload.get("descriptive") or {}
    concepts_raw = [str(c) for c in (payload.get("canonical_concepts") or [])]
    concepts = [c for c in concepts_raw if c in CANONICAL_CONCEPTS]
    new_concepts = [c for c in concepts_raw if c not in CANONICAL_CONCEPTS]
    candidates = []
    warnings = list(warnings_early)
    for item in payload.get("template_candidates") or []:
        tid = str((item or {}).get("template_id") or "").strip()
        if not tid:
            continue
        if tid not in available_templates:
            warnings.append(f"template_candidate_rejected:{tid}:not_in_registry")
            continue
        candidates.append({"template_id": tid, "rationale": (item or {}).get("rationale"), "evidence_ids": (item or {}).get("evidence_ids") or []})
    return ClassificationResult(
        archetype=archetype,
        sector=sector,
        industry=industry,
        descriptive=descriptive,
        canonical_concepts=concepts,
        template_candidates=candidates,
        segment_hints=payload.get("segments") or [],
        citations={c.get("statement"): c.get("evidence_ids") for c in payload.get("claims") or [] if isinstance(c, dict)},
        source=source,
        new_concepts=new_concepts,
        warnings=warnings,
    )


# ---------------------------------------------------------------------------
# Red-flag business scopes from SOURCED facts (never AI narratives as metrics)
# ---------------------------------------------------------------------------
# Maps an industry/archetype scope name to the financial facts that can populate
# it deterministically. Only produced when the fact exists and is sourced; a
# missing fact leaves the scope empty so the corresponding rule returns UNKNOWN.
def business_scopes_from_facts(archetype: str, facts: dict) -> dict:
    """Build evidence-backed red-flag ``business`` scopes from sourced facts.

    Only observable, reconciled metrics are used. Narrative descriptions from the
    classifier are NOT inserted here; that keeps AI text out of quantitative
    rules. Each populated scope carries its inputs for auditability.
    """
    scopes: dict = {}
    arch = str(archetype or "").lower()
    if "reit" in arch:
        affo_ps = (facts or {}).get("affo_per_share")
        if affo_ps is not None:
            scopes["reit_affo"] = {"affo_ps": affo_ps}
    if "bank" in arch:
        cet1 = (facts or {}).get("cet1_ratio")
        if cet1 is not None:
            scopes["bank_capital"] = {"cet1_ratio": cet1}
    if "software" in str((facts or {}).get("industry") or "").lower():
        nrr = (facts or {}).get("net_revenue_retention")
        if nrr is not None:
            scopes["software"] = {"nrr": nrr}
    return scopes


__all__ = [
    "CANONICAL_CONCEPTS",
    "KNOWN_ARCHETYPES",
    "ClassificationResult",
    "baseline_classification",
    "business_scopes_from_facts",
    "classify_company",
]
