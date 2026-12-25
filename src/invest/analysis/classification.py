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

import copy
import json
import re
from dataclasses import dataclass, field, replace

from ..company.ai import CitationError, validate_citations
from ..company.analysis import _classify_business_model, _tag_text
from ..errors import AuthenticationError, ProviderError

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
    source: str  # "ai_evidence_grounded" | "revenue_model_deterministic" | "scoped_deterministic" | "offline_heuristic"
    evidence_ids: list[str] = field(default_factory=list)
    business_excerpt_count: int = 0
    scoping_enabled: bool = True
    note: str = ""
    canonical_archetype: str = "other"
    canonical_evidence: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "classification": self.classification,
            "tags": self.tags,
            "source": self.source,
            "evidence_ids": self.evidence_ids,
            "business_excerpt_count": self.business_excerpt_count,
            "scoping_enabled": self.scoping_enabled,
            "note": self.note,
            "canonical_archetype": self.canonical_archetype,
            "canonical_evidence": copy.deepcopy(self.canonical_evidence),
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

    The scoped deterministic keyword taxonomy produces the descriptive label and the canonical
    business archetype. A cited AI proposal is advisory only: it may confirm the canonical
    archetype or refine an otherwise-unknown result to a *compatible*, evidence-supported one,
    and an incompatible AI claim is recorded as a conflict instead of rewriting the label
    (Milestone 7.2G.1). This keeps classification stable across research depths.
    """
    scoped = business_descriptive_evidence(evidence)
    profile = profile or {}
    ai_cited = False
    if ai_business_payload:
        ai_cited = any(claim.get("evidence_ids") for claim in (ai_business_payload.get("claims") or []))

    # Highest-precision deterministic corpus: revenue-recognition sentences + provider
    # description/industry. AI free text is deliberately NOT part of the corpus: it must
    # not add tags that the deterministic evidence does not support.
    revenue_text = revenue_model_text(evidence)
    market_desc = str(profile.get("description") or "")
    market_industry = str(profile.get("industry") or "")
    precision_parts = [revenue_text]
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
        canonical = canonical_business_archetype(
            tags=tags,
            revenue_model_text="",
            industry=market_industry,
            ai_payload=ai_business_payload,
            provider_description=market_desc,
        )
        return ClassificationResult(
            classification=_classify_business_model(tags),
            tags=sorted(tags),
            source="offline_heuristic",
            evidence_ids=sorted({str(r.get("evidence_id")) for r in evidence if r.get("evidence_id")})[:20],
            business_excerpt_count=0,
            scoping_enabled=False,
            note="no business-descriptive evidence found; classification used the full evidence corpus",
            canonical_archetype=canonical["archetype"],
            canonical_evidence=canonical,
        )

    tags = _tag_text(corpus)
    # Tags too generic to define a *business model* (they appear in strategy/risk/tech narrative). They
    # are retained for descriptive context but must not drive the model classification when a concrete
    # revenue mechanism (subscription, licensing, media, manufacturing, banking, reit...) is present.
    generic_tags = {"ai", "technology", "internet", "manufacturing", "industrial"}
    model_tags = (tags - generic_tags) or tags
    canonical = canonical_business_archetype(
        tags=tags,
        revenue_model_text=revenue_text,
        industry=market_industry,
        ai_payload=ai_business_payload,
        provider_description=market_desc,
        business_text=scoped_text,
        segments=profile.get("segment_financials"),
    )
    classification_label = _classify_business_model(model_tags)
    label_consistency = check_business_archetype_consistency(canonical["archetype"], business_model=classification_label)
    if label_consistency["reasons"]:
        canonical["conflicts"].append(
            {
                "source": "classification_label",
                "detail": f"open-vocabulary label '{classification_label}' is economically incompatible with canonical '{canonical['archetype']}'",
                "kept_archetype": canonical["archetype"],
                "reasons": label_consistency["reasons"],
            }
        )
    ai_used = bool(canonical["evidence"]["ai"]["used"])
    ai_conflict = any(conflict.get("source") == "ai_payload" for conflict in canonical["conflicts"])
    if source == "ai_evidence_grounded" and not ai_used:
        source = "revenue_model_deterministic"
    note = "classification derived from revenue-recognition / business-descriptive evidence only"
    if ai_conflict:
        note += "; incompatible AI proposals were rejected and recorded as conflicts"
    return ClassificationResult(
        classification=classification_label,
        tags=sorted(tags),
        source=source,
        evidence_ids=sorted({str(r.get("evidence_id")) for r in scoped if r.get("evidence_id")}),
        business_excerpt_count=len(scoped),
        scoping_enabled=True,
        note=note,
        canonical_archetype=canonical["archetype"],
        canonical_evidence=canonical,
    )


# ==== Company / archetype classification (open-vocabulary, §3) ====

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


def _classification_text(value, fallback: str = "") -> str:
    """Extract a label from a structured classification claim without leaking provenance."""
    if isinstance(value, dict):
        value = value.get("name") or value.get("primary") or value.get("value") or value.get("text")
    return value.strip() if isinstance(value, str) and value.strip() else fallback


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
    confidence: float = 0.0
    ambiguity: dict | None = None
    primary_activity: str = "unknown"
    secondary_archetypes: list = field(default_factory=list)
    segment_classifications: list = field(default_factory=list)
    supporting_evidence: dict = field(default_factory=dict)
    conflicts: list = field(default_factory=list)
    canonical_archetype: str = "other"
    canonical_evidence: dict = field(default_factory=dict)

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
            "confidence": self.confidence,
            "ambiguity": copy.deepcopy(self.ambiguity),
            "primary_activity": self.primary_activity,
            "secondary_archetypes": list(self.secondary_archetypes),
            "segment_classifications": copy.deepcopy(self.segment_classifications),
            "supporting_evidence": copy.deepcopy(self.supporting_evidence),
            "conflicts": copy.deepcopy(self.conflicts),
            "canonical_archetype": self.canonical_archetype,
            "canonical_evidence": copy.deepcopy(self.canonical_evidence),
        }


# ---------------------------------------------------------------------------
# Economic classification reconciliation (milestone 7.2G §1)
# ---------------------------------------------------------------------------
# Provider industry/sector, SIC, segment composition and business-descriptive evidence are
# independent observations of the same economics. The old baseline took the first provider token
# hit (so a machinery maker selling to oil & gas became a "commodity producer"). Reconciliation
# instead applies an explicit hierarchy:
#   * sourced segment revenue decides the primary archetype (dominant segment wins; material
#     secondary segments are exposed, and a non-dominant split is reported as ambiguity);
#   * the issuer's own activity narrative decides when segment revenue is unavailable;
#   * provider/SIC metadata only corroborates a decision and never overrides a clear activity
#     signal;
#   * mentions of CUSTOMERS, SUPPLIERS or INPUTS are not the issuer's own activity.
# The regexes describe generic economic mechanisms (what is produced/sold/made, to whom), never
# company names or tickers.

_ACTIVITY_ARCHETYPE_ORDER = (
    "managed care",
    "bank",
    "insurer",
    "equity REIT",
    "regulated utility",
    "railroad",
    "airline",
    "semiconductor foundry",
    "commodity producer",
    "operating company",
)


def _phrase_pattern(*phrases: str) -> re.Pattern:
    """Compile phrases into a word-boundary regex (plural/gerund/*and*/*&* tolerant)."""
    separator = r"(?:\s+and\s+|\s*&\s*|[\s\-/]+)"
    parts = []
    for phrase in phrases:
        words = [word for word in phrase.split() if word.lower() not in {"and", "&"}]
        parts.append(separator.join(re.escape(word) for word in words))
    return re.compile(r"(?<![^\W_])(?:" + "|".join(parts) + r")(?:s|es|ing)?(?![^\W_])", re.IGNORECASE)


# Specialized activity mechanisms. A match means the text describes the issuer (or the provider
# industry/segment) performing this activity, not merely naming the sector.
_ACTIVITY_PATTERNS = (
    (
        "bank",
        _phrase_pattern(
            "bank holding",
            "banking group",
            "commercial bank",
            "retail bank",
            "investment bank",
            "universal bank",
            "mortgage finance",
            "mortgage lending",
            "depository",
            "depository institution",
            "credit union",
            "savings bank",
            "accepts deposits",
            "accept deposits",
            "takes deposits",
            "deposit-taking",
            "net interest income",
            "lending activities",
            "extends loans",
            "loan portfolio",
            "bank and financial holding",
            "financial holding company",
        ),
    ),
    (
        "managed care",
        _phrase_pattern(
            "managed care",
            "health maintenance organization",
            "medical loss ratio",
            "medical care ratio",
            "health benefits",
            "health care benefits",
            "healthcare benefits",
            "health care coverage",
            "healthcare coverage",
            "medical coverage",
            "medicare advantage",
            "people served",
            "individuals served",
            "members served",
            "medical claims",
            "health plan",
            "health plans",
            "healthcare plans",
            "medical service plans",
            "hospital and medical service plans",
        ),
    ),
    (
        "railroad",
        _phrase_pattern(
            "railroad",
            "railroads",
            "rail transportation",
            "freight railroad",
            "freight rail",
            "rail network",
            "line-haul",
            "intermodal",
            "carload",
            "trainload",
        ),
    ),
    (
        "airline",
        _phrase_pattern(
            "airline",
            "airlines",
            "air transportation",
            "scheduled air transportation",
            "passenger airline",
            "passenger airlines",
            "available seat miles",
            "revenue passenger miles",
            "load factor",
            "aircraft fleet",
            "airfare",
            "commercial aviation",
        ),
    ),
    (
        "semiconductor foundry",
        _phrase_pattern(
            "semiconductor foundry",
            "semiconductor wafer fabrication",
            "wafer fabrication",
            "wafer foundry",
            "semiconductor manufacturing",
            "semiconductor manufacturer",
            "semiconductor production",
            "chip manufacturing",
            "integrated circuit manufacturing",
            "contract chipmaker",
            "pure-play foundry",
            "process technologies",
        ),
    ),
    (
        "insurer",
        _phrase_pattern(
            "insurance premiums",
            "premium income",
            "gross premiums",
            "net premiums",
            "underwriting income",
            "underwriting profit",
            "policyholder",
            "underwrites insurance",
            "underwrites policies",
            "writes insurance",
            "insurance product",
            "reinsurance",
        ),
    ),
    (
        "equity REIT",
        _phrase_pattern(
            "reit",
            "real estate investment trust",
            "rental income",
            "rent revenue",
            "property rentals",
            "rents properties",
            "rents its properties",
        ),
    ),
    (
        "regulated utility",
        _phrase_pattern(
            "regulated utility",
            "electric utility",
            "gas utility",
            "water utility",
            "rate base",
            "regulated rates",
            "power distribution",
            "electricity distribution",
            "natural gas distribution",
            "electric power generation",
            "independent power producer",
            "public utility",
            "investor-owned utility",
        ),
    ),
)

# STRONG constituents: phrases that by themselves describe the specialized economic mechanism, as
# opposed to weak/ambiguous mentions ("offers insurance products", "writes insurance", a narrative
# name-dropping banks). A specialized archetype matched only via a weak constituent may be
# downgraded when provider metadata affirmatively describes a generic operating business; a strong
# one is kept and the provider conflict is disclosed instead. Commodity producers are always strong
# when matched, because _commodity_excerpts already requires production/sale context.
_STRONG_ACTIVITY_PATTERNS = {
    "bank": _phrase_pattern(
        "bank holding",
        "commercial bank",
        "accepts deposits",
        "accept deposits",
        "deposits",
        "net interest income",
        "lending",
        "loan portfolio",
        "depositor",
    ),
    "insurer": _phrase_pattern("insurance premiums", "premium income", "underwriting", "policyholder", "reinsur"),
    "managed care": _phrase_pattern(
        "managed care",
        "medical loss ratio",
        "medical care ratio",
        "health benefits",
        "health care benefits",
        "healthcare benefits",
        "health care coverage",
        "healthcare coverage",
        "medicare advantage",
        "medical service plans",
        "hospital and medical service plans",
    ),
    "railroad": _phrase_pattern(
        "railroad",
        "railroads",
        "rail transportation",
        "freight railroad",
        "freight rail",
        "rail network",
        "line-haul",
        "intermodal",
    ),
    "airline": _phrase_pattern(
        "airline",
        "air transportation",
        "scheduled air transportation",
        "passenger airline",
        "available seat miles",
        "revenue passenger miles",
        "aircraft fleet",
        "commercial aviation",
    ),
    "semiconductor foundry": _phrase_pattern(
        "semiconductor foundry",
        "semiconductor wafer fabrication",
        "wafer fabrication",
        "wafer foundry",
        "semiconductor manufacturing",
        "semiconductor manufacturer",
        "semiconductor production",
        "chip manufacturing",
        "integrated circuit manufacturing",
        "contract chipmaker",
        "pure-play foundry",
    ),
    "equity REIT": _phrase_pattern("reit", "real estate investment trust", "rental income", "rent revenue", "property rentals", "rents properties", "rents its properties"),
    "regulated utility": _phrase_pattern(
        "regulated utility",
        "electric utility",
        "gas utility",
        "water utility",
        "rate base",
        "regulated rates",
        "power distribution",
        "electricity distribution",
        "natural gas distribution",
        "public utility",
        "investor-owned utility",
    ),
}

# Commodity terms only imply a producer when the text ties them to production/sale by the issuer.
_COMMODITY_TERM_RE = _phrase_pattern(
    "crude oil",
    "natural gas",
    "oil",
    "gas",
    "coal",
    "lithium",
    "copper",
    "gold",
    "silver",
    "minerals",
    "mineral",
    "metals",
    "metal",
    "mining",
    "iron ore",
    "commodities",
    "commodity",
    "refined products",
    "petroleum",
    "oil and gas",
    "oil & gas",
)
_PRODUCTION_CONTEXT_RE = re.compile(
    r"\b(?:produc(?:e|es|ed|ing|tion)|producers?|extract(?:s|ed|ing|ion)|min(?:e|es|ed|ing)|miners?|drill(?:s|ed|ing)?|refin(?:e|es|ed|ing)|"
    r"sell(?:s|ing)?|sold|sale(?:s)? of|exploration (?:and|&) production|e&p|upstream|midstream|downstream)\b",
    re.IGNORECASE,
)

# Contexts in which an industry token names a customer, supplier, input or exposure instead of the
# issuer's own activity ("sells equipment to oil companies", "exposed to the price of gas", ...).
_EXPOSURE_OBJECT_RE = re.compile(
    r"\b(?:producers?\s+and\s+consumers?|consumers?\s+of|purchas(?:e|es|ing)|buys?|buying|inputs?|exposed to|exposure to|demand (?:for|from)|price(?:s)? of|"
    r"sales? (?:to|into)|used (?:in|by|for)|use in|serv(?:e|es|ing|ic\w*)|customers?|clients?|suppliers?|we\s+(?:carry|transport|haul|ship|move))\b[^.;]{0,50}$",
    re.IGNORECASE,
)
# Macro / monetary-authority / risk-factor context: a token here is NOT the issuer's own activity, even
# when the phrase is superficially a sector mechanism ("actions taken by central banks to counter
# inflation, including raising interest rates"). This keeps risk-factor boilerplate out of classification.
_NON_ISSUER_CONTEXT_RE = re.compile(
    r"\b(?:central banks?|monetary (?:policy|authorit)|inflation|interest rates?|recession|geopolitical|"
    r"risk factors?|may (?:be )?(?:adversely|materially)|could (?:be )?adversely|could (?:materially )?impair|"
    r"material adverse effect|(?:may|might|could|will|would)\s+(?:adversely\s+)?affect\b|"
    r"impair the value|uncertaint\w*|macroeconomic|"
    r"self-insurance|self insurance|health insurance|medical insurance|dental insurance|employee benefits?|"
    r"insurance (?:costs?|coverage|premiums? paid|expense)|restricted cash|"
    r"blood bank|data bank|food bank|memory bank|gene bank|bank accounts?|security deposits?|deposits? (?:with|at|held)|"
    r"deposit insurance|bank of the|indemnif\w*|reputational|litigation|adversely|increased (?:insurance )?premiums|"
    r"higher (?:insurance )?premiums|insurance premiums (?:paid|increased|rose|higher|costs?))\b",
    re.IGNORECASE,
)
_EXPOSURE_OFFERING_RE = re.compile(
    r"\b(?:sell(?:s|ing)?|sold|suppl(?:y|ies|ying)|provid(?:e|es|ing)|offer(?:s|ing)?|deliver(?:s|ing)?|distribut(?:e|es|ing)|manufactur(?:e|es|ing)|design(?:s|ing)?|"
    r"software|platforms?|equipment|machinery|systems?|components?|services?|solutions?|products?|supplies|tools?|instruments?)"
    r"\b[^.;]{0,60}?\b(?:to|for|in|into|within)\b[^.;]{0,40}$",
    re.IGNORECASE,
)
_EXPOSURE_AFTER_RE = re.compile(
    r"^\s*(?:we\s+)?(?:(?:carry|transport|haul|ship|move)\b|"
    r"(?:(?:[&/,\-]|and)\s*)?(?:\w+\s+){0,1}?(?:production|extraction|drilling|refining|exploration)?\s*"
    r"(?:equipment|machinery|machine|services?|supplies|suppliers?|tools?|instruments?|components?|systems?|software|platforms?|technology|customers?|clients?|"
    r"brokers?|brokerage|agencies|advisory|distributors?|retailers?|vehicles?|engines?|turbines?|generators?|motors?|pumps?|valves?)\b)",
    re.IGNORECASE,
)

# Manufacturing/equipment activity is a hard operating-company signal that can contradict a
# specialized label. Generic services/products are soft: a bank or REIT also provides services.
_OPERATING_HARD_RE = re.compile(
    r"\b(?:manufactur(?:e|es|ing|ed)|assembl(?:e|es|ing|ed)|fabricat(?:e|es|ing|ed)|design(?:s|ing|ed)?|develop(?:s|ing|ed)?|produc(?:e|es|ing))\b"
    r"[^.;]{0,70}\b(?:equipment|machinery|machine|components?|systems?|devices?|instruments?|tools?|vehicles?|engines?|turbines?|pumps?|robots?|appliances?|semiconductors?|chips?)\b"
    r"|\b(?:sell|sells|selling|sold|distribut(?:e|es|ing|or)|suppl(?:y|ies|ying))\b"
    r"[^.;]{0,50}\b(?:equipment|machinery|machine|components?|systems?|devices?|instruments?|tools?|vehicles?|engines?|turbines?|pumps?|software|platforms?)\b",
    re.IGNORECASE,
)
_OPERATING_SOFT_RE = re.compile(
    r"\b(?:provid(?:e|es|ing)|offer(?:s|ing)?|deliver(?:s|ing)?|sell(?:s|ing)?|distribut(?:e|es|ing)|operat(?:e|es|ing))\b"
    r"[^.;]{0,70}\b(?:services?|solutions?|products?|software|platforms?|applications?|subscriptions?|fees?)\b"
    r"|\b(?:payment processing|payment network|transaction processing|merchant acquiring|digital payments|software|saas|subscription|platform)\b",
    re.IGNORECASE,
)
_OPERATING_NOUN_RE = re.compile(
    r"\b(?:equipment|machinery|machine|manufactur\w*|components?|systems?|devices?|instruments?|tools?|software|platforms?|services?|solutions?|supplies|products?|technology|industrial|"
    r"retail(?:ers?|ing)?|brokers?|brokerage|distributors?|semiconductors?|chips?|appliances?|vehicles?|engines?|turbines?|generators?|motors?|pumps?|valves?)\b",
    re.IGNORECASE,
)


def _excerpt(text: str, start: int, end: int, width: int = 60, limit: int = 240) -> str:
    return text[max(0, start - width) : min(len(text), end + width)].strip()[:limit]


def _is_financial_table_fragment(text: str) -> bool:
    """True for numeric financial-statement rows (e.g. 'Net interest income (expense) 316 114 843 519').

    A table row is a sequence dominated by figures/percentages, not prose. Income-statement line items
    ("Net interest income", "Operating income") appear in nearly every income statement, so a row must never
    be treated as a description of the issuer's own business mechanism.
    """
    tokens = str(text or "").split()
    if len(tokens) < 3:
        return False
    numeric = sum(1 for tok in tokens if re.fullmatch(r"\(?-?\$?[\d][\d,\.]*\)?%?|NM|—|-", tok))
    parens_or_percent = len(re.findall(r"\(|\)|%", text or ""))
    return numeric / len(tokens) >= 0.30 or parens_or_percent >= 3


def _mentions_as_exposure(text: str, start: int, end: int) -> bool:
    """True when the token at ``start`` names a customer/supplier/input rather than the issuer."""
    prefix = re.split(r"[.;!?]", text[max(0, start - 90) : start])[-1]
    if _EXPOSURE_OBJECT_RE.search(prefix) or _EXPOSURE_OFFERING_RE.search(prefix):
        return True
    tail = re.split(r"[.;!?]", text[end : end + 60])[0]
    return bool(_EXPOSURE_AFTER_RE.search(tail))


# Provider industry/sector labels are bare nouns ("Banks - Diversified", "Insurance - Diversified",
# "Media - Content") where the noun itself is the whole description. These are admitted ONLY in
# noun_phrases mode (provider/segment labels), never in free-text narrative where an incidental mention
# ("self-insurance", "customer deposits invoiced") would contaminate classification.
_PROVIDER_NOUN_PATTERNS = (
    ("bank", _phrase_pattern("bank", "banks", "banking")),
    ("managed care", _phrase_pattern("managed care", "healthcare plans", "health plans", "medical service plans", "hospital and medical service plans")),
    ("railroad", _phrase_pattern("railroad", "railroads", "rail transportation", "line-haul operating", "line-haul")),
    ("airline", _phrase_pattern("airline", "airlines", "air transportation", "scheduled air transportation")),
    ("semiconductor foundry", _phrase_pattern("semiconductor foundry", "semiconductor manufacturing", "semiconductors and related devices")),
    ("insurer", _phrase_pattern("insurance", "insurer", "insurers", "reinsurance")),
    ("equity REIT", _phrase_pattern("reit", "real estate investment trust")),
    ("regulated utility", _phrase_pattern("utilities", "electric utility", "gas utility", "water utility", "regulated utility")),
    ("commodity producer", _phrase_pattern("oil & gas integrated", "oil & gas e&p", "oil & gas production", "petroleum refining", "mining", "metals", "commodities")),
)


def _commodity_excerpts(text: str, *, noun_phrases: bool) -> list[str]:
    """Excerpts where the issuer produces/sells a commodity (not a customer or input)."""
    excerpts = []
    for match in _COMMODITY_TERM_RE.finditer(text):
        start, end = match.span()
        if text[max(0, start - 5) : start].lower().strip().endswith("data"):
            continue  # data mining is a software activity, not a commodity
        if _mentions_as_exposure(text, start, end):
            continue
        own = noun_phrases
        prefix = re.split(r"[.;!?]", text[max(0, start - 90) : start])[-1]
        verbs = list(_PRODUCTION_CONTEXT_RE.finditer(prefix))
        if verbs and not re.search(r"\b(?:to|for|in|into|equipment|machinery|services?|supplies|tools?|components?|systems?|customers?|clients?)\b", prefix[verbs[-1].end() :], re.IGNORECASE):
            own = True
        tail = re.split(r"[.;!?]", text[end : end + 60])[0]
        if re.match(r"\s*(?:is |are |was |were )?(?:produced|extracted|mined|drilled|refined|sold|sales?)\b", tail, re.IGNORECASE):
            own = True
        if re.match(r"\s*(?:production|exploration|extraction|mining|drilling|refining|e&p|mines?|operations?|properties|assets|projects|sites|producers?|miners?)\b", tail, re.IGNORECASE):
            own = True
        if own:
            excerpts.append(_excerpt(text, start, end))
    return excerpts


def _activity_evidence(text: str, *, noun_phrases: bool = False) -> dict:
    """Classify an activity narrative into an archetype with its matched evidence excerpts.

    ``noun_phrases`` is used for provider industries/segment names, where a bare noun
    ("machinery", "oil & gas integrated") is the whole description rather than a sentence.
    """
    sample = " ".join(str(text or "").split())
    matches: dict[str, list[str]] = {}
    strong: set[str] = set()
    if not sample:
        return {"archetype": None, "matches": matches, "hard_operating": False, "strong": strong}
    for archetype, pattern in _ACTIVITY_PATTERNS:
        excerpts = []
        strong_pattern = _STRONG_ACTIVITY_PATTERNS.get(archetype)
        for match in pattern.finditer(sample):
            if _mentions_as_exposure(sample, match.start(), match.end()):
                continue
            sentence = re.split(r"[.;!?]", sample[max(0, match.start() - 120) : match.end() + 20])[-1]
            if _NON_ISSUER_CONTEXT_RE.search(sentence) or _is_financial_table_fragment(sentence):
                continue
            excerpts.append(_excerpt(sample, match.start(), match.end()))
            if strong_pattern is not None and strong_pattern.search(match.group(0)):
                strong.add(archetype)
        if excerpts:
            matches[archetype] = excerpts
    if noun_phrases:
        for archetype, pattern in _PROVIDER_NOUN_PATTERNS:
            if archetype in matches:
                continue
            match = pattern.search(sample)
            if match is None or _mentions_as_exposure(sample, match.start(), match.end()):
                continue
            matches[archetype] = [_excerpt(sample, *match.span())]
    # Semiconductor manufacturing *equipment/materials* suppliers are operating-company
    # toolmakers, not wafer foundries. Require foundry/wafer fabrication evidence rather than
    # the bare "semiconductor manufacturing" substring.
    if "semiconductor foundry" in matches:
        kept_foundry = [
            excerpt
            for excerpt in matches["semiconductor foundry"]
            if not (
                re.search(r"\b(?:equipment|materials|machinery|tools)\b", excerpt, re.IGNORECASE)
                and not re.search(r"\b(?:foundry|wafer|fabrication)\b", excerpt, re.IGNORECASE)
            )
        ]
        if kept_foundry:
            matches["semiconductor foundry"] = kept_foundry
        else:
            matches.pop("semiconductor foundry", None)
            strong.discard("semiconductor foundry")
    commodity = _commodity_excerpts(sample, noun_phrases=noun_phrases)
    if commodity:
        matches["commodity producer"] = commodity
        strong.add("commodity producer")
    if noun_phrases and "regulated utility" in matches and "commodity producer" in matches and re.search(r"\b(?:utilit(?:y|ies)|distribution)\b", sample, re.IGNORECASE):
        matches.pop("commodity producer")
        strong.discard("commodity producer")
    hard = [_excerpt(sample, match.start(), match.end()) for match in _OPERATING_HARD_RE.finditer(sample)]
    specialized = [archetype for archetype in matches if archetype != "operating company"]
    if hard:
        matches["operating company"] = hard
    elif not specialized:
        soft = [_excerpt(sample, match.start(), match.end()) for match in _OPERATING_SOFT_RE.finditer(sample)]
        if soft:
            matches["operating company"] = soft
    if noun_phrases and not matches and _OPERATING_NOUN_RE.search(sample):
        matches["operating company"] = [sample[:160]]
    archetype = min(matches, key=lambda item: (_ACTIVITY_ARCHETYPE_ORDER.index(item), -len(matches[item]))) if matches else None
    return {"archetype": archetype, "matches": matches, "hard_operating": bool(hard), "strong": strong}


def _primary_activity_text(evidence: list[dict]) -> str:
    if not evidence:
        return ""
    parts = [revenue_model_text(evidence)]
    parts.extend(str(record.get("classification_text") or "") for record in business_descriptive_evidence(evidence))
    # Some own-activity sentences ("accepts deposits", "underwrites insurance") are not matched by
    # the legacy business-sentence scoper. Admit them only when an activity mechanism matches and
    # the sentence is not risk/supplier boilerplate, so evidence scoping is not weakened.
    for record in evidence:
        if record.get("kind") in _NON_BUSINESS_KIND:
            continue
        for sentence in re.split(r"(?<=[.!?])\s+", str(record.get("text") or "")):
            if not sentence.strip() or _NON_BUSINESS_SENTENCE.search(sentence) or _NON_ISSUER_CONTEXT_RE.search(sentence) or _is_financial_table_fragment(sentence):
                continue
            if _activity_evidence(sentence)["archetype"] is not None:
                parts.append(sentence.strip())
    return " ".join(dict.fromkeys(part for part in parts if part)).strip()


def _as_float(value) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _as_share(value) -> float | None:
    number = _as_float(value)
    if number is None:
        return None
    if number > 1.0:
        number /= 100.0
    return min(1.0, max(0.0, number))


def _normalise_segments(raw) -> list[dict]:
    """Normalise list-of-dicts or name->financials segment evidence into rows."""
    if not raw:
        return []
    pairs = raw.items() if isinstance(raw, dict) else ((None, item) for item in raw)
    rows = []
    for name_key, value in pairs:
        if not isinstance(value, dict):
            value = {"revenue": value}
        name = str(value.get("name") or name_key or "").strip()
        if not name:
            continue
        rows.append(
            {
                "name": name,
                "revenue": _as_float(value.get("revenue")),
                "ebitda": _as_float(value.get("ebitda")),
                "revenue_share": _as_share(value.get("revenue_share", value.get("share"))),
                "description": str(value.get("description") or "").strip(),
                "business_model": str(value.get("business_model") or "").strip(),
            }
        )
    return rows


def _segment_classifications(raw) -> list[dict]:
    rows = _normalise_segments(raw)
    total_revenue = sum(row["revenue"] for row in rows if row["revenue"] is not None and row["revenue"] > 0)
    for row in rows:
        if row["revenue_share"] is None and total_revenue > 0 and row["revenue"] is not None:
            row["revenue_share"] = round(row["revenue"] / total_revenue, 6)
        activity = _activity_evidence(" ".join(part for part in (row["name"], row["description"], row["business_model"]) if part), noun_phrases=True)
        row["archetype"] = activity["archetype"]
        row["material"] = (row["revenue_share"] or 0.0) >= 0.25
    return rows


# ---------------------------------------------------------------------------
# Canonical business archetype (Milestone 7.2G.1 item 2)
# ---------------------------------------------------------------------------
# The open-vocabulary classification label is descriptive only. Accounting bridges and
# valuation routing need one *closed* archetype that cannot be flipped by depth-dependent
# AI free text. The canonical names below are stable; deterministic evidence decides the
# archetype, and an AI proposal may only confirm it or refine an otherwise-unknown result
# to a compatible, evidence-supported archetype. An incompatible AI claim is recorded as a
# conflict, never applied.
CANONICAL_BUSINESS_ARCHETYPES = (
    "media_streaming",
    "software_saas",
    "consumer_staples",
    "consumer_services_restaurant",
    "pharmaceuticals",
    "industrial_equipment",
    "commodity_producer",
    "bank",
    "managed_care",
    "railroad",
    "airline",
    "semiconductor_foundry",
    "insurer",
    "reit",
    "utility",
    "diversified",
    "other",
)

# Fixed precedence when several mechanisms are present. Specialized financial/real-asset
# mechanisms first, then recurring-revenue models, then product/consumer models.
_CANONICAL_PRIORITY = (
    "managed_care",
    "bank",
    "railroad",
    "insurer",
    "reit",
    "utility",
    "airline",
    "semiconductor_foundry",
    "commodity_producer",
    "media_streaming",
    "software_saas",
    "pharmaceuticals",
    "consumer_services_restaurant",
    "industrial_equipment",
    "consumer_staples",
)

_RECONCILE_TO_CANONICAL = {
    "bank": "bank",
    "managed care": "managed_care",
    "railroad": "railroad",
    "airline": "airline",
    "semiconductor foundry": "semiconductor_foundry",
    "insurer": "insurer",
    "equity REIT": "reit",
    "regulated utility": "utility",
    "commodity producer": "commodity_producer",
}

_STREAMING_MEDIA_RE = re.compile(
    r"\b(?:streaming (?:content|service|services|platform|video|entertainment|subscribers?)|"
    r"media and content|membership fees?|monthly membership|subscribers?|subscriber growth|"
    r"content (?:production|investment|spend|amortization)|"
    r"film and television|television series|movies and series|media and entertainment)\b",
    re.IGNORECASE,
)
_MEDIA_INDUSTRY_RE = re.compile(r"\b(?:media|entertainment|broadcast(?:ing)?|streaming|film|television|publishing)\b", re.IGNORECASE)

_SOFTWARE_RE = re.compile(
    r"\b(?:software|saas|software[\s-]+as[\s-]+a[\s-]+service|cloud (?:platform|software|services|computing)|"
    r"subscription licen[cs]es?|perpetual licen[cs]e|annual recurring revenue|enterprise software|application software|"
    r"licen[cs]e (?:our|its) (?:products?|software)|licen[cs]ing (?:our|its) (?:products?|software))\b",
    re.IGNORECASE,
)
_SOFTWARE_INDUSTRY_RE = re.compile(r"\b(?:software|saas|cloud|application software|systems software|information technology services)\b", re.IGNORECASE)
_SOFTWARE_REVENUE_RE = re.compile(
    r"\b(?:software|saas|cloud)\b[^.;]{0,60}\b(?:subscriptions?|licen[cs]es?|recurring revenue)\b"
    r"|\b(?:subscriptions?|licen[cs]es?|sell(?:s|ing)?)\b[^.;]{0,50}\b(?:software|saas|cloud)\b",
    re.IGNORECASE,
)
_CONSUMER_PRODUCTS_RE = re.compile(r"\b(?:apparel|footwear|clothing|fashion|luxury|athletic|branded consumer (?:goods|products))\b", re.IGNORECASE)
_INDUSTRIAL_SPECIFIC_RE = re.compile(r"\b(?:industrial|machinery|engines?|turbines?|vehicles?|manufacturing equipment)\b", re.IGNORECASE)

_PHARMA_RE = re.compile(
    r"\b(?:drug (?:products?|candidates?|pipeline|development)|pharmaceuticals?|biopharmaceuticals?|"
    r"prescription (?:drugs?|medicines?)|clinical (?:trials?|programs?|development)|pipeline of (?:drugs?|candidates?|therapies?)|"
    r"fda[\s-]+approved|vaccines?|therapies|medicines)\b",
    re.IGNORECASE,
)
_PHARMA_INDUSTRY_RE = re.compile(r"\b(?:pharmaceuticals?|drug manufacturers?|biotechnology|biopharmaceutical|life sciences)\b", re.IGNORECASE)

_RESTAURANT_RE = re.compile(r"\b(?:restaurants?|fast[\s-]+food|quick[\s-]+service|food service|coffee shops?|company[\s-]+operated restaurants?|franchise(?:d)? restaurants?|dining)\b", re.IGNORECASE)
_RESTAURANT_INDUSTRY_RE = re.compile(r"\b(?:restaurants?|fast food|food service|dining)\b", re.IGNORECASE)

_CONSUMER_STAPLES_RE = re.compile(
    r"\b(?:consumer (?:packaged )?goods|packaged foods?|food and beverages?|beverages?|household products?|"
    r"personal care products?|grocery|supermarkets?|tobacco|snack foods?|dairy|branded (?:foods?|beverages?|consumer products?))\b",
    re.IGNORECASE,
)
_CONSUMER_STAPLES_INDUSTRY_RE = re.compile(r"\b(?:packaged foods?|beverages?|household products?|personal products?|consumer staples|food distribution|tobacco|confectioners?)\b", re.IGNORECASE)

_EQUIPMENT_MECHANISM_RE = re.compile(
    r"\b(?:manufactur(?:e|es|ed|ing)|assembl(?:e|es|ed|ing)|fabricat(?:e|es|ed|ing)|design(?:s|ed|ing)?|produc(?:e|es|ed|ing)|"
    r"sell(?:s|ing)?|sold|suppl(?:y|ies|ying)|distribut(?:e|es|ing))\b[^.;]{0,90}?"
    r"\b(?:equipment|machinery|machine tools?|components?|systems?|devices?|instruments?|tools?|vehicles?|engines?|turbines?|pumps?|valves?|robots?|automation)\b",
    re.IGNORECASE,
)
_EQUIPMENT_INDUSTRY_RE = re.compile(
    r"\b(?:machinery|equipment|industrial|manufacturing|machine tools?|farm & heavy construction|electrical equipment|automation|engines?|turbines?|pumps?|valves?|vehicles?|components?|tools?)\b",
    re.IGNORECASE,
)

_AI_ARCHETYPE_PATTERNS = (
    ("bank", _phrase_pattern("bank", "banking", "lender", "deposit-taking", "depositary")),
    ("managed_care", _phrase_pattern("managed care", "health insurer", "health insurance", "health benefits", "health plan")),
    ("railroad", _phrase_pattern("railroad", "railroads", "rail transportation", "freight rail")),
    ("insurer", _phrase_pattern("insurer", "insurance", "underwriter", "reinsurance")),
    ("reit", _phrase_pattern("reit", "real estate investment trust")),
    ("utility", _phrase_pattern("utility", "regulated utility", "electric utility", "gas utility")),
    ("airline", _phrase_pattern("airline", "airlines", "air transportation", "passenger airline")),
    ("semiconductor_foundry", _phrase_pattern("semiconductor foundry", "semiconductor manufacturer", "wafer fabrication", "semiconductor manufacturing")),
    ("commodity_producer", _phrase_pattern("commodity producer", "oil and gas producer", "oil and gas production", "mining company", "upstream oil")),
    ("media_streaming", _phrase_pattern("streaming", "media", "entertainment", "content business", "content production")),
    ("software_saas", _phrase_pattern("software", "saas", "cloud")),
    ("pharmaceuticals", _phrase_pattern("pharmaceutical", "pharma", "biotech", "drug")),
    ("consumer_services_restaurant", _phrase_pattern("restaurant", "fast food", "food service")),
    ("industrial_equipment", _phrase_pattern("equipment", "machinery", "industrial manufacturer")),
    ("consumer_staples", _phrase_pattern("consumer goods", "consumer staples", "packaged food", "beverage")),
    ("diversified", _phrase_pattern("diversified", "conglomerate")),
)


def _pattern_excerpt(pattern: re.Pattern, text: str) -> str:
    match = pattern.search(text)
    return _excerpt(text, match.start(), match.end()) if match else text[:160].strip()


def _canonical_signals(*, tags, revenue_model_text: str, provider_description: str, industry: str, business_text: str) -> dict[str, dict]:
    """Extract deterministic archetype signals with their evidence and strength."""
    tag_set = {str(tag).strip().lower() for tag in (tags or ()) if str(tag).strip()}
    revenue = " ".join(str(revenue_model_text or "").split())
    business = " ".join(str(business_text or "").split())
    description = " ".join(str(provider_description or "").split())
    industry_text = " ".join(str(industry or "").split())
    narrative = " ".join(part for part in (revenue, business, description) if part)
    label_text = " ".join(part for part in (industry_text, description) if part)
    signals: dict[str, dict] = {}

    def add(archetype: str, evidence: str, *, strong: bool) -> None:
        row = signals.setdefault(archetype, {"strong": False, "evidence": []})
        row["strong"] = row["strong"] or strong
        excerpt = str(evidence or "").strip()
        if excerpt and excerpt not in row["evidence"]:
            row["evidence"].append(excerpt[:240])

    # Recurring media / software mechanisms. A bare "media" tag (e.g. a software vendor's "Digital Media"
    # segment) must NOT imply streaming media: media_streaming requires an actual streaming/membership/
    # subscriber mechanism, or a media label with no software signal present (e.g. a software company whose
    # creative "Digital Media" segment is software subscriptions must remain software_saas).
    software_present = bool(_SOFTWARE_RE.search(narrative)) or bool({"software", "cloud"} & tag_set) or bool(_SOFTWARE_INDUSTRY_RE.search(label_text))
    if _STREAMING_MEDIA_RE.search(narrative):
        add("media_streaming", _pattern_excerpt(_STREAMING_MEDIA_RE, narrative), strong=True)
    elif re.fullmatch(r"\s*(?:streaming|streaming media|video streaming|streaming services?)\s*", narrative, re.IGNORECASE):
        add("media_streaming", narrative.strip(), strong=True)
    elif "media" in tag_set and ("subscription" in tag_set or _MEDIA_INDUSTRY_RE.search(label_text)) and not software_present:
        add("media_streaming", "media + subscription/membership tags", strong="subscription" in tag_set)
    elif ("media" in tag_set or _MEDIA_INDUSTRY_RE.search(industry_text)) and not software_present:
        add("media_streaming", _pattern_excerpt(_MEDIA_INDUSTRY_RE, label_text) if label_text else "media tag", strong=False)

    consumer_products = bool(_CONSUMER_PRODUCTS_RE.search(narrative) or _CONSUMER_PRODUCTS_RE.search(industry_text))
    physical_product = bool(_EQUIPMENT_MECHANISM_RE.search(narrative) or consumer_products)
    software_revenue = bool(_SOFTWARE_REVENUE_RE.search(" ".join((revenue, business))) or _SOFTWARE_INDUSTRY_RE.search(industry_text))
    if (_SOFTWARE_RE.search(narrative) or ({"software", "cloud"} & tag_set and "subscription" in tag_set)) and (software_revenue or not physical_product):
        add("software_saas", _pattern_excerpt(_SOFTWARE_RE, narrative), strong=software_revenue or not physical_product)
    elif not physical_product and (
        {"software", "cloud"} & tag_set
        or _SOFTWARE_INDUSTRY_RE.search(label_text)
        or ("subscription" in tag_set and re.search(r"\b(?:recurring|licen[cs]e|platform|enterprise|digital)\b", narrative, re.IGNORECASE))
    ):
        add("software_saas", _pattern_excerpt(_SOFTWARE_INDUSTRY_RE, label_text) if label_text else "software subscription/recurring-revenue tags", strong=False)

    if _PHARMA_RE.search(narrative):
        add("pharmaceuticals", _pattern_excerpt(_PHARMA_RE, narrative), strong=True)
    elif {"pharmaceuticals", "biotechnology"} & tag_set or _PHARMA_INDUSTRY_RE.search(label_text):
        add("pharmaceuticals", _pattern_excerpt(_PHARMA_INDUSTRY_RE, label_text) if label_text else "pharmaceutical tags", strong=False)

    if _RESTAURANT_RE.search(narrative):
        add("consumer_services_restaurant", _pattern_excerpt(_RESTAURANT_RE, narrative), strong=True)
    elif _RESTAURANT_INDUSTRY_RE.search(label_text) or ({"hospitality"} & tag_set and _RESTAURANT_RE.search(narrative)):
        add("consumer_services_restaurant", _pattern_excerpt(_RESTAURANT_INDUSTRY_RE, label_text) if label_text else "hospitality tag", strong=False)

    if _CONSUMER_STAPLES_RE.search(narrative):
        add("consumer_staples", _pattern_excerpt(_CONSUMER_STAPLES_RE, narrative), strong=True)
    elif {"consumer_goods", "food_beverage"} & tag_set or _CONSUMER_STAPLES_INDUSTRY_RE.search(label_text):
        add("consumer_staples", _pattern_excerpt(_CONSUMER_STAPLES_INDUSTRY_RE, label_text) if label_text else "consumer tags", strong=False)

    equipment = _EQUIPMENT_MECHANISM_RE.search(narrative)
    if equipment and (not consumer_products or _INDUSTRIAL_SPECIFIC_RE.search(equipment.group(0))):
        add("industrial_equipment", _excerpt(narrative, equipment.start(), equipment.end()), strong=True)
    elif not consumer_products and ("manufacturing" in tag_set or _EQUIPMENT_INDUSTRY_RE.search(label_text)):
        add("industrial_equipment", _pattern_excerpt(_EQUIPMENT_INDUSTRY_RE, label_text) if label_text else "manufacturing tag", strong=False)

    # Specialized economic mechanisms (bank/insurer/REIT/utility/commodity) reuse the
    # customer/supplier-aware activity detector: a machinery maker selling to oil and gas
    # producers must not become a commodity producer.
    provider_activity = _activity_evidence(industry_text, noun_phrases=True)
    for source_name, text, noun_phrases in (
        ("revenue_model", revenue, False),
        ("business_text", business, False),
        ("provider_description", description, False),
        ("industry", industry_text, True),
    ):
        if not text:
            continue
        activity = _activity_evidence(text, noun_phrases=noun_phrases)
        canonical_name = _RECONCILE_TO_CANONICAL.get(activity["archetype"])
        if canonical_name is None:
            continue
        excerpts = activity["matches"].get(activity["archetype"]) or []
        corroborated = (
            source_name in {"revenue_model", "business_text"}
            and provider_activity.get("archetype") == activity["archetype"]
            and activity["archetype"] != "operating company"
        )
        add(
            canonical_name,
            excerpts[0] if excerpts else text[:160],
            strong=(activity["archetype"] in activity["strong"] and source_name != "industry") or corroborated,
        )
    return signals


def _select_canonical(signals: dict[str, dict]) -> tuple[str, str]:
    for archetype in _CANONICAL_PRIORITY:
        if signals.get(archetype, {}).get("strong"):
            return archetype, "strong"
    for archetype in _CANONICAL_PRIORITY:
        if archetype in signals:
            return archetype, "weak"
    return "other", "none"


def _canonical_segment_decision(segments) -> dict:
    """Map sourced segment revenue to the canonical taxonomy; expose material secondaries."""
    rows = _normalise_segments(segments)
    if not rows:
        return {"dominant": None, "secondary": [], "diversified": False, "rows": [], "coverage": 0.0}
    total_revenue = sum(row["revenue"] for row in rows if row["revenue"] is not None and row["revenue"] > 0)
    for row in rows:
        if row["revenue_share"] is None and total_revenue > 0 and row["revenue"] is not None:
            row["revenue_share"] = round(row["revenue"] / total_revenue, 6)
        text = " ".join(part for part in (row["name"], row["description"], row["business_model"]) if part)
        signals = _canonical_signals(tags=(), revenue_model_text=text, provider_description="", industry=text, business_text="")
        # A segment label alone (e.g. a software vendor's "Digital Media" segment) is metadata, not a
        # mechanism: keep only strong mechanism signals before selecting the segment archetype.
        for name in list(signals):
            if not signals[name].get("strong"):
                del signals[name]
        row["canonical_archetype"] = _select_canonical(signals)[0]
    shared = [row for row in rows if row["revenue_share"] is not None]
    coverage = sum(float(row["revenue_share"]) for row in shared)
    if not shared or coverage < 0.9:
        return {"dominant": None, "secondary": [], "diversified": False, "rows": rows, "coverage": coverage}
    totals: dict[str, float] = {}
    for row in shared:
        totals[row["canonical_archetype"]] = totals.get(row["canonical_archetype"], 0.0) + row["revenue_share"]
    ranked = sorted(shared, key=lambda row: (-totals[row["canonical_archetype"]], -float(row["revenue_share"]), -row["ebitda"] if row.get("ebitda") is not None else float("inf"), str(row["name"])))
    largest = ranked[0]
    secondary = list(dict.fromkeys(row["canonical_archetype"] for row in ranked[1:] if row["revenue_share"] >= 0.25 and row["canonical_archetype"] not in {"other", largest["canonical_archetype"]}))
    if largest["canonical_archetype"] == "other":
        return {"dominant": None, "secondary": secondary, "diversified": bool(secondary), "rows": rows, "coverage": coverage}
    return {"dominant": largest, "secondary": secondary, "diversified": False, "rows": rows, "coverage": coverage}


def _ai_claimed_archetypes(ai_payload: dict | None) -> dict[str, dict]:
    """Map AI business-model free text to canonical archetype claims (advisory only)."""
    claimed: dict[str, dict] = {}
    if not isinstance(ai_payload, dict):
        return claimed
    statements: list[tuple[str, bool]] = []
    for key in ("claims", "key_findings", "understanding"):
        for item in ai_payload.get(key) or []:
            if isinstance(item, dict):
                text = str(item.get("statement") or item.get("text") or "").strip()
                if text:
                    statements.append((text, bool(item.get("evidence_ids"))))
            elif isinstance(item, str):
                statements.append((item, False))
    if ai_payload.get("classification"):
        statements.append((str(ai_payload["classification"]), False))
    for text, cited in statements:
        lowered = text.lower()
        if re.search(r"\b(?:not|rather than|instead of)\b", lowered):
            continue
        for archetype, pattern in _AI_ARCHETYPE_PATTERNS:
            if pattern.search(text):
                row = claimed.setdefault(archetype, {"statement": text[:240], "cited": cited})
                row["cited"] = row["cited"] or cited
    return claimed


def _canonical_compatible(left: str, right: str) -> bool:
    """Compatibility for AI refinement: same archetype or an explicitly unknown one."""
    return left == right or "other" in {left, right} or "diversified" in {left, right}


def canonical_business_archetype(
    *,
    tags,
    revenue_model_text: str = "",
    industry: str = "",
    ai_payload: dict | None = None,
    provider_description: str = "",
    business_text: str = "",
    segments=None,
) -> dict:
    """Return the canonical, depth-stable business archetype with evidence and conflicts.

    Deterministic signals (revenue-model text, scoped business text, tags, provider
    industry/description, sourced segment revenue) decide the archetype. An AI payload may
    only refine an otherwise-unknown result to a compatible, evidence-supported archetype;
    an AI claim that contradicts a deterministic archetype is recorded under ``conflicts``
    and never applied. The function has no depth parameter by design: identical evidence
    yields an identical archetype.
    """
    signals = _canonical_signals(
        tags=tags,
        revenue_model_text=revenue_model_text,
        provider_description=provider_description,
        industry=industry,
        business_text=business_text,
    )
    # Metadata alone cannot establish a specialized economic mechanism.
    for name in _RECONCILE_TO_CANONICAL.values():
        if name in signals and not signals[name]["strong"]:
            del signals[name]
    deterministic, strength = _select_canonical(signals)
    text_archetype = deterministic
    conflicts: list[dict] = []

    segment_decision = _canonical_segment_decision(segments)
    dominant = segment_decision["dominant"]
    if dominant is not None:
        segment_archetype = dominant["canonical_archetype"]
        if text_archetype not in {"other", segment_archetype}:
            conflicts.append(
                {
                    "source": "segment_revenue",
                    "detail": f"segment revenue implies '{segment_archetype}' but business evidence implies '{text_archetype}'",
                    "kept_archetype": segment_archetype,
                    "rejected_archetype": text_archetype,
                }
            )
        deterministic, strength = segment_archetype, "strong"
    elif segment_decision["diversified"]:
        deterministic, strength = "diversified", "strong"

    segment_signals = [
        _canonical_signals(tags=(), revenue_model_text=" ".join((row["name"], row["description"], row["business_model"])), provider_description="", industry="", business_text="")
        for row in segment_decision["rows"]
    ]
    equipment_strong = signals.get("industrial_equipment", {}).get("strong") or any(row.get("industrial_equipment", {}).get("strong") for row in segment_signals)
    commodity_strong = signals.get("commodity_producer", {}).get("strong") or any(row.get("commodity_producer", {}).get("strong") for row in segment_signals)
    secondary = list(segment_decision["secondary"])
    if equipment_strong and commodity_strong and (deterministic == "industrial_equipment" or (deterministic == "commodity_producer" and "industrial_equipment" in secondary)):
        rejected = "commodity_producer" if deterministic == "industrial_equipment" else "industrial_equipment"
        if rejected not in secondary:
            secondary.append(rejected)
        conflicts.append(
            {
                "source": "manufacturing_commodity_exposure",
                "detail": "Manufacturing and commodity signals coexist; sourced revenue composition determines the primary activity when available.",
                "kept_archetype": deterministic,
                "rejected_archetype": rejected,
            }
        )

    ai_claims = _ai_claimed_archetypes(ai_payload)
    ai_used = False
    if ai_claims:
        if deterministic == "other":
            supported = [archetype for archetype in ai_claims if archetype in signals and ai_claims[archetype]["cited"]]
            if len(supported) == 1:
                deterministic, strength, ai_used = supported[0], "weak", True
        elif deterministic != "diversified":
            for archetype, claim in ai_claims.items():
                if archetype != deterministic and not _canonical_compatible(deterministic, archetype):
                    conflicts.append(
                        {
                            "source": "ai_payload",
                            "detail": f"AI claimed '{archetype}' but deterministic evidence implies '{deterministic}'; claim rejected",
                            "kept_archetype": deterministic,
                            "rejected_archetype": archetype,
                            "statement": claim["statement"],
                            "cited": claim["cited"],
                        }
                    )

    confidence = {"strong": 0.8, "weak": 0.5, "none": 0.2}[strength]
    if dominant is not None:
        confidence = max(confidence, min(0.9, 0.6 + 0.3 * float(dominant["revenue_share"])))
    if ai_used:
        confidence = 0.45
    elif deterministic in ai_claims:
        confidence = min(0.95, confidence + 0.05)
    if conflicts:
        confidence = max(0.2, confidence - 0.05)
    evidence = {
        "deterministic_archetype": text_archetype,
        "strength": strength if not ai_used else "ai_refined",
        "signals": {archetype: signals[archetype] for archetype in _CANONICAL_PRIORITY if archetype in signals},
        "segments": {
            "coverage": segment_decision["coverage"],
            "dominant": dominant["canonical_archetype"] if dominant is not None else None,
            "rows": [{"name": row["name"], "revenue_share": row["revenue_share"], "canonical_archetype": row["canonical_archetype"]} for row in segment_decision["rows"]],
            "secondary_archetypes": segment_decision["secondary"],
        },
        "ai": {
            "claimed": {archetype: claim["statement"] for archetype, claim in ai_claims.items()},
            "used": ai_used,
        },
    }
    return {
        "archetype": deterministic,
        "confidence": round(min(0.95, max(0.05, confidence)), 2),
        "evidence": evidence,
        "conflicts": conflicts,
        "secondary_archetypes": secondary,
    }


# ---------------------------------------------------------------------------
# Archetype consistency (canonical / open-vocabulary / valuation template)
# ---------------------------------------------------------------------------
_CANONICAL_VALUATION_FAMILY = {
    "bank": "bank",
    "insurer": "insurer",
    "reit": "reit",
    "utility": "utility",
    "commodity_producer": "commodity",
}

_TEMPLATE_VALUATION_FAMILY = {
    "bank_residual_income": "bank",
    "insurer_valuation": "insurer",
    "reit_nav_affo": "reit",
    "regulated_utility_valuation": "utility",
    "commodity_normalized_cycle": "commodity",
    "finite_resource_valuation": "commodity",
}

_SPECIALIZED_OPEN_TOKENS = {
    "bank": {"bank", "banks", "banking", "lender", "lending", "depository", "deposits", "financial"},
    "insurer": {"insurer", "insurers", "insurance", "underwriting", "underwriter", "reinsurance", "policyholder"},
    "reit": {"reit", "reits", "rental", "real estate", "property", "properties"},
    "utility": {"utility", "utilities", "regulated", "rate base", "power", "electric", "electricity", "water", "gas distribution"},
    "commodity_producer": {"commodity", "commodities", "oil", "gas", "mining", "miner", "miners", "extraction", "upstream", "e&p", "metals", "energy", "production"},
}

_GENERIC_OPERATING_LABELS = {"operating company", "high-growth company", "diversified company", "diversified", "conglomerate", "other", "unknown"}

# canonical -> (compatible label tokens, conflicting label phrases)
_OPERATING_OPEN_TOKENS = {
    "media_streaming": (
        {"media", "streaming", "entertainment", "content", "broadcast", "broadcasting", "film", "television", "publishing", "subscription", "advertising"},
        (
            "consumer goods",
            "consumer staples",
            "retail",
            "bank",
            "banking",
            "software",
            "saas",
            "cloud",
            "pharmaceutical",
            "pharma",
            "restaurant",
            "commodity",
            "oil and gas",
            "mining",
            "reit",
            "utility",
            "insurance",
            "equipment",
            "machinery",
        ),
    ),
    "software_saas": (
        {"software", "saas", "cloud", "platform", "subscription", "technology", "internet", "enterprise", "digital"},
        (
            "media",
            "streaming",
            "entertainment",
            "film",
            "television",
            "consumer goods",
            "consumer staples",
            "retail",
            "bank",
            "pharmaceutical",
            "restaurant",
            "commodity",
            "oil and gas",
            "mining",
            "reit",
            "utility",
            "insurance",
        ),
    ),
    "pharmaceuticals": (
        {
            "pharmaceutical",
            "pharmaceuticals",
            "pharma",
            "biotech",
            "biotechnology",
            "drug",
            "drugs",
            "medicine",
            "medicines",
            "healthcare",
            "health",
            "life sciences",
            "pipeline",
            "vaccine",
            "vaccines",
        },
        (
            "media",
            "streaming",
            "software",
            "consumer goods",
            "consumer staples",
            "retail",
            "bank",
            "restaurant",
            "commodity",
            "oil and gas",
            "mining",
            "reit",
            "utility",
            "insurance",
            "equipment",
            "machinery",
        ),
    ),
    "consumer_services_restaurant": (
        {"restaurant", "restaurants", "food", "beverage", "beverages", "food service", "fast food", "hospitality", "dining", "consumer services", "franchise"},
        (
            "consumer goods",
            "consumer staples",
            "media",
            "software",
            "bank",
            "pharmaceutical",
            "commodity",
            "oil and gas",
            "mining",
            "reit",
            "utility",
            "insurance",
            "equipment",
            "machinery",
        ),
    ),
    "industrial_equipment": (
        {"industrial", "equipment", "machinery", "manufacturing", "manufacturer", "components", "systems", "automation", "tools", "engines", "turbines", "vehicles", "machines"},
        ("media", "software", "bank", "insurance", "reit", "utility", "pharmaceutical", "restaurant", "consumer goods", "consumer staples"),
    ),
    "consumer_staples": (
        {"consumer", "consumer goods", "consumer staples", "food", "foods", "beverage", "beverages", "household", "personal care", "retail", "brand", "branded", "grocery", "supermarket", "tobacco"},
        ("media", "streaming", "software", "bank", "insurance", "reit", "utility", "pharmaceutical", "restaurant", "commodity", "oil and gas", "mining", "equipment", "machinery"),
    ),
    "managed_care": (
        {"managed care", "health", "healthcare", "health care", "medical", "benefits", "insurance", "health plan", "health plans", "medicare", "medicaid"},
        ("bank", "banking", "equipment", "machinery", "semiconductor", "airline", "reit", "utility", "commodity", "oil and gas", "mining"),
    ),
    "airline": (
        {"airline", "airlines", "aviation", "air transportation", "passenger", "flight", "aircraft", "travel"},
        ("bank", "insurance", "reit", "utility", "semiconductor", "software", "pharmaceutical", "restaurant", "commodity", "mining", "equipment", "machinery"),
    ),
    "railroad": (
        {"railroad", "railroads", "rail", "freight", "line-haul", "intermodal", "locomotive", "carload", "transportation"},
        ("bank", "insurance", "reit", "utility", "semiconductor", "software", "pharmaceutical", "restaurant", "commodity", "mining", "equipment", "machinery"),
    ),
    "semiconductor_foundry": (
        {"semiconductor", "semiconductors", "foundry", "wafer", "chip", "chips", "integrated circuit", "manufacturing", "technology"},
        ("bank", "insurance", "reit", "utility", "airline", "restaurant", "consumer goods", "consumer staples", "pharmaceutical", "software"),
    ),
}


def _label_contains(label: str, token: str) -> bool:
    lowered = label.lower()
    if " " in token:
        return token in lowered
    return token in set(re.split(r"[^a-z0-9&]+", lowered))


def _operating_label_reason(canonical: str, label: str) -> str | None:
    compatible, conflicts = _OPERATING_OPEN_TOKENS[canonical]
    lowered = label.lower()
    if any(phrase in lowered for phrase in conflicts):
        return f"business_incompatible:{label}"
    if lowered in _GENERIC_OPERATING_LABELS:
        return None
    if not any(_label_contains(lowered, token) for token in compatible):
        return f"business_incompatible:{label}"
    return None


def _specialized_label_reason(canonical: str, label: str) -> str | None:
    compatible = _SPECIALIZED_OPEN_TOKENS[canonical]
    if any(_label_contains(label, token) for token in compatible):
        return None
    return f"business_incompatible:{label}"


def check_business_archetype_consistency(
    canonical_archetype: str,
    *,
    open_archetype: str | None = None,
    business_model: str | None = None,
    valuation_template: str | None = None,
) -> dict:
    """Flag economic incompatibility between canonical, open-vocabulary and template labels.

    Returns every reason the labels disagree so callers can surface (not silently apply)
    a contradiction such as a streaming-media canonical archetype carrying a
    "consumer goods business" label, a bank routed to an operating-company template, or
    an equipment maker relabelled as a commodity producer.
    """
    canonical = str(canonical_archetype or "other").strip().lower()
    result = {
        "compatible": True,
        "canonical_archetype": canonical,
        "valuation_family": _CANONICAL_VALUATION_FAMILY.get(canonical, "operating"),
        "reasons": [],
    }
    if canonical not in CANONICAL_BUSINESS_ARCHETYPES:
        result["compatible"] = False
        result["reasons"].append(f"unknown_canonical_archetype:{canonical}")
        return result
    if canonical not in {"other", "diversified"}:
        for field_name, label in (("open_archetype", open_archetype), ("business_model", business_model)):
            text = str(label or "").strip()
            if not text:
                continue
            reason = _specialized_label_reason(canonical, text) if canonical in _SPECIALIZED_OPEN_TOKENS else _operating_label_reason(canonical, text)
            if reason:
                result["reasons"].append(f"{field_name}:{reason}")
    if valuation_template:
        template = str(valuation_template)
        template_family = _TEMPLATE_VALUATION_FAMILY.get(template, "operating")
        required = {result["valuation_family"]}
        if required == {"commodity"}:
            required = {"commodity", "operating"}
        elif required == {"utility"}:
            required = {"utility", "operating"}
        if template_family not in required:
            result["reasons"].append(f"template_family_incompatible:{template}:{template_family}")
    result["compatible"] = not result["reasons"]
    return result


def _ordered_archetypes(items) -> list[str]:
    unique = list(dict.fromkeys(str(item) for item in items if item))
    return sorted(unique, key=lambda item: (_ACTIVITY_ARCHETYPE_ORDER.index(item) if item in _ACTIVITY_ARCHETYPE_ORDER else len(_ACTIVITY_ARCHETYPE_ORDER), item))


def _segment_archetype_decision(rows: list[dict]) -> dict:
    """Pick the dominant segment archetype; expose material secondary businesses/conflict."""
    shared = [row for row in rows if row.get("revenue_share") is not None]
    if not shared:
        return {"dominant": None, "secondary": [], "competing": [], "conflict": False, "unknown_dominant": False, "partial": False}
    if sum(float(row["revenue_share"]) for row in shared) < 0.9:
        # Explicit shares that do not cover substantially all revenue cannot decide the primary.
        return {"dominant": None, "secondary": [], "competing": [], "conflict": False, "unknown_dominant": True, "partial": True}
    ranked = sorted(shared, key=lambda row: (-float(row["revenue_share"]), -row["ebitda"] if row.get("ebitda") is not None else float("inf"), str(row["name"])))
    largest = ranked[0]
    if not largest.get("archetype"):
        return {"dominant": None, "secondary": [], "competing": [], "conflict": False, "unknown_dominant": True, "partial": False}
    secondary = []
    material_others = []
    for row in ranked[1:]:
        if not row.get("archetype") or row["archetype"] == largest["archetype"]:
            continue
        if row["revenue_share"] >= 0.25:
            material_others.append(row)
            if row["archetype"] not in secondary:
                secondary.append(row["archetype"])
    conflict = bool(material_others) and largest["revenue_share"] <= 0.55
    competing = _ordered_archetypes([largest["archetype"], *secondary]) if conflict else []
    return {"dominant": largest, "secondary": secondary, "competing": competing, "conflict": conflict, "unknown_dominant": False, "partial": False}


def _sic_archetype(code: str, description: str) -> str | None:
    """Map a standard SIC code/description to an archetype (supporting evidence only)."""
    digits = re.sub(r"\D", "", str(code or ""))
    description_activity = _activity_evidence(description, noun_phrases=True)["archetype"] if description else None
    if digits.startswith("6798"):
        return "equity REIT"
    major = digits[:2]
    if major in {"60", "61"}:
        return "bank"
    if major == "63":
        return "insurer"
    if major == "49":
        return "regulated utility"
    if major == "45":
        return "airline"
    if major in {"10", "12", "13", "14", "29"}:
        # Equipment/service suppliers in extractive SIC groups are operating companies.
        return "operating company" if description_activity == "operating company" else "commodity producer"
    return description_activity


def _ambiguity_evidence(segment_rows: list[dict], primary: dict, provider: str | None, sic: str | None) -> dict:
    return {
        "segments": [{"name": row["name"], "revenue_share": row["revenue_share"], "archetype": row["archetype"]} for row in segment_rows if (row.get("revenue_share") or 0.0) >= 0.25],
        "primary_activity": primary["archetype"],
        "provider": provider,
        "sic": sic,
    }


def _ambiguity(status: str, competing: list[str], segment_rows: list[dict], primary: dict, provider: str | None, sic: str | None) -> dict:
    return {"status": status, "competing_archetypes": competing, "evidence": _ambiguity_evidence(segment_rows, primary, provider, sic)}


def reconcile_economic_classification(market: dict | None, *, evidence: list[dict] | None = None, segments: list | dict | None = None) -> dict:
    """Reconcile segment composition, own-activity evidence, provider and SIC metadata.

    Returns the chosen archetype with confidence, ambiguity/conflict details, secondary
    businesses, segment classifications and auditable supporting evidence. Deterministic and
    offline: no AI, network or company-specific rules.
    """
    market = market or {}
    industry = _classification_text(market.get("industry"))
    sector = _classification_text(market.get("sector"))
    description = str(market.get("description") or "").strip()
    if description.lower().startswith("sec sic"):
        description = ""
    sic_raw = market.get("sic") or market.get("sic_code")
    if isinstance(sic_raw, dict):
        sic_raw = sic_raw.get("code") or sic_raw.get("sic")
    sic_code = str(sic_raw or "").strip()
    sic_description = str(market.get("sic_description") or market.get("sicDescription") or "").strip()

    primary_text = _primary_activity_text(evidence or [])
    primary = _activity_evidence(primary_text)
    description_activity = _activity_evidence(description, noun_phrases=True)
    provider_industry = _activity_evidence(industry, noun_phrases=True)
    provider_sector = _activity_evidence(sector, noun_phrases=True)
    if provider_industry.get("archetype") and provider_industry["archetype"] != "operating company":
        provider = provider_industry
    elif provider_sector.get("archetype") and provider_sector["archetype"] != "operating company":
        provider = provider_sector
    else:
        provider = provider_industry if provider_industry.get("archetype") else provider_sector
    provider_archetype = provider["archetype"]
    description_archetype = description_activity["archetype"]
    sic_archetype = _sic_archetype(sic_code, sic_description)
    segment_rows = _segment_classifications(segments if segments is not None else market.get("segment_financials"))
    segment_decision = _segment_archetype_decision(segment_rows)

    conflicts: list[dict] = []
    secondary: list[str] = []
    ambiguity = None
    chosen_source = "default"

    def note_conflict(reference: str, reference_value: str | None, other: str, other_value: str | None) -> None:
        if reference_value and other_value and reference_value != other_value:
            conflicts.append({"sources": [reference, other], "detail": f"{reference} implies '{reference_value}' but {other} implies '{other_value}'"})

    dominant = segment_decision["dominant"]
    if dominant is not None:
        archetype = dominant["archetype"]
        chosen_source = "segment_revenue"
        confidence = 0.55 + min(0.15, max(0.0, (dominant["revenue_share"] - 0.55) * 0.5))
        secondary = list(segment_decision["secondary"])
        if primary["archetype"] == archetype:
            confidence += 0.15
        elif primary["archetype"]:
            note_conflict("segment_revenue", archetype, "primary_activity", primary["archetype"])
        if description_archetype == archetype:
            confidence += 0.10
        else:
            note_conflict("segment_revenue", archetype, "provider_description", description_archetype)
        if provider_archetype == archetype:
            confidence += 0.10
        else:
            note_conflict("segment_revenue", archetype, "provider", provider_archetype)
        if sic_archetype == archetype:
            confidence += 0.05
        else:
            note_conflict("segment_revenue", archetype, "sic", sic_archetype)
        if segment_decision["conflict"]:
            ambiguity = _ambiguity("material_conflict", segment_decision["competing"], segment_rows, primary, provider_archetype, sic_archetype)
        elif primary["archetype"] and primary["archetype"] != archetype:
            ambiguity = _ambiguity("material_conflict", _ordered_archetypes([archetype, primary["archetype"]]), segment_rows, primary, provider_archetype, sic_archetype)
    elif primary["archetype"]:
        archetype = primary["archetype"]
        chosen_source = "primary_activity"
        confidence = 0.5
        specialized = [item for item in primary["matches"] if item != "operating company"]
        if len(specialized) > 1:
            ambiguity = _ambiguity("material_conflict", _ordered_archetypes(specialized), segment_rows, primary, provider_archetype, sic_archetype)
        elif specialized and primary["hard_operating"]:
            ambiguity = _ambiguity("material_conflict", _ordered_archetypes([*specialized, "operating company"]), segment_rows, primary, provider_archetype, sic_archetype)
        if description_archetype == archetype:
            confidence += 0.10
        if provider_archetype == archetype:
            confidence += 0.10
        if sic_archetype == archetype:
            confidence += 0.05
        for label, value in (("provider_description", description_archetype), ("provider", provider_archetype), ("sic", sic_archetype)):
            note_conflict("primary_activity", archetype, label, value)
        # Corroboration guard: a specialized archetype inferred from narrative is kept when it rests on a
        # STRONG constituent (a phrase that by itself describes the mechanism: "accepts deposits", "underwriting
        # income", "rate base", a REIT's rental income, commodity production). A provider label that merely says
        # "operating company" cannot override such a mechanism. Only a WEAK specialized mention (e.g. an
        # e-commerce/fintech "offering insurance products", a software firm name-dropping banks), uncorroborated
        # by description/SIC/segments, is downgraded when provider metadata affirmatively indicates a generic
        # operating business. Either way the disagreement is surfaced as material_conflict, never hidden.
        if archetype != "operating company" and not primary["hard_operating"]:
            material_segments = {row["archetype"] for row in segment_rows if row.get("archetype") and (row.get("revenue_share") or 0.0) >= 0.25}
            corroborating = [value for value in (description_archetype, provider_archetype, sic_archetype) if value == archetype] + [*secondary]
            if archetype in material_segments:
                corroborating.append("segments")
            operating_signal = "operating company" in {description_archetype, provider_archetype, sic_archetype} | material_segments
            if not corroborating and operating_signal:
                competing = _ordered_archetypes([*specialized, "operating company"])
                ambiguity = _ambiguity("material_conflict", competing, segment_rows, primary, provider_archetype, sic_archetype)
                if "operating company" in material_segments:
                    note_conflict("primary_activity", archetype, "segments", "operating company")
                if archetype not in primary["strong"]:
                    archetype = "operating company"
                    chosen_source = "primary_activity_downgraded_to_operating"
                    confidence = 0.4
    elif description_archetype and (description_archetype == "operating company" or description_archetype in description_activity["strong"]):
        archetype = description_archetype
        chosen_source = "provider_description"
        confidence = 0.35
        if provider_archetype == archetype:
            confidence += 0.10
        if sic_archetype == archetype:
            confidence += 0.05
        for label, value in (("provider", provider_archetype), ("sic", sic_archetype)):
            note_conflict("provider_description", archetype, label, value)
    elif provider_archetype:
        archetype = provider_archetype
        chosen_source = "provider"
        confidence = 0.3
        if sic_archetype == archetype:
            confidence += 0.05
        note_conflict("provider", archetype, "sic", sic_archetype)
    elif sic_archetype:
        archetype = sic_archetype
        chosen_source = "sic"
        confidence = 0.25
    else:
        archetype = "operating company"
        chosen_source = "default"
        confidence = 0.2

    if chosen_source in {"provider", "sic"} and archetype != "operating company":
        archetype = "operating company"
        chosen_source = "default"
        confidence = 0.2

    # Insufficient-evidence disclosure for metadata-only decisions. It must never overwrite an
    # ambiguity already established by the activity branch: a strong specialized classification
    # with a provider conflict keeps its material_conflict and competing archetypes.
    if ambiguity is None and chosen_source not in {"primary_activity", "primary_activity_downgraded_to_operating"} and not segment_decision["conflict"] and (segment_decision["dominant"] is None):
        competing = _ordered_archetypes([archetype, "operating company"] if archetype != "operating company" else [archetype])
        ambiguity = _ambiguity("insufficient_evidence", competing, segment_rows, primary, provider_archetype, sic_archetype)
        if segment_decision.get("partial"):
            ambiguity["evidence"]["reason"] = "segment revenue shares do not cover substantially all revenue"
        else:
            ambiguity["evidence"]["reason"] = "dominant segment activity is unknown" if segment_decision["unknown_dominant"] else "no business-descriptive activity evidence"

    if ambiguity:
        confidence = min(confidence, 0.5 if ambiguity["status"] == "material_conflict" else 0.4)
    confidence = round(min(0.95, max(0.05, confidence)), 2)
    primary_activity = (primary["matches"].get(primary["archetype"], [""])[0] if primary["archetype"] else "") or (primary_text[:240] if primary_text else "unknown")

    warnings = []
    if ambiguity:
        warnings.append(f"classification_ambiguity:{ambiguity['status']}")
    warnings.extend(f"classification_conflict:{conflict['sources'][0]}_vs_{conflict['sources'][1]}" for conflict in conflicts)

    return {
        "archetype": archetype,
        "archetype_source": chosen_source,
        "confidence": confidence,
        "ambiguity": ambiguity,
        "primary_activity": primary_activity,
        "secondary_archetypes": secondary,
        "segment_classifications": segment_rows,
        "conflicts": conflicts,
        "warnings": warnings,
        "supporting_evidence": {
            "primary_activity": {"archetype": primary["archetype"], "matches": primary["matches"], "source": "business_descriptive_evidence" if primary_text else "unavailable"},
            "provider_description": {"text": description or None, "archetype": description_archetype},
            "provider": {"industry": industry or None, "sector": sector or None, "archetype": provider_archetype},
            "sic": {"code": sic_code or None, "description": sic_description or None, "archetype": sic_archetype},
            "segments": [{"name": row["name"], "revenue": row["revenue"], "revenue_share": row["revenue_share"], "archetype": row["archetype"]} for row in segment_rows],
        },
    }


def _offline_archetype(market: dict) -> str:
    return reconcile_economic_classification(market)["archetype"]


def _segment_hints(segment_rows: list[dict]) -> list[dict]:
    return [{"name": row["name"], "business_model": row["archetype"] or "unknown", "revenue": row["revenue"], "revenue_share": row["revenue_share"]} for row in segment_rows]


def baseline_classification(market: dict, *, sector_fallback: str | None = None, evidence: list[dict] | None = None, segments: list | dict | None = None) -> CompanyClassification:
    """Deterministic classification used when AI is unavailable or fails.

    Reconciles provider/SIC metadata with the issuer's own activity evidence and any sourced
    segment revenue; the reconciliation decides the archetype and reports confidence/ambiguity.
    The canonical accounting archetype is computed from the same deterministic signals and is
    checked for economic consistency with the open-vocabulary archetype.
    """
    industry = _classification_text(market.get("industry"), "unknown")
    sector = _classification_text(market.get("sector"), _classification_text(sector_fallback, "unknown"))
    reconciliation = reconcile_economic_classification(market, evidence=evidence, segments=segments)
    primary_text = _primary_activity_text(evidence or [])
    canonical = canonical_business_archetype(
        tags=_tag_text(primary_text) if primary_text else (),
        revenue_model_text=primary_text,
        industry=_classification_text(market.get("industry")),
        provider_description=str(market.get("description") or ""),
        segments=segments if segments is not None else market.get("segment_financials"),
    )
    consistency = check_business_archetype_consistency(canonical["archetype"], open_archetype=reconciliation["archetype"])
    warnings = [
        "offline_heuristic: AI classification not available; archetype derived from keyword/SIC baseline",
        *reconciliation["warnings"],
        *(f"archetype_consistency:{reason}" for reason in consistency["reasons"]),
    ]
    return CompanyClassification(
        archetype=reconciliation["archetype"],
        sector=sector,
        industry=industry,
        descriptive={"business_model": "unknown", "revenue_mechanism": "unknown", "primary_activity": reconciliation["primary_activity"]},
        segment_hints=_segment_hints(reconciliation["segment_classifications"]),
        source="offline_heuristic",
        warnings=warnings,
        confidence=reconciliation["confidence"],
        ambiguity=reconciliation["ambiguity"],
        primary_activity=reconciliation["primary_activity"],
        secondary_archetypes=reconciliation["secondary_archetypes"],
        segment_classifications=reconciliation["segment_classifications"],
        supporting_evidence=reconciliation["supporting_evidence"],
        conflicts=reconciliation["conflicts"],
        canonical_archetype=canonical["archetype"],
        canonical_evidence=canonical,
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


def build_classification_messages(
    market: dict,
    evidence: list[dict],
    available_templates: list[str] | None = None,
) -> tuple[str, str]:
    """Assemble the (system, user) classification prompt for one company from its evidence.

    Reused by ``classify_company`` and by the developer role-evaluation utility so a prompt change can be
    inspected/estimated/evaluated for this single role without running a full analysis.
    """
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
    return SYSTEM_PROMPT, user


# Calibration for the straightforward open-vocabulary classification task: at the old 1400-token cap the
# model spent the entire completion budget on reasoning tokens and returned an empty message (billed, then
# fell back to the deterministic baseline). A lower reasoning effort plus enough headroom for the JSON answer
# fixes that without changing the prompt or the validation. Verified by the targeted role evaluation.
CLASSIFICATION_MAX_OUTPUT_TOKENS = 2600
CLASSIFICATION_REASONING_EFFORT = "low"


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
    baseline = baseline_classification(market, sector_fallback=sector_fallback, evidence=evidence, segments=market.get("segment_financials"))
    allowed: set | None = None
    if snapshot is not None:
        payload = copy.deepcopy(snapshot)
        source = "recorded_snapshot"
    elif ai_client is None or not evidence:
        return baseline
    else:
        allowed = {str(item.get("evidence_id")) for item in evidence if item.get("evidence_id")}
        system_prompt, user = build_classification_messages(market, evidence, available_templates)
        try:
            payload = ai_client.chat_json(
                "classification_analyst",
                system_prompt,
                user,
                max_output_tokens=CLASSIFICATION_MAX_OUTPUT_TOKENS,
                reasoning_effort=CLASSIFICATION_REASONING_EFFORT,
            )
        except (AuthenticationError, ProviderError, ValueError, KeyError) as exc:
            # Honest fallback: keep the deterministic baseline and record why the AI classification was unusable
            # (never silently conceal a degraded classification path).
            return replace(baseline, warnings=[*baseline.warnings, f"ai_classification_unavailable:{type(exc).__name__}"])
        source = "ai"
        try:
            validate_citations(payload, allowed)
        except CitationError as exc:
            return CompanyClassification(
                archetype=baseline.archetype,
                sector=_classification_text(payload.get("sector"), baseline.sector),
                industry=_classification_text(payload.get("industry"), baseline.industry),
                descriptive=baseline.descriptive,
                source="ai_ungrounded",
                warnings=[f"classification rejected grounding: {exc}", *baseline.warnings],
                confidence=baseline.confidence,
                ambiguity=baseline.ambiguity,
                primary_activity=baseline.primary_activity,
                secondary_archetypes=baseline.secondary_archetypes,
                segment_classifications=baseline.segment_classifications,
                supporting_evidence=baseline.supporting_evidence,
                conflicts=baseline.conflicts,
                canonical_archetype=baseline.canonical_archetype,
                canonical_evidence=baseline.canonical_evidence,
            )
    result = _coerce_classification(payload, baseline, available_templates or list(KNOWN_ARCHETYPES), source, allowed)
    return result


def _coerce_classification(payload: dict, baseline: CompanyClassification, available_templates: list[str], source: str, allowed: set | None = None) -> CompanyClassification:
    archetype = _classification_text(payload.get("archetype"), baseline.archetype)
    warnings = []
    arche_ev = [e for e in (payload.get("archetype_evidence_ids") or []) if allowed is None or e in allowed]
    ai_resolved = False
    specialized_claim = next((name for name, pattern in _AI_ARCHETYPE_PATTERNS[:5] if pattern.search(archetype)), None)
    canonical_signals = baseline.canonical_evidence.get("evidence", {}).get("signals", {})
    segment_archetypes = {row.get("archetype") for row in baseline.segment_classifications}
    supported_segments = {_RECONCILE_TO_CANONICAL.get(name) for name in segment_archetypes}
    # A routing archetype that differs from the deterministic baseline MUST be
    # backed by cited evidence; otherwise it could silently re-route valuation.
    if archetype != baseline.archetype:
        if allowed is not None and not arche_ev:
            warnings.append(f"archetype_uncited_reverted_to_baseline:{archetype}->{baseline.archetype}")
            archetype = baseline.archetype
        elif specialized_claim and not canonical_signals.get(specialized_claim, {}).get("strong") and specialized_claim not in supported_segments:
            warnings.append(f"archetype_unsupported_reverted_to_baseline:{archetype}->{baseline.archetype}")
            archetype = baseline.archetype
        else:
            ai_resolved = True
    elif baseline.ambiguity and (arche_ev or allowed is None):
        # A cited AI interpretation confirming the chosen archetype adjudicates the conflict.
        ai_resolved = True
    sector = _classification_text(payload.get("sector"), baseline.sector)
    industry = _classification_text(payload.get("industry"), baseline.industry)
    descriptive = dict(payload.get("descriptive") or {})
    if "business_model" in descriptive:
        descriptive["business_model"] = _classification_text(descriptive["business_model"], "unknown")
    concepts_raw = [str(c) for c in (payload.get("canonical_concepts") or [])]
    concepts = [c for c in concepts_raw if c in CANONICAL_CONCEPTS]
    new_concepts = [c for c in concepts_raw if c not in CANONICAL_CONCEPTS]
    candidates = []
    for item in payload.get("template_candidates") or []:
        tid = str((item or {}).get("template_id") or "").strip()
        if not tid:
            continue
        if tid not in available_templates:
            warnings.append(f"template_candidate_rejected:{tid}:not_in_registry")
            continue
        candidates.append({"template_id": tid, "rationale": (item or {}).get("rationale"), "evidence_ids": (item or {}).get("evidence_ids") or []})
    confidence = baseline.confidence
    ambiguity = copy.deepcopy(baseline.ambiguity)
    supporting = copy.deepcopy(baseline.supporting_evidence)
    secondary = list(baseline.secondary_archetypes)
    if ai_resolved:
        # A cited AI interpretation adjudicates a deterministic conflict.
        confidence = max(confidence, 0.6)
        ambiguity = None
        supporting["ai"] = {"archetype": archetype, "evidence_ids": arche_ev}
        warnings.append(f"archetype_ai_adjudicated:{baseline.archetype}->{archetype}")
        secondary = [item for item in secondary if item != archetype]
    elif archetype == baseline.archetype and source == "ai":
        confidence = min(0.95, confidence + 0.10)
    payload_secondary = [str(item).strip() for item in (payload.get("secondary_archetypes") or []) if str(item).strip()]
    if payload_secondary:
        secondary = payload_secondary
    canonical_archetype = baseline.canonical_archetype
    canonical_evidence = copy.deepcopy(baseline.canonical_evidence)
    consistency = check_business_archetype_consistency(canonical_archetype, open_archetype=archetype)
    warnings.extend(f"archetype_consistency:{reason}" for reason in consistency["reasons"])
    for candidate in candidates:
        template_consistency = check_business_archetype_consistency(canonical_archetype, valuation_template=candidate["template_id"])
        warnings.extend(f"template_consistency:{candidate['template_id']}:{reason}" for reason in template_consistency["reasons"])
    return CompanyClassification(
        archetype=archetype,
        sector=sector,
        industry=industry,
        descriptive=descriptive,
        canonical_concepts=concepts,
        template_candidates=candidates,
        segment_hints=payload.get("segments") or baseline.segment_hints,
        citations={c.get("statement"): c.get("evidence_ids") for c in payload.get("claims") or [] if isinstance(c, dict)},
        source=source,
        new_concepts=new_concepts,
        warnings=warnings,
        confidence=confidence,
        ambiguity=ambiguity,
        primary_activity=str(payload.get("primary_activity") or baseline.primary_activity),
        secondary_archetypes=secondary,
        segment_classifications=baseline.segment_classifications,
        supporting_evidence=supporting,
        conflicts=baseline.conflicts,
        canonical_archetype=canonical_archetype,
        canonical_evidence=canonical_evidence,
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
    "CANONICAL_BUSINESS_ARCHETYPES",
    "CANONICAL_CONCEPTS",
    "KNOWN_ARCHETYPES",
    "ClassificationResult",
    "CompanyClassification",
    "baseline_classification",
    "business_descriptive_evidence",
    "business_scopes_from_facts",
    "canonical_business_archetype",
    "check_business_archetype_consistency",
    "classify_business",
    "classify_company",
    "is_boilerplate_or_cover",
    "reconcile_economic_classification",
    "revenue_model_text",
]
