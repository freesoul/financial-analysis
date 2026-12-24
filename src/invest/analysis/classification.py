"""Evidence-grounded business classification for the unified analysis pipeline.

The legacy classifier (``company.analysis._tag_text``) exposed two defects observed in real runs:
building tags from the concatenation of *all* evidence let footnote, risk-factor and comparator
mentions (a company purchasing cloud services, or a filing listing defence/banking/suppliers)
contaminate the company's own classification. This module keeps the deterministic keyword
taxonomy but restricts it to **business-descriptive** evidence that speaks about the issuer's own
activity (Item 1 / segment / business-model sections, provider industry/description), strips risk
and legal boilerplate, and reports provenance so the classification is auditable.

Open-vocabulary / AI-assisted classification (refactor plan §3) builds on this: when an
evidence-grounded AI proposal is available it takes precedence; otherwise the scoped deterministic
classification below is used and tagged ``offline_heuristic``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..company.analysis import _classify_business_model, _tag_text
from ..company.ai import CitationError, validate_citations
from ..errors import AuthenticationError, ProviderError
import copy
import json

# Sections/headers that describe what the company *does* (as opposed to what could hurt it).
_BUSINESS_HEADER = re.compile(
    r"(business\s+(segments?|overview|description|model)|item\s+1\.?\s+business|description of (the )?business|"
    r"our\s+business|principal\s+products|our\s+products|revenue\s+(model|streams?)|how\s+we\s+(make|earn)\s+money|"
    r"segments?|operations?)",
    re.IGNORECASE,
)
# Sentences that describe the issuer's own activity (company as grammatical subject of selling/making).
_BUSINESS_SENTENCE = re.compile(
    r"\b(we|the company|the group|it)\b[^.]{0,160}\b("
    r"derive|derives|provide|provides|offer|offers|sell|sells|operate|operates|manufactur|generate|generates|"
    r"develop|develops|design|designs|licens|distribut|deliver|delivers|run|runs|make|makes|produce|produces|"
    r"revenue|subscription|membership|advertis|stream|cloud|software|platform|service|product|"
    r"derived from|revenues are|revenue is"
    r")\b",
    re.IGNORECASE,
)
# Evidence that is about risks, legal boilerplate, macro/peers/facts — never the issuer's activity.
_NON_BUSINESS_KIND = {"shared_condition", "shared_condition_event", "peer_financial_metric", "sec_company_fact", "sec_company_fact_history", "fred_series"}
_NON_BUSINESS_SENTENCE = re.compile(
    r"(risk\s+factor|forward[- ]looking|safe\s+harbou?r|litigation|sanction|export\s+control|antitrust|"
    r"supplier|suppliers|third[- ]part(y|ies)\s+provid|competitors?\s+offer|may\s+(be\s+)?adversely|"
    r"could\s+(be\s+)?adversely|our\s+competitors|industry\s+in\s+which)",
    re.IGNORECASE,
)


@dataclass
class ClassificationResult:
    """Business-model classification with provenance and scoped evidence."""

    classification: str
    tags: list[str]
    source: str  # "ai_evidence_grounded" | "scoped_deterministic" | "offline_heuristic"
    evidence_ids: list[str] = field(default_factory=list)
    business_excerpt_count: int = 0
    scoping_enabled: bool = True
    note: str = ""

    def as_dict(self) -> dict:
        return {
            "classification": self.classification,
            "tags": self.tags,
            "source": self.source,
            "evidence_ids": self.evidence_ids,
            "business_excerpt_count": self.business_excerpt_count,
            "scoping_enabled": self.scoping_enabled,
            "note": self.note,
        }


def business_descriptive_evidence(evidence: list[dict]) -> list[dict]:
    """Return only evidence that describes the issuer's own economic activity."""
    selected = []
    for record in evidence:
        kind = record.get("kind")
        if kind in _NON_BUSINESS_KIND:
            continue
        text = str(record.get("text") or "")
        if not text:
            continue
        # Keep a record if it has a business section header, an issuer-activity sentence, or a
        # revenue-recognition sentence (how the issuer earns money) — all about the issuer's own activity.
        sentences = [s for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]
        business_sentences = [s for s in sentences if (_BUSINESS_SENTENCE.search(s) or _REVENUE_SENTENCE.search(s)) and not _NON_BUSINESS_SENTENCE.search(s)]
        has_header = bool(_BUSINESS_HEADER.search(text))
        if business_sentences or has_header:
            excerpt = " ".join(business_sentences) if business_sentences else text
            selected.append({**record, "classification_text": excerpt})
    return selected


# A sentence that states *how revenue is earned* — the highest-precision business signal.
_REVENUE_SENTENCE = re.compile(
    r"\b(revenue|revenues|sales)\b[^.]{0,200}\b(deriv|primaril|generat|earn|come|consist|account|"
    r"subscription|membership|advertis|licen|product|service|fee|commission|royalt|rent)",
    re.IGNORECASE,
)
# Cost / expense / accounting-treatment sentences are not revenue *sources*.
_COST_SENTENCE = re.compile(
    r"(cost of|costs? consist|expense|amorti[sz]ation|recogni[sz]ed when|deferred|impairment|included in|"
    r"consists primarily|training revenue|tax)",
    re.IGNORECASE,
)


def revenue_model_text(evidence: list[dict]) -> str:
    """Return revenue-recognition sentences (how the issuer earns money), the strongest signal."""
    parts = []
    for record in evidence:
        if record.get("kind") in _NON_BUSINESS_KIND:
            continue
        text = str(record.get("text") or "")
        if not text:
            continue
        for sentence in re.split(r"(?<=[.!?])\s+", text):
            if not _REVENUE_SENTENCE.search(sentence) or _NON_BUSINESS_SENTENCE.search(sentence) or _COST_SENTENCE.search(sentence):
                continue
            # Skip financial-statement fragments dominated by figures (tables leak through the excerpt).
            compact = sentence.replace(" ", "")
            if len(compact) and sum(c.isdigit() for c in compact) / len(compact) > 0.25:
                continue
            if sentence.count("$") >= 2:
                continue
            parts.append(sentence.strip())
    return " ".join(parts)


# Cover-page / boilerplate fragments that are not material developments.
_COVER_BOILERPLATE = re.compile(
    r"(^\s*(united states|securities and exchange commission|washington,? d\.?c)|"
    r"commission file number|employer identification|telephone|\bphone\b|\(?\d{3}\)?[- .]\d{3}[- .]\d{4}|"
    r"\b\d{1,6}\s+[A-Z][A-Za-z0-9.'\- ]{1,40}\b(street|st|avenue|ave|road|rd|boulevard|blvd|drive|dr|lane|ln|way|parkway|pkwy|circle|place)\.?\b|"
    r"zip code|postal code|incorporated (under|in) the laws|indicate by check mark|"
    r"this (annual|quarterly) report|pursuant to section 13|table of contents|"
    r"\b[A-Z][A-Za-z. ]+,\s*[A-Z]{2}\s+\d{5}(-\d{4})?\b)",
    re.IGNORECASE,
)


def is_boilerplate_or_cover(text: str) -> bool:
    """Return True when a text excerpt is a filing cover page / postal address / legal boilerplate."""
    sample = str(text or "").strip()
    if not sample:
        return True
    if _COVER_BOILERPLATE.search(sample):
        return True
    # Mostly digits/punctuation with no verb-like content is a table fragment, not a development.
    letters = sum(c.isalpha() for c in sample)
    return len(sample) >= 40 and letters / len(sample) < 0.45


def classify_business(
    evidence: list[dict],
    *,
    profile: dict | None = None,
    ai_business_payload: dict | None = None,
) -> ClassificationResult:
    """Classify the issuer's business model from evidence scoped to its own activity.

    Precedence: an evidence-grounded AI proposal (if it carries cited claims) > scoped deterministic
    keyword taxonomy > unscoped legacy heuristic (only when no scoped business evidence exists).
    """
    scoped = business_descriptive_evidence(evidence)
    profile = profile or {}
    ai_cited = False
    ai_text = ""
    if ai_business_payload:
        ai_cited = any(claim.get("evidence_ids") for claim in (ai_business_payload.get("claims") or []))
        ai_text = " ".join(str(c.get("statement") or "") for c in (ai_business_payload.get("claims") or []) if c.get("evidence_ids"))

    # Highest-precision corpus: revenue-recognition sentences + AI-cited business claims + provider
    # description. Falls back to the broader scoped corpus, then the legacy full corpus.
    revenue_text = revenue_model_text(evidence)
    market_desc = str(profile.get("description") or "")
    market_industry = str(profile.get("industry") or "")
    precision_parts = [revenue_text, ai_text]
    if market_desc and not market_desc.lower().startswith("sec sic"):
        precision_parts.append(market_desc)
    if market_industry and market_industry.lower() != "unknown":
        precision_parts.append(market_industry)
    precision_text = " ".join(part for part in precision_parts if part).strip()

    scoped_text = " ".join(str(record.get("classification_text") or "") for record in scoped)

    if precision_text:
        corpus = precision_text
        source = "ai_evidence_grounded" if ai_cited else "revenue_model_deterministic"
    elif scoped_text.strip():
        corpus = scoped_text
        source = "scoped_deterministic"
    else:
        # No scoped business evidence at all: fall back to the legacy corpus so a classification can
        # still be produced offline, but mark it explicitly.
        full_text = " ".join(str(record.get("text") or "") for record in evidence)
        tags = _tag_text(full_text)
        return ClassificationResult(
            classification=_classify_business_model(tags),
            tags=sorted(tags),
            source="offline_heuristic",
            evidence_ids=sorted({str(r.get("evidence_id")) for r in evidence if r.get("evidence_id")})[:20],
            business_excerpt_count=0,
            scoping_enabled=False,
            note="no business-descriptive evidence found; classification used the full evidence corpus",
        )

    tags = _tag_text(corpus)
    # Tags too generic to define a *business model* (they appear in strategy/risk/tech narrative). They
    # are retained for descriptive context but must not drive the model classification when a concrete
    # revenue mechanism (subscription, licensing, media, manufacturing, banking, reit...) is present.
    generic_tags = {"ai", "technology", "internet", "manufacturing", "industrial"}
    model_tags = (tags - generic_tags) or tags
    return ClassificationResult(
        classification=_classify_business_model(model_tags),
        tags=sorted(tags),
        source=source,
        evidence_ids=sorted({str(r.get("evidence_id")) for r in scoped if r.get("evidence_id")}),
        business_excerpt_count=len(scoped),
        scoping_enabled=True,
        note="classification derived from revenue-recognition / business-descriptive evidence only",
    )


# ==== Company / archetype classification (open-vocabulary, §3) ====

import copy
import json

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
class CompanyClassification:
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


def baseline_classification(market: dict, *, sector_fallback: str | None = None) -> CompanyClassification:
    """Deterministic classification used when AI is unavailable or fails.

    Reproduces the previous behaviour (keyword archetype) but labels its source.
    """
    industry = str(market.get("industry") or "").strip() or "unknown"
    sector = str(market.get("sector") or sector_fallback or "unknown").strip() or "unknown"
    return CompanyClassification(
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
) -> CompanyClassification:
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
            return CompanyClassification(
                archetype=baseline.archetype,
                sector=payload.get("sector") or baseline.sector,
                industry=payload.get("industry") or baseline.industry,
                descriptive=payload.get("descriptive") or {},
                source="ai_ungrounded",
                warnings=[f"classification rejected grounding: {exc}"],
            )
    result = _coerce_classification(payload, baseline, available_templates or list(KNOWN_ARCHETYPES), source, allowed)
    return result


def _coerce_classification(payload: dict, baseline: CompanyClassification, available_templates: list[str], source: str, allowed: set | None = None) -> CompanyClassification:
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
    return CompanyClassification(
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
    "ClassificationResult",
    "CompanyClassification",
    "business_descriptive_evidence",
    "classify_business",
    "classify_company",
    "baseline_classification",
    "business_scopes_from_facts",
    "revenue_model_text",
    "is_boilerplate_or_cover",
    "CANONICAL_CONCEPTS",
    "KNOWN_ARCHETYPES",
]
