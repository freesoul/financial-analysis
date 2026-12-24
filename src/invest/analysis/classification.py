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


__all__ = ["ClassificationResult", "business_descriptive_evidence", "classify_business"]
