"""Canonical economic event registry, deduplication, chronology and cache reuse (Milestone 7.5.4B).

Individual articles, source claims and the underlying economic event are distinct things. This
module consolidates claims into persistent, append-only canonical events with lifecycle versions,
independent corroboration accounting (syndication is not corroboration), chronology diffs and
point-in-time reconstruction.
"""
# pylint: disable=too-many-lines,line-too-long,too-many-return-statements,too-many-statements,too-many-branches,too-many-locals,too-many-arguments,too-many-positional-arguments,too-many-instance-attributes,duplicate-code,unused-argument

from __future__ import annotations

import copy
import hashlib
import json
import re
import urllib.parse
from datetime import UTC, datetime
from pathlib import Path

from .event_sources import assess_claim, get_source, sourced_locator
from .event_understanding import NON_EVENT_KINDS, assess_substantive_evidence, classify_event_kind, strip_document_boilerplate

LIFECYCLE_STATUSES = (
    "rumored",
    "proposed",
    "announced",
    "formally_adopted",
    "enacted",
    "effective",
    "partially_implemented",
    "delayed",
    "challenged",
    "suspended",
    "amended",
    "extended",
    "expired",
    "reversed",
    "resolved",
    "superseded",
)

EVENT_CATEGORIES = (
    "interest_rate_decision",
    "monetary_policy",
    "fiscal_policy",
    "inflation_employment_surprise",
    "recession_financial_stress",
    "trade_restriction",
    "tariff",
    "export_control",
    "sanctions",
    "supply_disruption",
    "armed_conflict_geopolitical_escalation",
    "trade_route_disruption",
    "commodity_supply_or_demand_change",
    "industrial_subsidy",
    "government_procurement",
    "infrastructure_investment",
    "regulatory_change",
    "competition_ruling",
    "litigation",
    "product_launch",
    "technological_breakthrough",
    "competitive_disruption",
    "major_contract",
    "contract_loss",
    "mergers_acquisitions",
    "divestiture",
    "exceptional_payment",
    "reported_financial_result",
    "earnings_revision",
    "guidance_change",
    "management_change",
    "accounting_control_disclosure",
    "debt_refinancing",
    "credit_rating_change",
    "customer_supplier_development",
    "document_publication",
    "economic_observation",
    "commodity_price_movement",
    "market_commentary",
    "speculation",
    "unverified_claim",
    "unclassified",
)

# Open taxonomy: category rules are keyword heuristics used only when the claim does not already
# carry an explicit, trustworthy category. Unfamiliar events remain representable as unclassified.
CATEGORY_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("sanctions", ("sanction", "ofac", "designat", "embargo")),
    ("export_control", ("export control", "export license", "export licensing", "foreign direct product", "entity list", "bis ")),
    ("tariff", ("tariff", "duty", "duties", "customs duty", "section 232", "section 301")),
    ("trade_restriction", ("trade restriction", "import ban", "export ban", "quota", "trade remedy", "anti-dumping", "countervailing")),
    ("trade_route_disruption", ("red sea", "suez", "panama canal", "strait of hormuz", "shipping route", "port closure", "blockade", "tanker")),
    ("interest_rate_decision", ("interest rate", "rate decision", "federal funds rate", "policy rate", "rate hike", "rate cut", "basis points", "fomc")),
    ("monetary_policy", ("monetary policy", "quantitative easing", "quantitative tightening", "central bank", "ecb ", "bank of japan")),
    ("inflation_employment_surprise", ("cpi", "inflation", "unemployment", "nonfarm payroll", "jobs report", "pce")),
    ("recession_financial_stress", ("recession", "financial stress", "bank failure", "credit crunch", "liquidity crisis")),
    ("armed_conflict_geopolitical_escalation", ("war", "military", "airstrike", "invasion", "ceasefire", "armed conflict", "troops", "missile", "defense spending", "defence spending")),
    ("supply_disruption", ("supply disruption", "supply chain", "shortage", "outage", "plant fire", "port strike", "factory halt")),
    ("commodity_supply_or_demand_change", ("oil production", "opec", "crude supply", "natural gas supply", "inventory build", "inventory draw", "production quota", "commodity output")),
    ("industrial_subsidy", ("subsidy", "chips act", "inflation reduction act", "grant program", "tax credit", "industrial policy")),
    ("government_procurement", ("procurement", "contract award", "tender", "defense contract", "defence contract", "purchase order")),
    ("infrastructure_investment", ("infrastructure", "grid", "highway", "airport expansion", "data center", "power plant")),
    ("competition_ruling", ("antitrust", "competition authority", "merger review", "blocked merger", "abuse of dominance", "cartel")),
    ("litigation", ("lawsuit", "litigation", "class action", "settlement", "court ruling", "verdict", "sued", "complaint filed")),
    ("regulatory_change", ("regulation", "regulatory", "final rule", "proposed rule", "new rule", "rulemaking", "directive", "compliance requirement", "licensing requirement", "supervisory")),
    ("fiscal_policy", ("fiscal", "budget", "tax reform", "government spending", "stimulus")),
    ("divestiture", ("divest", "spin-off", "spin off", "sale of unit", "sell its")),
    ("mergers_acquisitions", ("acquisition", "merger", "acquire", "takeover", "stake acquisition", "merger agreement")),
    ("debt_refinancing", ("refinanc", "bond issuance", "notes due", "notes offering", "senior notes", "debt offering", "credit facility", "loan agreement")),
    ("major_contract", ("contract", "order", "award", "agreement", "supply deal", "broadcast rights", "broadcasting rights", "streaming rights", "media rights", "sports rights")),
    ("contract_loss", ("contract loss", "order cancellation", "cancelled order", "contract terminated", "lost contract")),
    ("exceptional_payment", ("impairment", "restructuring charge", "settlement payment", "write-off", "write down", "write-down")),
    ("earnings_revision", ("earnings revision", "raises outlook", "cuts outlook", "profit warning", "earnings estimate")),
    ("guidance_change", ("guidance", "outlook", "profit warning", "raises outlook", "cuts outlook", "expects full-year", "earnings estimate")),
    ("management_change", ("chief executive", "ceo", "cfo", "resign", "stepping down", "appointed", "departure")),
    ("accounting_control_disclosure", ("material weakness", "restatement", "internal control", "auditor", "accounting error")),
    ("credit_rating_change", ("credit rating", "downgrade", "upgrade", "rating outlook")),
    ("customer_supplier_development", ("customer", "supplier", "key supplier", "major customer")),
    ("product_launch", ("launch", "unveils", "launches", "introduces new")),
    ("technological_breakthrough", ("breakthrough", "technology transition", "next-generation", "patent", "innovation")),
    ("competitive_disruption", ("competitor", "price war", "market share", "disruption", "substitute")),
)

_LIFECYCLE_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("superseded", ("superseded", "replaces the previous", "replaced by")),
    ("reversed", ("reversed", "repealed", "rescinded", "withdrawn", "struck down", "overturned")),
    ("expired", ("expired", "lapsed", "sunset")),
    ("extended", ("extended", "renewed", "extension")),
    ("suspended", ("suspended", "temporary pause", "paused", "halted")),
    ("delayed", ("delayed", "postponed", "deferred")),
    ("amended", ("amended", "amendment", "revised rule", "modified")),
    ("challenged", ("challenged", "lawsuit challenging", "legal challenge", "appeal filed", "court challenge")),
    ("resolved", ("resolved", "settled", "concluded", "dismissed")),
    ("partially_implemented", ("partially implemented", "phased implementation", "partial exemption")),
    ("effective", ("effective", "in force", "takes effect", "entered into force", "implemented")),
    ("enacted", ("enacted", "signed into law", "signed an executive order", "promulgated")),
    ("formally_adopted", ("formally adopted", "adopted by", "approved by", "final approval")),
    ("announced", ("announced", "unveiled", "statement", "press conference", "proposal outlined")),
    ("proposed", ("proposed", "proposal", "draft", "consultation", "seeks comment")),
    ("rumored", ("rumor", "rumour", "reportedly", "sources say", "speculation", "unconfirmed")),
)

_CORRECTION_RE = re.compile(r"\b(corrected|correction|retract\w*|revised figure|clarif\w*)\b", re.IGNORECASE)
_FOLLOW_UP_RE = re.compile(
    r"\b(final rule|final regulation\w*|finaliz\w*|takes? effect|becomes? effective|effective date|implementation of|issued (?:a |the )?(?:rule|order|guidance)|revis\w*|proposed rule)\b",
    re.IGNORECASE,
)
_AMENDMENT_RE = re.compile(r"\b(amends?|amendment|revises?|modif\w*|updates? the|supersed\w*)\b", re.IGNORECASE)
_REVERSAL_RE = re.compile(r"\b(reverses?|repeals?|rescinds?|withdraws?|overturns?)\b", re.IGNORECASE)
_QUOTE_RE = re.compile(r"[\"“”]([^\"“”]{20,240})[\"“”]")
_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9\-\.]+")
_STOPWORDS = {
    "the",
    "and",
    "for",
    "with",
    "from",
    "that",
    "this",
    "will",
    "have",
    "has",
    "are",
    "was",
    "were",
    "into",
    "over",
    "after",
    "before",
    "about",
    "against",
    "among",
    "announces",
    "announced",
    "said",
    "says",
    "new",
    "its",
    "their",
    "company",
    "companies",
    "could",
    "would",
    "should",
    "more",
    "than",
    "been",
    "being",
    "also",
    "not",
    "but",
}

FRESHNESS_POLICIES: dict[str, dict] = {
    "breaking_high_materiality_news": {"refresh_minutes": 30, "min_minutes": 15, "max_minutes": 60},
    "ordinary_company_news": {"refresh_hours": 12, "min_hours": 6, "max_hours": 24},
    "official_corporate_disclosures": {"event_driven": True, "refresh_hours": 12, "min_hours": 6, "max_hours": 24},
    "regulatory_developments": {"refresh_hours": 24, "min_hours": 12, "max_hours": 48},
    "persistent_geopolitical_conditions": {"refresh_hours": 72, "min_hours": 24, "max_hours": 168},
    "historical_event_evidence": {"immutable": True},
    "failed_transient_request": {"negative_cache_minutes": 15},
    "missing_entitlement": {"config_aware_hours": 24},
}

FRESHNESS_DIMENSIONS = (
    "source_refresh",
    "event_state",
    "economic_assessment",
    "dependency_estimation",
    "company_impact",
)

_RESOURCE_CONFIG = {
    "breaking_high_materiality_news": "ordinary_company_news",
    "official_corporate_disclosures": "official_corporate_disclosures",
    "regulatory_developments": "regulatory_developments",
    "persistent_geopolitical_conditions": "persistent_geopolitical_conditions",
}

_ECONOMIC_FIELDS = (
    "lifecycle_status",
    "effective_date",
    "expiration_date",
    "covered_products",
    "products",
    "parameters",
    "jurisdictions",
    "jurisdiction",
    "economic_mechanism",
    "event_category",
    "event_kind",
)


def _sha(value: object) -> str:
    raw = json.dumps(value, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _iso_now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _parse_dt(value: object) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    if len(text) == 10:
        text += "T00:00:00+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _iso(value: datetime | None) -> str | None:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z") if value else None


def _canonical_url(value: str | None) -> str | None:
    if not value:
        return None
    try:
        parts = urllib.parse.urlsplit(str(value).strip())
    except ValueError:
        return None
    if not parts.scheme or not parts.netloc:
        return None
    tracking = {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "fbclid", "gclid"}
    query_pairs = [(key, value) for key, value in urllib.parse.parse_qsl(parts.query, keep_blank_values=False) if key.lower() not in tracking]
    query = urllib.parse.urlencode(sorted(query_pairs))
    return urllib.parse.urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip("/") or "/", query, ""))


def _tokens(text: str) -> set[str]:
    return {token for token in _TOKEN_RE.findall((text or "").lower()) if token not in _STOPWORDS and len(token) > 1}


def _jaccard(left: set[str], right: set[str]) -> float:
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def _containment(left: set[str], right: set[str]) -> float:
    if not left or not right:
        return 0.0
    return len(left & right) / min(len(left), len(right))


def _quote_signature(text: str) -> list[str]:
    return sorted({hashlib.sha256(match.group(1).strip().lower().encode("utf-8")).hexdigest()[:16] for match in _QUOTE_RE.finditer(text or "")})


def _keyword_present(text: str, keyword: str) -> bool:
    cleaned = keyword.strip().lower()
    if not cleaned:
        return False
    pattern = r"(?<![a-z0-9])" + re.escape(cleaned).replace(r"\ ", r"[\s\-]+") + r"(?:s|es)?(?![a-z0-9])"
    return re.search(pattern, text) is not None


def classify_event_category(*, title: str = "", text: str = "", explicit: str | None = None) -> str:
    """Classify an event using an open taxonomy; unfamiliar events stay representable."""
    if explicit:
        cleaned = re.sub(r"[^a-z0-9_]+", "_", str(explicit).strip().lower()).strip("_")
        if cleaned and re.fullmatch(r"[a-z][a-z0-9_]{1,60}", cleaned):
            return cleaned
    # Keyword classification must not match phrases inside filing cover pages or navigation
    # boilerplate (for example "PURSUANT TO RULE 13a-16" on a Form 6-K cover page).
    cleaned_text = strip_document_boilerplate(text)["clean_text"]
    combined = f"{title} {cleaned_text}".lower()
    for category, keywords in CATEGORY_RULES:
        if any(_keyword_present(combined, keyword) for keyword in keywords):
            return category
    return "unclassified"


def infer_lifecycle_status(*, title: str = "", text: str = "", explicit: str | None = None) -> str:
    """Infer lifecycle status conservatively from explicit status or wording."""
    if explicit:
        cleaned = str(explicit).strip().lower()
        if cleaned in LIFECYCLE_STATUSES:
            return cleaned
    cleaned_text = strip_document_boilerplate(text)["clean_text"]
    combined = f"{title} {cleaned_text}".lower()
    for status, keywords in _LIFECYCLE_RULES:
        if any(_keyword_present(combined, keyword) for keyword in keywords):
            return status
    return "announced"


def classify_event_family(category: str, text: str = "") -> str:
    """Map a category to a broader event family used for related-subevent grouping."""
    families = {
        "export_control": "trade_restrictions",
        "trade_restriction": "trade_restrictions",
        "tariff": "trade_restrictions",
        "sanctions": "sanctions",
        "interest_rate_decision": "monetary_policy",
        "inflation_employment_surprise": "macro_conditions",
        "recession_financial_stress": "macro_conditions",
        "supply_disruption": "supply_chain",
        "trade_route_disruption": "supply_chain",
        "commodity_supply_or_demand_change": "supply_chain",
        "armed_conflict_geopolitical_escalation": "geopolitics",
        "mergers_acquisitions": "corporate_actions",
        "divestiture": "corporate_actions",
        "debt_refinancing": "financing",
        "credit_rating_change": "financing",
        "litigation": "legal",
        "competition_ruling": "legal",
    }
    return families.get(category, category)


def _parse_named_date(value: str) -> str | None:
    """Parse a limited set of written ISO/long-form dates deterministically."""
    text = str(value or "").strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return text
    for fmt in ("%B %d, %Y", "%b %d, %Y", "%B %d %Y", "%b %d %Y"):
        try:
            return datetime.strptime(text.replace(",", ", ").replace("  ", " "), fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _extract_parameters(item: dict) -> dict:
    """Extract deterministic observable parameters (effective date, percentages, rates, scope)."""
    metadata = item.get("metadata") or {}
    text = f"{item.get('title') or ''} {item.get('text') or ''} {item.get('summary') or ''}"
    effective_match = re.search(r"(?:effective|takes? effect|in force)\s*(?:on|from|by)?\s*(20\d{2}-\d{2}-\d{2}|\b\w+ \d{1,2},? 20\d{2}\b)", text, re.IGNORECASE)
    effective_text = None
    if effective_match:
        raw_date = effective_match.group(1)
        parsed = _parse_named_date(raw_date)
        effective_text = parsed or raw_date
    percents = re.findall(r"\b(\d{1,3}(?:\.\d+)?)\s*%", text)
    return {
        "effective_date": metadata.get("effective_on") or metadata.get("effective_date") or effective_text,
        "expiration_date": metadata.get("expiration_date") or metadata.get("review_date"),
        "percentages": sorted(set(percents)),
        "document_number": metadata.get("document_number") or item.get("document_id"),
        "form": metadata.get("form"),
        "lifecycle_stage": metadata.get("lifecycle_stage") or infer_lifecycle_status(title=item.get("title") or "", text=text, explicit=item.get("lifecycle_status")),
    }


def _entities_of(item: dict) -> list[str]:
    entities = []
    for value in item.get("entities") or []:
        if isinstance(value, dict):
            value = value.get("id") or value.get("ticker") or value.get("name")
        if value:
            entities.append(str(value))
    metadata = item.get("metadata") or {}
    for key in ("ticker", "symbol", "cik", "issuer"):
        if metadata.get(key):
            entities.append(str(metadata[key]))
    return sorted(set(entities))


def _jurisdictions_of(item: dict) -> list[str]:
    raw = item.get("jurisdiction") or item.get("jurisdictions") or []
    if isinstance(raw, str):
        raw = [raw]
    metadata = item.get("metadata") or {}
    for key in ("jurisdiction", "country", "sourcecountry"):
        if metadata.get(key):
            raw = [*raw, metadata[key]]
    return sorted({str(value).upper() for value in raw if value})


def _products_of(item: dict) -> list[str]:
    raw = item.get("products") or item.get("commodities") or []
    if isinstance(raw, str):
        raw = [raw]
    metadata = item.get("metadata") or {}
    for key in ("products", "commodities"):
        if isinstance(metadata.get(key), list):
            raw = [*raw, *metadata[key]]
        elif metadata.get(key):
            raw = [*raw, metadata[key]]
    return sorted({str(value).strip().lower() for value in raw if str(value).strip()})


def normalise_claim(item: dict, *, as_of: str | None = None, discovered_at: str | None = None) -> dict:
    """Normalise a scored source item into an event claim with claim-dependent quality."""
    item = dict(item or {})
    source_id = str(item.get("source_id") or "google_news_rss")
    descriptor = get_source(source_id)
    text = item.get("text") or item.get("summary") or item.get("title") or ""
    claim_quality = assess_claim(
        source_id=source_id,
        claim={
            "claim_type": item.get("claim_type"),
            "numeric": item.get("numeric"),
            "locator": item.get("evidence_id") or item.get("document_id") or item.get("canonical_url") or item.get("url"),
            "document_id": item.get("document_id"),
        },
        text=text,
        source_url=item.get("url"),
        accessible=bool(item.get("accessible")),
    )
    published = _parse_dt(item.get("published_at") or item.get("published"))
    available = _parse_dt(item.get("available_at") or item.get("available")) or published
    discovered = _parse_dt(item.get("discovered_at")) or _parse_dt(discovered_at) or available or published
    # Discovery cannot precede the source's availability/publication; clamp impossible orderings.
    order_floor = available or published
    if discovered is not None and order_floor is not None and discovered < order_floor:
        discovered = order_floor
    cutoff = _parse_dt(as_of)
    excluded_reason = None
    if cutoff is not None:
        effective_available = available or discovered
        if effective_available is not None and effective_available > cutoff:
            excluded_reason = "available_after_as_of_cutoff"
    title = str(item.get("title") or "").strip()
    combined_text = f"{title} {item.get('summary') or ''} {item.get('text') or ''}"
    # Structured understanding is attached to the claim so verification, relevance, materiality,
    # duration and valuation never re-derive document type from raw keyword presence.
    substance = assess_substantive_evidence(
        {
            "title": title,
            "summary": item.get("summary") or "",
            "text": item.get("text") or "",
            "source_id": source_id,
            "source_family": descriptor["family"],
            "accessible": bool(item.get("accessible")),
            "discovery_only": bool(item.get("discovery_only") or descriptor["rights_class"] == "discovery_only"),
            "claim_type": claim_quality["claim_type"],
            "metadata": item.get("metadata") if isinstance(item.get("metadata"), dict) else {},
            "published_at": _iso(published),
        }
    )
    event_kind = classify_event_kind(
        {
            "title": title,
            "summary": item.get("summary") or "",
            "text": item.get("text") or "",
            "source_id": source_id,
            "source_family": descriptor["family"],
            "accessible": bool(item.get("accessible")),
            "discovery_only": bool(item.get("discovery_only") or descriptor["rights_class"] == "discovery_only"),
            "claim_type": claim_quality["claim_type"],
            "metadata": item.get("metadata") if isinstance(item.get("metadata"), dict) else {},
            "published_at": _iso(published),
        },
        as_of=as_of or _iso(published) or _iso(available) or _iso(discovered),
        substance=substance,
    )
    category = classify_event_category(title=title, text=combined_text, explicit=item.get("event_category") or item.get("category"))
    if event_kind in NON_EVENT_KINDS:
        category = event_kind
    elif event_kind == "reported_financial_result":
        category = "reported_financial_result"
    lifecycle = infer_lifecycle_status(title=title, text=combined_text, explicit=item.get("lifecycle_status"))
    if descriptor["family"] == "global_news_discovery" and lifecycle in {"enacted", "effective", "formally_adopted"}:
        lifecycle = "announced"
    if lifecycle in {"enacted", "effective", "formally_adopted"} and not item.get("lifecycle_verified") and not item.get("accessible"):
        lifecycle = "announced"
    if event_kind == "regulatory_proposal" and not item.get("lifecycle_status"):
        lifecycle = "proposed"
    if event_kind in {"document_publication", "economic_observation", "commodity_price_movement", "market_commentary", "speculation", "unverified_claim"} and lifecycle in {
        "enacted",
        "effective",
        "formally_adopted",
    }:
        lifecycle = "announced"
    if (
        not substance.get("substantive")
        and event_kind not in {"regulatory_proposal", "guidance_revision", "reported_financial_result"}
        and lifecycle in {"effective", "enacted"}
        and not item.get("lifecycle_verified")
    ):
        lifecycle = "announced"
    params = _extract_parameters(item)
    metadata = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
    translation = item.get("translation") if isinstance(item.get("translation"), dict) else {}
    return {
        "claim_id": item.get("item_id") or "CLAIM_" + _sha([source_id, item.get("url"), title])[:20],
        "source_id": source_id,
        "source_family": descriptor["family"],
        "source_tier": claim_quality["source_tier"],
        "publisher": item.get("publisher") or descriptor["name"],
        "url": item.get("url"),
        "canonical_url": _canonical_url(item.get("url")) or item.get("canonical_url"),
        "document_id": item.get("document_id"),
        "title": title,
        "original_title": item.get("original_title") or metadata.get("original_title") or title,
        "language": item.get("language") or metadata.get("language"),
        "translation": {
            "is_translated": bool(item.get("translated") or translation.get("is_translated") or (item.get("language") and str(item.get("language")).lower() not in {"en", "eng", "english"})),
            "original_language": item.get("language") or metadata.get("language") or translation.get("original_language"),
            "original_text_excerpt": translation.get("original_text_excerpt") or item.get("original_text") or metadata.get("original_text"),
            "translator": translation.get("translator") or item.get("translator") or ("model" if item.get("translated") else None),
            "translation_uncertainty": translation.get("translation_uncertainty") or item.get("translation_uncertainty"),
            "provenance_preserved": True,
        },
        "metadata": metadata,
        "summary": item.get("summary") or "",
        "text_excerpt": str(item.get("text") or item.get("summary") or "")[:1200],
        "published_at": _iso(published),
        "available_at": _iso(available or discovered),
        "discovered_at": _iso(discovered),
        "accessible": bool(item.get("accessible")),
        "discovery_only": bool(item.get("discovery_only") or descriptor["rights_class"] == "discovery_only"),
        "claim_type": claim_quality["claim_type"],
        "evidence_status": claim_quality["evidence_status"],
        "event_category": category,
        "event_kind": event_kind,
        "event_family": classify_event_family(category, combined_text),
        "lifecycle_status": lifecycle,
        "substantive": bool(substance.get("substantive")),
        "supports_event_claim": bool(substance.get("supports_event_claim")),
        "evidence_class": substance.get("evidence_class"),
        "evidence_status_class": substance.get("evidence_status_class"),
        "structured_event": substance.get("structured_event"),
        "substance": {
            "substantive_chars": substance.get("substantive_chars"),
            "boilerplate_detected": substance.get("boilerplate_detected"),
            "boilerplate_ratio": substance.get("boilerplate_ratio"),
            "supports_event_claim": substance.get("supports_event_claim"),
            "supports_publication_only": substance.get("supports_publication_only"),
            "specific_claim_detected": substance.get("specific_claim_detected"),
        },
        "entities": _entities_of(item),
        "jurisdictions": _jurisdictions_of(item),
        "products": _products_of(item),
        "parameters": params,
        "quote_signature": _quote_signature(combined_text),
        "text_signature": _sha(" ".join(sorted(_tokens(combined_text)))),
        "tokens": sorted(_tokens(combined_text)),
        "excluded_reason": excluded_reason,
        "rights": descriptor["rights"],
        "provenance": {"source": descriptor["name"], "source_id": source_id, "url": item.get("url"), "document_id": item.get("document_id")},
    }


def _event_identity(claim: dict) -> str:
    """Stable canonical event identity for the event-defining facts (not the publisher)."""
    key_blob = {
        "event_category": claim.get("event_category"),
        "event_family": claim.get("event_family"),
        "entities": sorted(claim.get("entities") or []),
        "jurisdictions": sorted(claim.get("jurisdictions") or []),
        "products": sorted(claim.get("products") or []),
        "parameter_subject": {
            "document_number": (claim.get("parameters") or {}).get("document_number"),
            "form": (claim.get("parameters") or {}).get("form"),
        },
        "subject_tokens": sorted(_primary_tokens(claim))[:12],
    }
    return "EVT_" + _sha(key_blob)[:20]


def _primary_tokens(claim: dict) -> set[str]:
    tokens = _tokens(f"{claim.get('title') or ''} {claim.get('summary') or ''}")
    category = claim.get("event_category") or ""
    category_tokens = _tokens(category.replace("_", " "))
    return tokens - category_tokens


def _reporting_relationship(incoming: dict, existing: dict) -> dict:
    """Classify how an incoming claim relates to an existing event's claims."""
    existing_claims = existing.get("claims") or []
    incoming_url = incoming.get("canonical_url")
    incoming_doc = incoming.get("document_id")
    for claim in existing_claims:
        if incoming_doc and claim.get("document_id") and incoming_doc == claim.get("document_id"):
            return {"relationship": "exact_duplicate", "matched_claim_id": claim.get("claim_id"), "independent_corroboration": False, "detail": "same source document identifier"}
        if incoming_url and claim.get("canonical_url") and incoming_url == claim.get("canonical_url"):
            return {"relationship": "exact_duplicate", "matched_claim_id": claim.get("claim_id"), "independent_corroboration": False, "detail": "same canonical URL"}
    for claim in existing_claims:
        if incoming.get("accessible") and not claim.get("accessible"):
            continue
        if incoming.get("text_signature") and incoming.get("text_signature") == claim.get("text_signature"):
            same_publisher = (incoming.get("publisher") or "").lower() == (claim.get("publisher") or "").lower()
            return {
                "relationship": "exact_duplicate" if same_publisher else "syndicated_reporting",
                "matched_claim_id": claim.get("claim_id"),
                "independent_corroboration": False,
                "detail": "identical normalised text (wire/syndication copy)" if not same_publisher else "identical republished item",
            }
        shared_quotes = set(incoming.get("quote_signature") or []) & set(claim.get("quote_signature") or [])
        if shared_quotes:
            return {
                "relationship": "syndicated_reporting",
                "matched_claim_id": claim.get("claim_id"),
                "independent_corroboration": False,
                "detail": f"shared long quotation signature ({len(shared_quotes)})",
            }
    combined = f"{incoming.get('title') or ''} {incoming.get('summary') or ''} {incoming.get('text_excerpt') or ''}"
    existing_combined = " ".join(f"{claim.get('title') or ''} {claim.get('summary') or ''}" for claim in existing_claims)
    title_jaccard = _jaccard(_tokens(incoming.get("title") or ""), _tokens(" ".join(str(claim.get("title") or "") for claim in existing_claims)))
    containment = _containment(_tokens(incoming.get("title") or ""), _tokens(" ".join(str(claim.get("title") or "") for claim in existing_claims)))
    if _CORRECTION_RE.search(combined):
        return {
            "relationship": "correction",
            "matched_claim_id": existing_claims[0].get("claim_id") if existing_claims else None,
            "independent_corroboration": False,
            "detail": "explicit correction/retraction wording",
        }
    if _REVERSAL_RE.search(combined):
        return {
            "relationship": "reversal",
            "matched_claim_id": existing_claims[0].get("claim_id") if existing_claims else None,
            "independent_corroboration": False,
            "detail": "explicit reversal/repeal wording",
        }
    if _AMENDMENT_RE.search(combined):
        return {
            "relationship": "amendment",
            "matched_claim_id": existing_claims[0].get("claim_id") if existing_claims else None,
            "independent_corroboration": False,
            "detail": "explicit amendment/update wording",
        }
    new_parameters = {key: value for key, value in (incoming.get("parameters") or {}).items() if value and value != (existing.get("parameters") or {}).get(key)}
    new_lifecycle = incoming.get("lifecycle_status") and incoming.get("lifecycle_status") != existing.get("lifecycle_status")
    material_change = bool(new_lifecycle or any(key in {"effective_date", "expiration_date", "percentages", "lifecycle_stage"} for key in new_parameters))
    incoming_publisher = (incoming.get("publisher") or "").lower()
    existing_publishers = {(claim.get("publisher") or "").lower() for claim in existing_claims}
    distinct_origin = bool(incoming.get("accessible")) and incoming_publisher not in existing_publishers and bool(incoming.get("document_id") or incoming.get("canonical_url"))
    if material_change:
        return {
            "relationship": "material_update",
            "matched_claim_id": existing_claims[0].get("claim_id") if existing_claims else None,
            "independent_corroboration": distinct_origin,
            "detail": "changed lifecycle stage or economic parameters",
            "changed_fields": sorted(new_parameters) + (["lifecycle_status"] if new_lifecycle else []),
        }
    if distinct_origin and (title_jaccard >= 0.35 or containment >= 0.6 or _containment(_tokens(combined), _tokens(existing_combined)) >= 0.6):
        return {
            "relationship": "independent_corroboration",
            "matched_claim_id": existing_claims[0].get("claim_id") if existing_claims else None,
            "independent_corroboration": True,
            "detail": "distinct accessible publisher with no syndication signature",
        }
    if title_jaccard >= 0.5 or containment >= 0.75:
        return {
            "relationship": "repeated_reporting_no_new_information" if not distinct_origin else "independent_corroboration",
            "matched_claim_id": existing_claims[0].get("claim_id") if existing_claims else None,
            "independent_corroboration": distinct_origin,
            "detail": "same reported content without new economic information" if not distinct_origin else "distinct accessible publisher reporting the same event",
        }
    if distinct_origin and claim.get("accessible"):
        return {
            "relationship": "independent_corroboration",
            "matched_claim_id": existing_claims[0].get("claim_id") if existing_claims else None,
            "independent_corroboration": True,
            "detail": "distinct accessible publisher covering the same event with different wording",
        }
    return {
        "relationship": "repeated_reporting_no_new_information" if (incoming_publisher in existing_publishers) else "syndicated_reporting",
        "matched_claim_id": existing_claims[0].get("claim_id") if existing_claims else None,
        "independent_corroboration": False,
        "detail": "same publisher repeat or non-independent overlap",
    }


def _match_score(claim: dict, event: dict) -> dict:
    """Deterministic event-match score using identifiers, entity/jurisdiction/product overlap and subject."""
    existing_claims = event.get("claims") or []
    same_category = claim.get("event_category") == event.get("event_category") and claim.get("event_category") != "unclassified"
    same_family = claim.get("event_family") == event.get("event_family")
    entity_overlap = sorted(set(claim.get("entities") or []) & set(event.get("entities") or []))
    jurisdiction_overlap = sorted(set(claim.get("jurisdictions") or []) & set(event.get("jurisdictions") or []))
    product_overlap = sorted(set(claim.get("products") or []) & set(event.get("products") or []))
    incoming_tokens = _primary_tokens(claim)
    existing_tokens = set()
    for existing in existing_claims:
        existing_tokens |= _tokens(f"{existing.get('title') or ''} {existing.get('summary') or ''}")
    token_containment = _containment(incoming_tokens, existing_tokens) if incoming_tokens and existing_tokens else 0.0
    document_id_match = bool(claim.get("document_id")) and any(claim.get("document_id") == existing.get("document_id") for existing in existing_claims)
    url_match = bool(claim.get("canonical_url")) and any(claim.get("canonical_url") == existing.get("canonical_url") for existing in existing_claims)
    dates = [_parse_dt(existing.get("published_at") or existing.get("available_at")) for existing in existing_claims]
    incoming_date = _parse_dt(claim.get("published_at") or claim.get("available_at"))
    date_distance_days = min((abs((incoming_date - date).days) for date in dates if date and incoming_date), default=None)
    entity_ok = bool(entity_overlap) if (claim.get("entities") or event.get("entities")) else True
    jurisdiction_ok = bool(jurisdiction_overlap) if (claim.get("jurisdictions") and event.get("jurisdictions")) else True
    product_ok = not (claim.get("products") and event.get("products") and not product_overlap)
    date_ok = date_distance_days is None or date_distance_days <= 45
    strong_identifier = document_id_match or url_match
    incoming_text = f"{claim.get('title') or ''} {claim.get('summary') or ''}"
    explicit_follow_up = bool(_CORRECTION_RE.search(incoming_text) or _AMENDMENT_RE.search(incoming_text) or _REVERSAL_RE.search(incoming_text) or _FOLLOW_UP_RE.search(incoming_text))
    title_containment = _containment(_tokens(claim.get("title") or ""), _tokens(" ".join(str(existing.get("title") or "") for existing in existing_claims)))
    subject_containment = max(token_containment, title_containment)
    # Distinct developments sharing only an entity, jurisdiction or broad keyword must never merge.
    # Non-identifier matches require strong subject-matter overlap (or explicit follow-up wording).
    required_containment = 0.25 if explicit_follow_up else 0.5
    eligible = strong_identifier or (same_category and entity_ok and jurisdiction_ok and product_ok and date_ok and subject_containment >= required_containment)
    score = 0.0
    if strong_identifier:
        score = 1.0
    else:
        score = 0.45 * token_containment + 0.2 * (1 if same_category else 0) + 0.15 * (1 if entity_overlap else 0) + 0.1 * (1 if jurisdiction_overlap else 0) + 0.1 * (1 if product_overlap else 0)
        if date_distance_days is not None:
            score += 0.05 if date_distance_days <= 7 else 0.0
    return {
        "eligible": eligible,
        "score": round(min(1.0, score), 4),
        "strong_identifier": strong_identifier,
        "same_category": same_category,
        "same_family": same_family,
        "entity_overlap": entity_overlap,
        "jurisdiction_overlap": jurisdiction_overlap,
        "product_overlap": product_overlap,
        "token_containment": round(token_containment, 4),
        "date_distance_days": date_distance_days,
        "requires_semantic_reconciliation": eligible and not strong_identifier and 0.3 <= score < 0.62,
    }


_NON_VERSION_RELATIONSHIPS = {"exact_duplicate", "syndicated_reporting", "repeated_reporting_no_new_information"}


def _merge_claim_into_event(event: dict, claim: dict, relationship: dict, *, discovered_at: str) -> tuple[dict, dict]:
    """Return an append-only updated event snapshot and a change description."""
    previous = copy.deepcopy(event)
    claims = list(previous.get("claims") or [])
    claim_already_present = any(existing.get("claim_id") == claim.get("claim_id") for existing in claims)
    if relationship["relationship"] in _NON_VERSION_RELATIONSHIPS and claim_already_present:
        return previous, {
            "relationship": relationship["relationship"],
            "changed_fields": [],
            "previous_lifecycle": previous.get("lifecycle_status"),
            "new_lifecycle": previous.get("lifecycle_status"),
            "facts_fingerprint_changed": False,
            "idempotent_repeat": True,
        }
    if not claim_already_present:
        claims.append(claim)
    reporting_history = list(previous.get("reporting_history") or [])
    reporting_history.append(
        {
            "claim_id": claim.get("claim_id"),
            "source_id": claim.get("source_id"),
            "publisher": claim.get("publisher"),
            "url": claim.get("url"),
            "published_at": claim.get("published_at"),
            "discovered_at": claim.get("discovered_at") or discovered_at,
            "relationship": relationship["relationship"],
            "independent_corroboration": bool(relationship.get("independent_corroboration")),
            "detail": relationship.get("detail"),
        }
    )
    independent_sources = {(row.get("publisher") or "").lower() for row in reporting_history if row.get("independent_corroboration") and row.get("publisher")}
    if relationship.get("independent_corroboration") and not claim.get("discovery_only") and claim.get("publisher"):
        independent_sources.add((claim.get("publisher") or "").lower())
    conflicts = list(previous.get("conflicting_evidence") or [])
    if relationship["relationship"] in {"correction", "reversal"}:
        conflicts.append({"claim_id": claim.get("claim_id"), "type": relationship["relationship"], "detail": relationship.get("detail")})
    lifecycle = previous.get("lifecycle_status") or "announced"
    if relationship["relationship"] in {"material_update", "amendment", "correction", "reversal"} and claim.get("lifecycle_status"):
        lifecycle = claim.get("lifecycle_status")
    elif lifecycle not in LIFECYCLE_STATUSES:
        lifecycle = "announced"
    versions = list(previous.get("versions") or [])
    changed_fields = sorted(
        {
            *(relationship.get("changed_fields") or []),
            *(["lifecycle_status"] if lifecycle != previous.get("lifecycle_status") else []),
            *(["claims"] if len(claims) != len(previous.get("claims") or []) else []),
        }
    )
    if relationship["relationship"] in _NON_VERSION_RELATIONSHIPS:
        changed_fields = []
    facts = {
        "title": claim.get("title") if relationship["relationship"] not in _NON_VERSION_RELATIONSHIPS else previous.get("title") or claim.get("title"),
        "summary": claim.get("summary") if relationship["relationship"] not in _NON_VERSION_RELATIONSHIPS else previous.get("summary") or claim.get("summary"),
        "event_category": claim.get("event_category") if relationship["relationship"] not in _NON_VERSION_RELATIONSHIPS else (previous.get("event_category") or claim.get("event_category")),
        "event_kind": claim.get("event_kind") or previous.get("event_kind"),
        "event_family": previous.get("event_family") or claim.get("event_family"),
        "entities": sorted(set(previous.get("entities") or []) | set(claim.get("entities") or [])),
        "jurisdictions": sorted(set(previous.get("jurisdictions") or []) | set(claim.get("jurisdictions") or [])),
        "products": sorted(set(previous.get("products") or []) | set(claim.get("products") or [])),
        "lifecycle_status": lifecycle,
        "effective_date": claim.get("parameters", {}).get("effective_date") or previous.get("effective_date"),
        "expiration_date": claim.get("parameters", {}).get("expiration_date") or previous.get("expiration_date"),
        "parameters": {**(previous.get("parameters") or {}), **{key: value for key, value in (claim.get("parameters") or {}).items() if value}},
    }
    facts_fingerprint = _sha(facts)
    if relationship["relationship"] not in _NON_VERSION_RELATIONSHIPS:
        versions.append(
            {
                "version": len(versions) + 1,
                "version_id": f"{event.get('canonical_event_id')}:v{len(versions) + 1}",
                "known_at": discovered_at,
                "claim_id": claim.get("claim_id"),
                "relationship": relationship["relationship"],
                "changed_fields": changed_fields,
                "facts_fingerprint": facts_fingerprint,
                "facts": copy.deepcopy(facts),
                "supporting_claim_ids": [row.get("claim_id") for row in claims],
                "lifecycle_status": lifecycle,
            }
        )
    updated = {
        **previous,
        **facts,
        "claims": claims,
        "reporting_history": reporting_history,
        "independent_source_count": len(independent_sources),
        "independent_sources": sorted(independent_sources),
        "conflicting_evidence": conflicts,
        "lifecycle_status": lifecycle,
        "first_known_at": previous.get("first_known_at") or claim.get("discovered_at") or discovered_at,
        "announcement_date": previous.get("announcement_date") or claim.get("published_at") or (claim.get("parameters") or {}).get("effective_date"),
        "publication_date": min([row for row in [previous.get("publication_date"), claim.get("published_at")] if row] or [None], default=None),
        "discovery_date": min([row for row in [previous.get("discovery_date"), claim.get("discovered_at") or discovered_at] if row] or [None], default=None),
        "material_amendments": [row for row in versions if row.get("relationship") in {"amendment", "material_update", "correction", "reversal"}],
        "superseded_versions": [row.get("version_id") for row in versions[:-1] if row.get("changed_fields")],
        "current_version": versions[-1]["version_id"],
        "facts_fingerprint": facts_fingerprint,
        "confidence": _event_confidence(independent_sources, claims, lifecycle),
        "versions": versions,
        "updated_at": previous.get("updated_at") if relationship["relationship"] in _NON_VERSION_RELATIONSHIPS else discovered_at,
    }
    change = {
        "relationship": relationship["relationship"],
        "changed_fields": changed_fields,
        "previous_lifecycle": previous.get("lifecycle_status"),
        "new_lifecycle": lifecycle,
        "facts_fingerprint_changed": facts_fingerprint != previous.get("facts_fingerprint"),
        "idempotent_repeat": False,
    }
    return updated, change


def _event_confidence(independent_sources: set[str], claims: list[dict], lifecycle: str) -> dict:
    primary_claims = [claim for claim in claims if not claim.get("discovery_only") and claim.get("accessible") and claim.get("source_tier") in {"A", "B"}]
    n_independent = len(independent_sources)
    if n_independent >= 2 or any(claim.get("source_tier") == "A" for claim in primary_claims):
        level = "high" if any(claim.get("source_tier") == "A" for claim in primary_claims) or n_independent >= 3 else "moderate"
    elif any(claim.get("accessible") for claim in claims):
        level = "low_to_moderate"
    else:
        level = "low"
    if lifecycle in {"rumored", "proposed"} and level in {"high", "moderate"}:
        level = "moderate" if lifecycle == "proposed" else "low"
    return {
        "level": level,
        "independent_source_count": n_independent,
        "primary_claim_count": len(primary_claims),
        "note": "confidence is analytical evidence confidence, not a calibrated probability",
    }


def _new_event(claim: dict, *, discovered_at: str, event_id: str | None = None) -> dict:
    canonical_event_id = event_id or _event_identity(claim)
    facts = {
        "title": claim.get("title"),
        "summary": claim.get("summary") or claim.get("title"),
        "event_category": claim.get("event_category"),
        "event_kind": claim.get("event_kind"),
        "event_family": claim.get("event_family"),
        "entities": claim.get("entities") or [],
        "jurisdictions": claim.get("jurisdictions") or [],
        "products": claim.get("products") or [],
        "lifecycle_status": claim.get("lifecycle_status") or "announced",
        "effective_date": (claim.get("parameters") or {}).get("effective_date"),
        "expiration_date": (claim.get("parameters") or {}).get("expiration_date"),
        "parameters": claim.get("parameters") or {},
    }
    facts_fingerprint = _sha(facts)
    independent = set()
    if claim.get("accessible") and not claim.get("discovery_only") and claim.get("publisher"):
        independent.add((claim.get("publisher") or "").lower())
    version = {
        "version": 1,
        "version_id": f"{canonical_event_id}:v1",
        "known_at": discovered_at,
        "claim_id": claim.get("claim_id"),
        "relationship": "created",
        # Creation is an initial definition, not a material change: changed_fields stays
        # empty so downstream recent_material_changes never conflates ingestion with amendment.
        "changed_fields": [],
        "is_initial_version": True,
        "facts_fingerprint": facts_fingerprint,
        "facts": copy.deepcopy(facts),
        "supporting_claim_ids": [claim.get("claim_id")],
        "lifecycle_status": facts["lifecycle_status"],
    }
    return {
        "schema": "m7_5_4b_canonical_event_v1",
        "canonical_event_id": canonical_event_id,
        "event_family_id": "FAM_" + _sha([claim.get("event_family"), facts["jurisdictions"], facts["entities"][:2]])[:16],
        **facts,
        "claims": [claim],
        "reporting_history": [
            {
                "claim_id": claim.get("claim_id"),
                "source_id": claim.get("source_id"),
                "publisher": claim.get("publisher"),
                "url": claim.get("url"),
                "published_at": claim.get("published_at"),
                "discovered_at": claim.get("discovered_at") or discovered_at,
                "relationship": "created",
                "independent_corroboration": bool(claim.get("accessible") and not claim.get("discovery_only")),
                "detail": "initial report",
            }
        ],
        "independent_source_count": len(independent),
        "independent_sources": sorted(independent),
        "conflicting_evidence": [],
        "first_known_at": claim.get("discovered_at") or discovered_at,
        "announcement_date": claim.get("published_at"),
        "publication_date": claim.get("published_at"),
        "discovery_date": claim.get("discovered_at") or discovered_at,
        "material_amendments": [],
        "superseded_versions": [],
        "current_version": version["version_id"],
        "facts_fingerprint": facts_fingerprint,
        "versions": [version],
        "confidence": _event_confidence(independent, [claim], facts["lifecycle_status"]),
        "economic_significance": {"level": "unassessed", "note": "economic significance is assessed downstream, not from article volume"},
        "next_recommended_review": None,
        "related_event_ids": [],
        "created_at": discovered_at,
        "updated_at": discovered_at,
    }


class EventRegistry:
    """Append-only JSON-backed canonical event store with point-in-time reconstruction."""

    def __init__(self, root: Path | str) -> None:
        self.root = Path(root)
        self.path = self.root / "events.json"
        self.state_path = self.root / "event_consumers.json"
        self._events: dict[str, dict] = {}
        self._consumers: dict[str, dict] = {}
        self._state: dict = {"events": [], "created_at": None}
        if self.path.exists():
            payload = json.loads(self.path.read_text(encoding="utf-8"))
            self._state = payload if isinstance(payload, dict) else {"events": []}
            for event in self._state.get("events") or []:
                if isinstance(event, dict) and event.get("canonical_event_id"):
                    self._events[event["canonical_event_id"]] = event
        if self.state_path.exists():
            consumer_state = json.loads(self.state_path.read_text(encoding="utf-8"))
            if isinstance(consumer_state, dict):
                self._consumers = consumer_state.get("consumers") or {}

    def _persist(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        events = sorted(self._events.values(), key=lambda event: (str(event.get("created_at") or ""), event["canonical_event_id"]))
        self._state = {"schema": "m7_5_4b_event_registry_store_v1", "events": events, "updated_at": _iso_now()}
        self.path.write_text(json.dumps(self._state, indent=2, default=str) + "\n", encoding="utf-8")

    def save_consumers(self) -> None:
        """Persist consumer-side event assessment fingerprints."""
        self.root.mkdir(parents=True, exist_ok=True)
        self.state_path.write_text(json.dumps({"schema": "m7_5_4b_event_consumers_v1", "consumers": self._consumers}, indent=2, default=str) + "\n", encoding="utf-8")

    def list_events(self, *, as_of: str | None = None) -> list[dict]:
        """List events, optionally reconstructed at a point-in-time cutoff."""
        events = [point_in_time_event(event, as_of=as_of) for event in self._events.values()]
        if as_of:
            events = [event for event in events if event is not None]
        return sorted(events, key=lambda event: (str(event.get("updated_at") or ""), event["canonical_event_id"]), reverse=True)

    def get(self, event_id: str, *, as_of: str | None = None) -> dict | None:
        """Return one event at a cutoff (or current state)."""
        event = self._events.get(event_id)
        if event is None:
            return None
        return point_in_time_event(event, as_of=as_of)

    def _candidate_matches(self, claim: dict) -> list[tuple[float, str, dict, dict]]:
        candidates = []
        for event in self._events.values():
            score = _match_score(claim, event)
            if score["eligible"]:
                candidates.append((score["score"], event["canonical_event_id"], event, score))
        candidates.sort(key=lambda item: item[0], reverse=True)
        return candidates

    def ingest_claims(
        self,
        claims: list[dict],
        *,
        discovered_at: str | None = None,
        semantic_reconciler=None,
    ) -> dict:
        """Deduplicate claims into canonical events with append-only versions."""
        discovered_at = discovered_at or _iso_now()
        created, updated, skipped, independent, syndicated, unresolved = [], [], [], 0, 0, []
        for raw_claim in claims or []:
            claim = raw_claim if "claim_id" in raw_claim and "tokens" in raw_claim else normalise_claim(raw_claim, as_of=discovered_at, discovered_at=discovered_at)
            if claim.get("excluded_reason"):
                skipped.append({"claim_id": claim.get("claim_id"), "reason": claim.get("excluded_reason")})
                continue
            matches = self._candidate_matches(claim)
            target = None
            match_score = None
            related_distinct = []
            if matches:
                best_score, best_id, best_event, best_score_detail = matches[0]
                if best_score_detail["requires_semantic_reconciliation"] and semantic_reconciler is not None:
                    verdict = semantic_reconciler(claim, best_event)
                    if isinstance(verdict, dict) and verdict.get("same_event") and float(verdict.get("confidence") or 0.0) >= 0.75:
                        target, match_score = best_event, best_score_detail
                    else:
                        related_distinct.append({"event_id": best_id, "relationship": "unresolved_duplicate_candidate", "semantic_verdict": verdict})
                        unresolved.append({"claim_id": claim.get("claim_id"), "candidate_event_id": best_id, "score": best_score})
                elif best_score_detail["requires_semantic_reconciliation"]:
                    related_distinct.append({"event_id": best_id, "relationship": "unresolved_duplicate_candidate"})
                    unresolved.append({"claim_id": claim.get("claim_id"), "candidate_event_id": best_id, "score": best_score, "reason": "ambiguous_match_without_semantic_reconciliation"})
                else:
                    target, match_score = best_event, best_score_detail
                # Additional events in the same family become explicit related-but-distinct subevents.
                for score_value, other_id, _other_event, _detail in matches[1:4]:
                    if other_id != (target or {}).get("canonical_event_id") and score_value >= 0.3:
                        related_distinct.append({"event_id": other_id, "relationship": "related_distinct_event", "score": score_value})
            if target is None:
                event = _new_event(claim, discovered_at=claim.get("discovered_at") or discovered_at)
                if related_distinct:
                    event["related_event_ids"] = sorted({item["event_id"] for item in related_distinct})
                    event["relationship_notes"] = related_distinct
                self._events[event["canonical_event_id"]] = event
                created.append(event["canonical_event_id"])
                continue
            relationship = _reporting_relationship(claim, target)
            updated_event, change = _merge_claim_into_event(target, claim, relationship, discovered_at=claim.get("discovered_at") or discovered_at)
            if related_distinct:
                existing_related = set(updated_event.get("related_event_ids") or [])
                updated_event["related_event_ids"] = sorted(existing_related | {item["event_id"] for item in related_distinct if item["event_id"] != target["canonical_event_id"]})
            self._events[target["canonical_event_id"]] = updated_event
            if relationship["relationship"] == "independent_corroboration":
                independent += 1
            elif relationship["relationship"] in {"syndicated_reporting", "exact_duplicate"}:
                syndicated += 1
            updated.append({"event_id": target["canonical_event_id"], "claim_id": claim.get("claim_id"), **change, "match_score": match_score})
        self._persist()
        return {
            "schema": "m7_5_4b_event_ingest_v1",
            "created_event_ids": sorted(set(created)),
            "updated_events": updated,
            "skipped_claims": skipped,
            "unresolved_duplicate_candidates": unresolved,
            "summary": {
                "claims_processed": len(claims or []),
                "claims_in_created_groups": sum(len(self._events[event_id]["claims"]) for event_id in set(created)),
                "events_created": len(set(created)),
                "events_updated": len(updated),
                "independent_corroboration_events": independent,
                "syndicated_or_duplicate_claims_absorbed": syndicated,
                "skipped_claims": len(skipped),
                "unresolved_duplicate_candidates": len(unresolved),
                "total_events": len(self._events),
            },
        }

    # Consumer fingerprints, freshness and selective invalidation ----------------------------

    def register_consumer(self, *, company_id: str, event_id: str, assessment: dict, dependencies: list[str] | None = None) -> dict:
        """Register a company-specific assessment keyed by the event facts it consumed."""
        event = self._events.get(event_id)
        if event is None:
            raise KeyError(f"unknown event {event_id!r}")
        consumed_facts = {key: event.get(key) for key in _ECONOMIC_FIELDS}
        consumer_id = f"{company_id}:{event_id}"
        consumed_categories = sorted(set(dependencies or _ECONOMIC_FIELDS) & set(consumed_facts))
        consumed_subset = {key: consumed_facts.get(key) for key in consumed_categories}
        entry = {
            "consumer_id": consumer_id,
            "company_id": company_id,
            "event_id": event_id,
            "event_facts_fingerprint": event.get("facts_fingerprint"),
            "consumed_facts_fingerprint": _sha(consumed_subset),
            "consumed_categories": consumed_categories,
            "dependencies": sorted(dependencies or []),
            "assessment": copy.deepcopy(assessment or {}),
            "updated_at": _iso_now(),
        }
        self._consumers[consumer_id] = entry
        return entry

    def selective_invalidation(self, event_id: str, *, changed_fields: list[str] | None = None) -> dict:
        """Invalidate only consumers whose consumed facts changed; unrelated companies remain cached."""
        event = self._events.get(event_id)
        if event is None:
            raise KeyError(f"unknown event {event_id!r}")
        changed = set(changed_fields or _ECONOMIC_FIELDS)
        invalidated, preserved = [], []
        for consumer_id, entry in self._consumers.items():
            if entry.get("event_id") != event_id:
                continue
            consumed_impact = set(entry.get("consumed_categories") or []) & changed
            current_facts = {key: event.get(key) for key in _ECONOMIC_FIELDS}
            current_fp = _sha(current_facts)
            stale = entry.get("event_facts_fingerprint") != event.get("facts_fingerprint") and bool(consumed_impact)
            if stale:
                invalidated.append({"consumer_id": consumer_id, "changed_consumed_fields": sorted(consumed_impact)})
            else:
                preserved.append({"consumer_id": consumer_id, "reason": "consumed_fields_unchanged_or_fingerprint_current", "current_event_fingerprint": current_fp})
        return {
            "event_id": event_id,
            "changed_fields": sorted(changed),
            "invalidated_consumers": invalidated,
            "preserved_consumers": preserved,
            "summary": {"invalidated": len(invalidated), "preserved": len(preserved)},
        }


def point_in_time_event(event: dict, *, as_of: str | None = None) -> dict | None:
    """Reconstruct an event using only versions/claims known at ``as_of``.

    A later article describing an earlier event therefore cannot leak its later interpretation into
    a historical analysis.
    """
    if not event:
        return None
    if not as_of:
        return copy.deepcopy(event)
    cutoff = _parse_dt(as_of)
    if cutoff is None:
        return copy.deepcopy(event)
    versions = []
    for version in event.get("versions") or []:
        known_at = _parse_dt(version.get("known_at"))
        if known_at is None or known_at <= cutoff:
            versions.append(copy.deepcopy(version))
    if not versions:
        return None
    visible_claim_ids = {claim_id for version in versions for claim_id in (version.get("supporting_claim_ids") or []) if claim_id}
    claims = []
    for claim in event.get("claims") or []:
        discovered = _parse_dt(claim.get("discovered_at") or claim.get("available_at") or claim.get("published_at"))
        if ((claimed_id := claim.get("claim_id")) and claimed_id in visible_claim_ids) or (discovered is not None and discovered <= cutoff and not visible_claim_ids):
            claims.append(copy.deepcopy(claim))
    latest = versions[-1]
    facts = copy.deepcopy(latest.get("facts") or {})
    rebuilt = copy.deepcopy(event)
    rebuilt.update(facts)
    rebuilt["claims"] = claims
    rebuilt["versions"] = versions
    rebuilt["current_version"] = latest.get("version_id")
    rebuilt["facts_fingerprint"] = latest.get("facts_fingerprint")
    rebuilt["reporting_history"] = [row for row in (event.get("reporting_history") or []) if (_parse_dt(row.get("discovered_at")) or cutoff) <= cutoff]
    rebuilt["material_amendments"] = [row for row in (event.get("material_amendments") or []) if (_parse_dt(row.get("known_at")) or cutoff) <= cutoff]
    rebuilt["superseded_versions"] = [row.get("version_id") for row in versions[:-1] if row.get("changed_fields")]
    independent_sources = {(row.get("publisher") or "").lower() for row in rebuilt["reporting_history"] if row.get("independent_corroboration") and row.get("publisher")}
    rebuilt["independent_sources"] = sorted(independent_sources)
    rebuilt["independent_source_count"] = len(independent_sources)
    rebuilt["confidence"] = _event_confidence(independent_sources, claims, rebuilt.get("lifecycle_status") or "announced")
    rebuilt["point_in_time"] = {"as_of": _iso(cutoff), "versions_visible": len(versions), "claims_visible": len(claims)}
    return rebuilt


def event_timeline(event: dict, *, as_of: str | None = None) -> dict:
    """Produce a chronological timeline describing what changed at each known version."""
    snapshot = point_in_time_event(event, as_of=as_of) or event
    timeline = []
    previous_facts: dict | None = None
    for version in snapshot.get("versions") or []:
        facts = version.get("facts") or {}
        is_initial = previous_facts is None
        previously_known = {key: value for key, value in (previous_facts or {}).items() if value not in (None, [], {}, "")}
        # The first version defines the event; it is not a change from a prior state, so
        # nothing is "newly known" and no economic change is reported for it.
        newly_known = {} if is_initial else {key: value for key, value in facts.items() if (previous_facts or {}).get(key) != value}
        changed_economically = [] if is_initial else sorted(set(version.get("changed_fields") or []) & set(_ECONOMIC_FIELDS))
        timeline.append(
            {
                "version_id": version.get("version_id"),
                "known_at": version.get("known_at"),
                "relationship": version.get("relationship"),
                "lifecycle_status": version.get("lifecycle_status"),
                "is_initial_version": is_initial or bool(version.get("is_initial_version")),
                "is_material_change": bool(changed_economically),
                "change_kind": "initial_version" if is_initial else ("economic_change" if changed_economically else "no_economic_change"),
                "initial_facts": copy.deepcopy(facts) if is_initial else {},
                "previously_known": previously_known,
                "newly_known": newly_known,
                "what_changed_economically": changed_economically or (["initial_event_definition"] if is_initial else []),
                "conclusions_requiring_update": changed_economically if previous_facts is not None and changed_economically else (["initial_assessment"] if previous_facts is None else []),
                "conclusions_remaining_valid": [] if previous_facts is None else [key for key in _ECONOMIC_FIELDS if key not in changed_economically],
            }
        )
        previous_facts = facts
    return {
        "event_id": snapshot.get("canonical_event_id"),
        "as_of": as_of,
        "event_category": snapshot.get("event_category"),
        "lifecycle_status": snapshot.get("lifecycle_status"),
        "event_family_id": snapshot.get("event_family_id"),
        "related_event_ids": snapshot.get("related_event_ids") or [],
        "independent_source_count": snapshot.get("independent_source_count"),
        "timeline": timeline,
    }


# Freshness policy helpers ---------------------------------------------------------------------


def policy_for_source_class(source_class: str) -> dict:
    """Return the configured freshness policy for a source/event class."""
    base = source_class if source_class in FRESHNESS_POLICIES else _RESOURCE_CONFIG.get(source_class, "ordinary_company_news")
    return copy.deepcopy(FRESHNESS_POLICIES.get(base, FRESHNESS_POLICIES["ordinary_company_news"]))


def policy_for_event(event: dict, *, source_class: str | None = None) -> dict:
    """Select a freshness policy from event category and materiality when not explicitly supplied."""
    if source_class:
        return policy_for_source_class(source_class)
    category = str(event.get("event_category") or "")
    if category in {"interest_rate_decision", "monetary_policy"}:
        return policy_for_source_class("breaking_high_materiality_news")
    if category in {"regulatory_change", "export_control", "tariff", "sanctions", "trade_restriction", "competition_ruling"}:
        return policy_for_source_class("regulatory_developments")
    if category in {"armed_conflict_geopolitical_escalation", "trade_route_disruption"}:
        return policy_for_source_class("persistent_geopolitical_conditions")
    if category in {"mergers_acquisitions", "earnings_revision", "guidance_change", "management_change", "litigation"}:
        return policy_for_source_class("official_corporate_disclosures")
    return policy_for_source_class("ordinary_company_news")


def freshness_action(event: dict, *, now: str | None = None, source_class: str | None = None) -> dict:
    """Decide whether a source refresh or a full AI reinterpretation is needed."""
    now_dt = _parse_dt(now) or datetime.now(UTC)
    policy = policy_for_event(event, source_class=source_class)
    if policy.get("immutable"):
        return {"action": "reuse_immutable", "ai_reanalysis_required": False, "policy": policy, "reason": "historical_event_evidence_is_immutable_unless_corrected"}
    refresh_hours = policy.get("refresh_hours") or ((policy.get("refresh_minutes") or 30) / 60.0)
    last_evidence = max(
        (_parse_dt(value) for value in [event.get("updated_at"), event.get("first_known_at"), event.get("discovery_date")] if _parse_dt(value) is not None),
        default=None,
    )
    age_hours = ((now_dt - last_evidence).total_seconds() / 3600.0) if last_evidence else None
    fresh = age_hours is None or age_hours <= float(refresh_hours)
    return {
        "action": "reuse_cached" if fresh else "refresh_source",
        "ai_reanalysis_required": False,
        "age_hours": round(age_hours, 3) if age_hours is not None else None,
        "refresh_window_hours": refresh_hours,
        "policy": policy,
        "dimensions": {
            "source_refresh": "fresh" if fresh else "stale",
            "event_state": "current" if fresh else "may_have_changed",
            "economic_assessment": "reusable" if fresh else "reassess_if_event_changed",
            "dependency_estimation": "reusable",
            "company_impact": "reusable",
        },
        "reason": "cache_reused_without_complete_new_ai_analysis" if fresh else "source_refresh_due_but_reanalysis_only_on_substantive_change",
        "note": "a new article repeating an existing event must not automatically trigger a complete new AI analysis",
    }


def detect_substantive_change(previous_event: dict, updated_event: dict) -> dict:
    """Return changed economic fields between two event snapshots."""
    changed = [key for key in _ECONOMIC_FIELDS if previous_event.get(key) != updated_event.get(key)]
    return {
        "substantive_change": bool(changed),
        "changed_fields": changed,
        "previous_fingerprint": previous_event.get("facts_fingerprint"),
        "updated_fingerprint": updated_event.get("facts_fingerprint"),
        "downstream_invalidation_required": changed,
        "unaffected_cached_conclusions_remain_valid": True,
    }


def source_provenance_summary(event: dict) -> dict:
    """Summarise traceable source provenance and independence for an event."""
    claims = event.get("claims") or []
    publishers = sorted({str(claim.get("publisher")) for claim in claims if claim.get("publisher")})
    originals = []
    seen_signatures = set()
    for claim in claims:
        signature = claim.get("text_signature")
        if signature and signature in seen_signatures:
            pass
        elif claim.get("accessible") and not claim.get("discovery_only"):
            originals.append({"publisher": claim.get("publisher"), "source_id": claim.get("source_id"), "tier": claim.get("source_tier"), "locator": claim.get("url") or claim.get("document_id")})
        if signature:
            seen_signatures.add(signature)
    return {
        "claims": len(claims),
        "publishers": publishers,
        "original_or_primary_sources": originals,
        "independent_source_count": event.get("independent_source_count"),
        "discovery_only_claims": sum(1 for claim in claims if claim.get("discovery_only")),
        "traced_locator_claims": sum(1 for claim in claims if sourced_locator({"url": claim.get("url"), "document_id": claim.get("document_id")}, claim.get("url"))),
    }
