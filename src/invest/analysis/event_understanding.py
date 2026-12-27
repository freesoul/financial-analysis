"""Structured event understanding, substantiveness checks and financial materiality (Milestone 7.5.4B.1).

This module separates what a document *is* from the economic event it may describe. A filing
cover page, a statistical observation, market commentary, a politician's disclosed trade and a
substantive regulatory rule are represented by distinct ``event_kind`` values so downstream
classification, verification, duration, materiality and valuation decisions do not treat mere
keyword presence as an economically meaningful development.

All functions are deterministic and require no network or AI access.
"""

# pylint: disable=too-many-lines,line-too-long,too-many-return-statements,too-many-statements,too-many-branches,too-many-locals,too-many-arguments,too-many-positional-arguments
# ruff: noqa: E501

from __future__ import annotations

import html
import re
from datetime import UTC, date, datetime

from ..coercion import parse_date as _coercion_parse_date

EVENT_KINDS = (
    "document_publication",
    "corporate_announcement",
    "reported_financial_result",
    "guidance_issuance",
    "guidance_revision",
    "regulatory_proposal",
    "enacted_regulation",
    "effective_restriction",
    "economic_observation",
    "commodity_price_movement",
    "underlying_supply_demand_event",
    "market_commentary",
    "speculation",
    "unverified_claim",
    "material_economic_development",
)

EVENT_KIND_LABELS = {
    "document_publication": "document publication (header or cover page)",
    "corporate_announcement": "corporate announcement",
    "reported_financial_result": "reported financial result",
    "guidance_issuance": "new guidance issuance",
    "guidance_revision": "guidance revision",
    "regulatory_proposal": "regulatory proposal",
    "enacted_regulation": "enacted regulation",
    "effective_restriction": "effective restriction",
    "economic_observation": "economic observation",
    "commodity_price_movement": "commodity price movement",
    "underlying_supply_demand_event": "underlying supply/demand event",
    "market_commentary": "market commentary or opinion",
    "speculation": "speculation or unconfirmed report",
    "unverified_claim": "unverified claim",
    "material_economic_development": "material economic development",
}

NON_EVENT_KINDS = frozenset(
    {
        "document_publication",
        "economic_observation",
        "commodity_price_movement",
        "market_commentary",
        "speculation",
        "unverified_claim",
    }
)

MATERIAL_EVENT_KINDS = frozenset(
    {
        "corporate_announcement",
        "reported_financial_result",
        "guidance_issuance",
        "guidance_revision",
        "enacted_regulation",
        "effective_restriction",
        "underlying_supply_demand_event",
        "material_economic_development",
        "regulatory_proposal",
    }
)

#: Kinds that are leading hypotheses only and cannot establish a current legal or economic effect.
LEAD_ONLY_KINDS = frozenset({"regulatory_proposal", "speculation", "unverified_claim", "market_commentary"})

_BOILERPLATE_PATTERNS = (
    r"united states\s+securities and exchange commission",
    r"\bwashington,?\s*d\.?c\.?\s*20549\b",
    r"^form\s+(?:8-k|6-k|10-q|10-k|20-f|40-f|s-1|s-3|8-k/a|6-k/a)\b",
    r"^current report pursuant to section 13 or 15\(d\)",
    r"^report of foreign private issuer pursuant to rule 13a-16 or 15d-16",
    r"pursuant to section 13 or 15\(d\) of the securities exchange act",
    r"pursuant to rule 13a-16 or 15d-16",
    r"commission file (?:number|no\.?)",
    r"date of report \(date of earliest event reported\)",
    r"securities registered pursuant to section 12\(b\) of the act",
    r"indicate by check mark whether the registrant",
    r"indicate by check mark whether the registrant is a large accelerated filer",
    r"emerging growth company",
    r"if an emerging growth company, indicate by check mark",
    r"title of each class",
    r"trading symbol\(s\)",
    r"name of each exchange on which registered",
    r"check the appropriate box below if the form 8-k filing",
    r"the registrant has duly caused this report to be signed",
    r"pursuant to the requirements of the securities exchange act",
    r"signed pursuant to the requirements",
    r"^signatures?\s*$",
    r"^by:\s*/s/",
    r"^/s/",
    r"^exhibit\s+(?:index|no\.?|number)",
    r"^ex-\d+(?:\.\d+)?\b",
    r"^table of contents$",
    r"^page\s+\d+\s+of\s+\d+$",
    r"^accession number[: ]",
    r"^cik[: ]",
    r"^central index key[: ]",
    r"^commission file",
    r"^incorporated by reference",
    r"^this (?:current )?report (?:includes|contains) forward-looking statements",
    r"this report contains forward-looking statements",
    r"no one has been appointed",
    r"^http[s]?://",
    r"^document (?:and entity )?information",
    r"^entity information",
    r"^xbrl",
    r"^cover page$",
    r"^item\s+\d+\.\d+\s*$",
)

_BOILERPLATE_RE = tuple(re.compile(pattern, re.IGNORECASE) for pattern in _BOILERPLATE_PATTERNS)

_HEADER_WORDS_RE = re.compile(
    r"\b(?:form\s+(?:8-k|6-k|10-q|10-k|20-f|40-f)|filed|filing|primary document excerpt|securities and exchange commission|"
    r"current report|foreign private issuer|commission file|accession|exhibit index|cover page)\b",
    re.IGNORECASE,
)

_ACTION_VERBS = (
    "announced",
    "announces",
    "reported",
    "reports",
    "agreed",
    "acquired",
    "acquisition",
    "merger",
    "launched",
    "adopted",
    "issued",
    "imposed",
    "prohibited",
    "required",
    "restricted",
    "cut",
    "cuts",
    "reduced",
    "raised",
    "increased",
    "lowered",
    "acquired",
    "signed",
    "approved",
    "declared",
    "appointed",
    "resigned",
    "filed",
    "effective",
    "takes effect",
    "established",
    "expanded",
    "extended",
    "suspended",
    "reversed",
    "withdrew",
    "warned",
    "forecast",
    "expects",
)

_CONDITIONAL_RE = re.compile(
    r"\b(?:if|unless|provided that|subject to|except|excluding|exempt(?:ed|ion)?|only if|conditioned on|contingent on|where|when)\b[^.;]{0,220}",
    re.IGNORECASE,
)

_DATE_PATTERNS = (
    re.compile(r"\b(\d{4}-\d{2}-\d{2})\b"),
    re.compile(
        r"\b(?:january|february|march|april|may|june|july|august|september|october|november|december)\s+\d{1,2},\s+\d{4}\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)\.?\s+\d{1,2},\s+\d{4}\b",
        re.IGNORECASE,
    ),
)

_SPECULATION_RE = re.compile(
    r"\b(?:reportedly|rumou?r(?:s|ed)?|sources (?:say|said)|people familiar with|speculat(?:e|ed|ing|ion)|said to be|"
    r"unconfirmed|is expected to|are expected to|may |might |could )\b",
    re.IGNORECASE,
)
_ESTABLISHED_RE = re.compile(
    r"\b(?:announced|adopted|issued final rule|published final rule|signed|approved|took effect|takes effect|is effective|became effective|"
    r"reported|agreed to|declared|imposed|prohibited|effective on|effective as of)\b",
    re.IGNORECASE,
)
_COMMENTARY_RE = re.compile(
    r"\b(?:vs\.?|versus|which holds up better|hard to justify|easy to justify|bullish|bearish|stock forecast|price target|"
    r"analyst (?:says|said|view|note)|what to know|live updates|opinion|commentary|explained|here'?s why|why .{0,60}(?:fell|rose|is|are|sank|jumped)|"
    r"could be a|might be|is it time to buy|should you buy|top picks?|market talk|talking points|pros and cons)\b",
    re.IGNORECASE,
)
_POLITICIAN_TRADE_RE = re.compile(
    r"\b(?:rep\.?|representative|senator|congressman|congresswoman|member of congress|politician|lawmaker)\b.{0,120}\b(?:sells?|sold|selling|trims?|bought|buys?|purchases?|trades?|holdings?)\b|"
    r"\b(?:sells?|sold|selling|trims?|bought|buys?|purchases?|trades?)\b.{0,80}\b(?:rep\.?|representative|senator|congressman|congresswoman|member of congress|politician|lawmaker)\b",
    re.IGNORECASE,
)
_HISTORICAL_REFERENCE_RE = re.compile(
    r"\b(?:years? ago|last year|in (?:19|20)\d{2}\b|previously|earlier announced|recalls?|look(?:s|ing)? back|anniversary|"
    r"revisiting|revisited|history of|past (?:examples|episodes)|compare[sd]? with|similar to)\b|"
    r"\b(?:recap|what happened when|one year later|two years later)\b",
    re.IGNORECASE,
)
_PROPOSAL_RE = re.compile(
    r"\b(?:proposed rule|notice of proposed rulemaking|proposal to|draft rule|draft regulation|request for comments?|public comment period|"
    r"proposes to|consultation on|proposed (?:restrictions?|controls?|tariffs?|regulation|rules?)|seeking comment|"
    r"(?:house|senate|congress|parliament)\b.{0,40}\b(?:passes?|passed|approves?|approved|sends?|sent|advances?|advanced)\b.{0,50}\b(?:controls?|restrictions?|bill|act|legislation|rules?)|"
    r"\b(?:bill|legislation)\b.{0,40}\b(?:passed|approved|awaiting signature|sent to)\b)\b",
    re.IGNORECASE,
)
_FINAL_RULE_RE = re.compile(
    r"\b(?:final rule|final regulation|interim final rule|issued a final rule|adopts? (?:a )?final rule|published final rule|"
    r"rules and regulations of the (?:department|bureau|commission)|finalizes? (?:the )?(?:rule|restrictions?|regulation))\b",
    re.IGNORECASE,
)
_EFFECTIVE_DATE_RE = re.compile(
    r"(?:takes? effect|effective|became effective|becomes effective)\s+(?:on|as of)?\s*(\d{4}-\d{2}-\d{2}|(?:january|february|march|april|may|june|july|august|september|october|november|december)\s+\d{1,2},\s+\d{4})",
    re.IGNORECASE,
)
_GUIDANCE_REVISION_RE = re.compile(
    r"\b(?:raises?|raised|raising|cuts?|cutting|lowers?|lowered|reduces?|reduced|updates?|updated|revises?|revised|withdraws?|withdrew|suspends?|suspended)\b.{0,50}\b(?:guidance|outlook|forecast|targets?|estimates?|projections?)\b|"
    r"\b(?:guidance|outlook|forecast|targets?|estimates?)\b.{0,30}\b(?:raised|cut|lowered|reduced|updated|revised|withdrawn|suspended)\b|"
    r"\b(?:weak|soft|disappointing|weakens?|drags?)\b.{0,35}\b(?:guidance|outlook|forecast|targets?)\b",
    re.IGNORECASE,
)
_GUIDANCE_ISSUANCE_RE = re.compile(
    r"\b(?:issues?|issued|provides?|provided|introduces?|introduced|sets?|set|initiates?|initiated|announces?|announced)\b.{0,50}\b(?:guidance|outlook)\b|"
    r"\b(?:initial|inaugural|new) (?:guidance|outlook)\b",
    re.IGNORECASE,
)
_RESULT_RE = re.compile(
    r"\b(?:reports?|reported|announces?|announced|posts?|posted|delivers?|delivered)\b.{0,60}\b(?:results?|earnings|financial results|results of operations|revenue|sales|net income|arr)\b|"
    r"\b(?:quarterly|quarter|q[1-4]|fourth[- ]quarter|first[- ]quarter|second[- ]quarter|third[- ]quarter|fiscal|full[- ]year|annual)\b.{0,30}\b(?:results?|earnings|revenue|sales|net income|arr)\b|"
    r"\b(?:net income|diluted eps|earnings per share|revenue (?:of|was|were|increased|decreased|grew|fell)|arr (?:of|was|grew|increased))\b|"
    r"\brevenues?\b.{0,25}\b(?:top|tops|topped|exceed|exceeds|exceeded|reach|reaches|reached)\b",
    re.IGNORECASE,
)
_CORPORATE_RE = re.compile(
    r"\b(?:announces?|announced|agrees? to|agreed to|acquires?|acquired|acquisition of|merger with|launches?|launched|unveils?|unveiled|appoints?|appointed|"
    r"confirms?\b.{0,50}\b(?:deal|agreement|contract|win|rights)|scores?\b.{0,30}\b(?:deal|contract|rights)|rights? to (?:stream|broadcast)|"
    r"expansion plans?|new (?:tools?|products?|innovations?)|"
    r"resigns?|resigned|steps down|declares?|declared|dividend|repurchases?|buyback|offering|underwrit|partnership|strategic partnership|"
    r"multi-year (?:contract|agreement)|contract award|awarded|wins? (?:a )?contract|major order|large order|framework agreement|call-off|"
    r"supply agreement|contract worth|signs? (?:a )?(?:contract|agreement)|settlement|settles?|recall|investigation|probe|"
    r"lawsuit|approval|approved by|license|licensing agreement|joint venture|investment of|to invest|capacity expansion|new plant)\b",
    re.IGNORECASE,
)
_CORPORATE_DISTRESS_OR_POLICY_RE = re.compile(
    r"\b(?:faces?|subject to|hit by|affected by|impacted by|exposed to|banned|blocked|blacklisted|placed on|added to|restricted from|tariff(?:s)? on|sanction(?:s)? on)\b",
    re.IGNORECASE,
)
_COMMODITY_RE = re.compile(
    r"\b(?:brent|wti|crude|oil|natural gas|gasoline|diesel|jet fuel|heating oil|gold|silver|copper|aluminium|aluminum|steel|lithium|cobalt|wheat|corn|soybean|"
    r"rare earth|rare gas|commodity|price per barrel|usd per barrel|usd_per_bbl|per barrel)\b",
    re.IGNORECASE,
)
_SUPPLY_DEMAND_EVENT_RE = re.compile(
    r"\b(?:production cut|output cut|production increase|production shut[- ]?ins?|supply (?:cut|disruption|shortage|increase|constraint)|opec\+? (?:cut|decision|increase|agreement)|"
    r"shutdown|shut[- ]?ins?|outage|attacks? on|pipeline|refinery|sanction(?:s)? on|embargo|export ban|export restriction|strategic petroleum reserve|spare capacity|"
    r"inventory draw|stockpile|hurricane|blockade|closed strait|strait closed|mine closure|harvest failure|drought)\b",
    re.IGNORECASE,
)
_REGULATORY_SCOPE_RE = re.compile(
    r"\b(?:export controls?|export restrictions?|export licenses?|import restrictions?|sanctions?|embargo(?:es)?|tariffs?|antitrust|price caps?|emissions|"
    r"compliance|prohibit(?:s|ed|ing)?|restrict(?:s|ed|ing|ion|ions)?|licensing requirements?|screening|entity list|foreign direct investment|outbound investment)\b",
    re.IGNORECASE,
)

_STOP_TOKENS = frozenset(
    {
        "a",
        "an",
        "the",
        "and",
        "or",
        "of",
        "to",
        "in",
        "on",
        "for",
        "with",
        "by",
        "at",
        "from",
        "as",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "being",
        "this",
        "that",
        "these",
        "those",
        "its",
        "their",
        "his",
        "her",
        "it",
        "new",
        "says",
        "said",
        "after",
        "before",
        "amid",
        "into",
        "about",
        "over",
        "under",
        "up",
        "down",
        "form",
        "filed",
        "filing",
        "report",
        "primary",
        "document",
        "excerpt",
        "announces",
        "announced",
        "update",
        "news",
        "inc",
        "corp",
        "corporation",
        "company",
        "ltd",
        "plc",
        "nv",
        "co",
        "group",
        "holdings",
        "llc",
    }
)


def _normalize(text: object) -> str:
    raw = str(text or "")
    raw = raw.replace("\u00a0", " ").replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"')
    raw = re.sub(r"<script.*?</script>", " ", raw, flags=re.IGNORECASE | re.DOTALL)
    raw = re.sub(r"<style.*?</style>", " ", raw, flags=re.IGNORECASE | re.DOTALL)
    raw = re.sub(r"<noscript.*?</noscript>", " ", raw, flags=re.IGNORECASE | re.DOTALL)
    raw = re.sub(r"<(?:nav|header|footer|aside|form|svg|template).*?</(?:nav|header|footer|aside|form|svg|template)>", " ", raw, flags=re.IGNORECASE | re.DOTALL)
    raw = re.sub(r"<[^>]+>", " ", raw)
    raw = html.unescape(raw).replace("\u00a0", " ")
    raw = raw.replace("&nbsp;", " ").replace("&amp;", "&").replace("&#39;", "'").replace("&quot;", '"')
    raw = re.sub(r"[ \t]+", " ", raw)
    raw = re.sub(r"\n\s*\n+", "\n", raw)
    return raw.strip()


def _split_segments(text: str) -> list[str]:
    """Split into lines and sentence-like segments suitable for boilerplate removal."""
    segments: list[str] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        # Very long lines (HTML-stripped filings) are split into sentence chunks.
        if len(line) > 400:
            parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9])", line)
            segments.extend(part.strip() for part in parts if part.strip())
        else:
            parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9])", line)
            segments.extend(part.strip() for part in parts if part.strip())
    return segments


def _is_boilerplate_segment(segment: str) -> bool:
    lowered = segment.strip().lower()
    if not lowered:
        return True
    boilerplate_hits = sum(1 for pattern in _BOILERPLATE_RE if pattern.search(lowered))
    substantive_markers = re.search(
        r"\b(?:announces?|announced|acquires?|acquired|agreed|takes? effect|licensing requirements?|prohibits?|requires?|"
        r"reported revenue|reported net income|financial results|results of operations|net income was|diluted earnings per share|"
        r"issued guidance|production cut|supply disruption|tariff(?:s)? on|sanction(?:s)? on)\b",
        lowered,
    )
    if boilerplate_hits >= 3 and not substantive_markers:
        return True
    if any(pattern.search(lowered) for pattern in _BOILERPLATE_RE):
        # A real sentence that merely references a rule can still contain "pursuant"; only drop
        # when the segment is dominated by the boilerplate phrase rather than substantive content.
        stripped = segment
        for pattern in _BOILERPLATE_RE:
            stripped = pattern.sub(" ", stripped)
        remaining = re.sub(r"[^a-z0-9]", "", stripped.lower())
        if len(remaining) < 40:
            return True
    # Cover-page metadata: mostly identifiers, dates and labels with no verb-like economic action.
    if re.match(r"^[\W\d_]+$", segment):
        return True
    if boilerplate_hits >= 2 and any(token in lowered for token in ("skip to ", "cookie", "javascript", "function(", "window.", "var ", "gtag(", "menu", "breadcrumb")):
        return True
    if len(lowered) < 90 and any(
        token in lowered for token in ("skip to ", "main navigation", "sub-navigation", "cookie", "javascript", "fancybox", "window.", "gtag(", "menu", "search", "sign in", "contact us")
    ):
        return True
    if re.match(r"^(?:item\s+\d+\.\d+\.?|part\s+[i1-9]+\.?)(?:\s*[-\u2013\u2014:]?\s*[a-z ,/&()-]{0,80})?$", lowered) and len(lowered) < 110:
        return True
    return bool(
        re.search(r"(?:commission file|trading symbol|exchange|telephone|address|zip code|registrant|title of each class)", lowered)
        and len(segment) < 220
        and not re.search(r"\b(?:announced|reported|adopted|issued|effective|agreed|acquired|revenue|income)\b", lowered)
    )


def strip_document_boilerplate(text: object) -> dict:
    """Separate substantive prose from filing headers, cover pages and navigation boilerplate."""
    normalized = _normalize(text)
    if not normalized:
        return {
            "clean_text": "",
            "substantive_segments": [],
            "boilerplate_segments": [],
            "boilerplate_ratio": 1.0,
            "total_chars": 0,
            "substantive_chars": 0,
        }
    segments = _split_segments(normalized)
    kept: list[str] = []
    removed: list[str] = []
    for segment in segments:
        if _is_boilerplate_segment(segment):
            removed.append(segment)
        else:
            kept.append(segment)
    clean_text = " ".join(kept).strip()
    total_chars = max(1, len(normalized))
    boilerplate_ratio = round(sum(len(item) for item in removed) / total_chars, 4)
    return {
        "clean_text": clean_text,
        "substantive_segments": kept,
        "boilerplate_segments": removed,
        "boilerplate_ratio": boilerplate_ratio,
        "total_chars": len(normalized),
        "substantive_chars": len(clean_text),
    }


def _tokenize(text: str) -> set[str]:
    tokens = {token for token in re.findall(r"[a-z0-9][a-z0-9&.-]*[a-z0-9]?|[a-z0-9]", text.lower()) if len(token) > 1}
    return {token.strip(".-") for token in tokens if token.strip(".-") not in _STOP_TOKENS}


# Generic words that appear in almost any company description or filing and therefore never
# establish topical relevance or an affected business on their own. Numeric/decimal fragments
# (years, guidance amounts such as "27.90") are likewise never relevance evidence: they may
# support a magnitude check elsewhere, but a shared number is not a shared business.
_MATERIALITY_GENERIC_TOKENS = frozenset(
    {
        "across",
        "additional",
        "also",
        "business",
        "companies",
        "company",
        "could",
        "during",
        "equipment",
        "following",
        "global",
        "including",
        "industry",
        "market",
        "may",
        "might",
        "more",
        "other",
        "products",
        "related",
        "services",
        "should",
        "software",
        "systems",
        "technology",
        "than",
        "then",
        "those",
        "through",
        "will",
        "with",
        "within",
        "would",
    }
)


def _distinctive_tokens(tokens: set[str]) -> set[str]:
    """Alphabetic, non-generic tokens only; numeric fragments never count as relevance."""
    return {token for token in tokens if token.isalpha() and len(token) >= 4 and token not in _STOP_TOKENS and token not in _MATERIALITY_GENERIC_TOKENS}


def _label_strings(value: object) -> list[str]:
    """String labels from a string/list/dict collection (structured phrases, never raw tokens)."""
    out: list[str] = []
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, (list, tuple)):
        for item in value:
            if isinstance(item, str) and item.strip():
                out.append(item.strip())
            elif isinstance(item, dict):
                for key in ("label", "name", "subject", "factor_subject", "product", "segment", "customer", "commodity", "title"):
                    raw = item.get(key)
                    if isinstance(raw, str) and raw.strip() and (" " in raw.strip() or len(raw.strip()) >= 4):
                        out.append(raw.strip())
                        break
    return out


def _affected_business_phrases(event: dict, context: dict, geopolitical: dict, *, event_tokens: set[str], event_text: str) -> list[str]:
    """Structured affected-business/dependency phrases matched at phrase level.

    Falls back to an explicit empty list (unresolved) rather than raw overlapping word
    fragments such as guidance amounts, years or generic verbs.
    """
    explicit = _label_strings(event.get("affected_business") or event.get("affected_business_or_dependency"))
    if explicit:
        return explicit[:6]
    candidates: list[str] = []
    candidates.extend(_label_strings(geopolitical.get("matched_products")))
    candidates.extend(_label_strings(geopolitical.get("dependency_matches")))
    candidates.extend(_label_strings(event.get("matched_dependencies")))
    for key in ("segments", "segment_classifications", "products", "services", "customers", "commodities", "suppliers"):
        candidates.extend(_label_strings(context.get(key)))
    matched: list[str] = []
    normalized_event = re.sub(r"[^a-z0-9]+", " ", str(event_text or "").lower())
    for phrase in candidates:
        cleaned = phrase.strip()
        if not cleaned or cleaned in matched:
            continue
        phrase_tokens = _distinctive_tokens(_tokenize(cleaned))
        if not phrase_tokens:
            continue
        normalized_phrase = re.sub(r"[^a-z0-9]+", " ", cleaned.lower()).strip()
        if (normalized_phrase and normalized_phrase in normalized_event) or phrase_tokens <= event_tokens:
            matched.append(cleaned)
        if len(matched) >= 6:
            break
    return matched


def _parse_date(value: object) -> date | None:
    """Lenient date parsing for claim metadata.

    ``invest.coercion.parse_date`` handles date/datetime objects and ISO date prefixes; the
    fallbacks below additionally cover ISO dates embedded in longer text and month-name
    formats ("January 5, 2026") that coercion does not parse. Non-string/non-date inputs
    keep the previous stringify-and-search behaviour.
    """
    if isinstance(value, date):
        return _coercion_parse_date(value)
    if isinstance(value, str) and re.match(r"\d{4}-\d{2}-\d{2}", value.strip()):
        parsed = _coercion_parse_date(value)
        if parsed is not None:
            return parsed
    text = str(value or "").strip()
    if not text:
        return None
    match = re.search(r"\d{4}-\d{2}-\d{2}", text)
    if match:
        try:
            return date.fromisoformat(match.group(0))
        except ValueError:
            pass
    for month_fmt in ("%B %d, %Y", "%b %d, %Y", "%b. %d, %Y"):
        try:
            return datetime.strptime(text[:24].strip(), month_fmt).date()
        except ValueError:
            continue
    return None


def _is_statistical_observation(claim: dict) -> bool:
    metadata = claim.get("metadata") if isinstance(claim.get("metadata"), dict) else {}
    source_id = str(claim.get("source_id") or "")
    series_id = str(metadata.get("series_id") or claim.get("series_id") or "")
    combined = " ".join(str(claim.get(key) or "") for key in ("title", "summary", "text", "text_excerpt")).lower()
    if source_id == "eia" and not series_id and metadata.get("observation_value") is None:
        # EIA outlook/report pages can report an actual supply shock with mechanism evidence rather
        # than only a statistical price observation. Explicit supply-event language takes precedence.
        return not (
            _SUPPLY_DEMAND_EVENT_RE.search(combined)
            and re.search(
                r"\b(?:production shut[- ]?ins?|supply (?:disruption|shortage|cut)|attacks? on (?:oil|energy) infrastructure|constrained flows?|blockade|outage|ceasefire|armed conflict|military conflict)\b",
                combined,
                re.IGNORECASE,
            )
        )
    if source_id in {"fred", "eia", "bls", "bea"} or series_id or metadata.get("observation_value") is not None:
        return True
    return bool(re.search(r"\b(?:observed value|statistical observation|series [a-z0-9]+:|vintage \d{4}-\d{2}-\d{2})\b", combined))


def extract_event_structure(
    title: object = "",
    text: object = "",
    *,
    summary: object = "",
    metadata: dict | None = None,
    published_at: object = None,
) -> dict:
    """Extract who did what, affecting whom, when and under which conditions."""
    metadata = metadata if isinstance(metadata, dict) else {}
    raw_title = _normalize(title)
    combined = _normalize(" ".join(str(part or "") for part in (title, summary, text)))
    lowered = combined.lower()

    actor = None
    entities = metadata.get("entities") or metadata.get("agencies") or []
    if isinstance(entities, list) and entities:
        actor = str(entities[0]).strip()
    if not actor:
        candidates = [agent.get("name") if isinstance(agent, dict) else str(agent) for agent in (metadata.get("agencies") or []) if agent]
        if candidates:
            actor = candidates[0].strip()
    if not actor:
        match = re.match(
            r"^(?:the\s+)?([A-Z][A-Za-z0-9&.,' -]{1,60}?)(?:\s+(?:announces?|announced|reports?|reported|agrees?|agreed|faces?|issues?|issued|proposes?|proposed|adopts?|adopted|imposes?|imposed|files?|filed|sues?|sued|warns?|warned|to|will|has|is)\b|[:—-])",
            raw_title,
        )
        if match:
            candidate = match.group(1).strip()
            if not re.match(r"^(?:form\s+\S+|sec|us|u\.s\.|new|final|proposed|market|live|why|how)\b", candidate, re.IGNORECASE):
                actor = candidate
    action = None
    for verb in _ACTION_VERBS:
        if re.search(rf"\b{re.escape(verb)}\b", lowered):
            action = verb
            # Prefer the phrase around the verb for readability.
            match = re.search(rf"\b({re.escape(verb)}(?:\s+\w+){{0,6}})", combined, re.IGNORECASE)
            if match:
                action = match.group(1).strip()
            break
    if action is None and raw_title:
        # Short titles often omit a canonical verb ("Brent crude oil observed value...").
        head = re.split(r"[:\u2014\u2013-]", raw_title)[0].strip()
        if head:
            action = head[:120]

    affected_party = None
    affected_match = re.search(
        r"\b(?:affecting|affects?|impacting|impacts?|hitting|hits|for|covering|restricting|restricts|banning|bans|targeting|targets|prohibiting|prohibits)\s+([A-Za-z0-9&.,' -]{2,90}?)(?=\.|,|;|\b(?:since|after|until|through|under|with|by|effective|from)\b|$)",
        combined,
        re.IGNORECASE,
    )
    if affected_match:
        candidate = affected_match.group(1).strip(" ,.;:-")
        if len(candidate) >= 3 and candidate.lower() not in {"the", "a", "an", "its", "his", "her", "their"}:
            affected_party = candidate[:120]
    if not affected_party and metadata.get("products"):
        products = metadata.get("products")
        if isinstance(products, list) and products:
            affected_party = str(products[0])

    explicit_dates: list[str] = []
    for pattern in _DATE_PATTERNS:
        for match in pattern.finditer(combined):
            value = match.group(0).strip()
            if value not in explicit_dates:
                explicit_dates.append(value)
    effective_on = metadata.get("effective_on") or metadata.get("effective_date")
    if effective_on:
        parsed = _parse_date(effective_on)
        if parsed and parsed.isoformat() not in explicit_dates:
            explicit_dates.append(parsed.isoformat())
    effective_match = _EFFECTIVE_DATE_RE.search(combined)
    when = None
    if effective_match:
        when = effective_match.group(1).strip()
    elif explicit_dates:
        when = explicit_dates[0]
    elif published_at:
        when = str(published_at)[:10]

    conditions = []
    for match in _CONDITIONAL_RE.finditer(combined):
        clause = match.group(0).strip(" ,.;")
        if clause and clause not in conditions:
            conditions.append(clause[:240])

    certainty = "unclear"
    if _SPECULATION_RE.search(combined) and not _ESTABLISHED_RE.search(combined):
        certainty = "speculative_or_unconfirmed"
    elif _ESTABLISHED_RE.search(combined):
        certainty = "established_in_source"
    elif re.search(r"\bwill\b", lowered):
        certainty = "announced_future"

    substantive_sentences = [sentence.strip() for sentence in re.split(r"(?<=[.!?])\s+", combined) if sentence.strip() and not _is_boilerplate_segment(sentence)][:4]

    result = {
        "actor": actor,
        "action": action,
        "affected_party": affected_party,
        "when": when,
        "explicit_dates": explicit_dates,
        "conditions": conditions,
        "certainty": certainty,
        "substantive_sentences": substantive_sentences,
    }
    missing = [key for key in ("actor", "action", "affected_party", "when") if not result.get(key)]
    result["missing_elements"] = missing
    result["identified_elements"] = 4 - len(missing)
    return result


def assess_substantive_evidence(claim: dict) -> dict:
    """Determine whether a claim supplies substantive, claim-specific source content."""
    claim = claim if isinstance(claim, dict) else {}
    metadata = claim.get("metadata") if isinstance(claim.get("metadata"), dict) else {}
    title = _normalize(claim.get("title") or claim.get("original_title") or "")
    summary = _normalize(claim.get("summary") or "")
    raw_text = _normalize(claim.get("text") or claim.get("text_excerpt") or "")
    accessible_provided = "accessible" in claim
    accessible = bool(claim.get("accessible")) if accessible_provided else bool(title or summary or raw_text)
    discovery_only = bool(claim.get("discovery_only"))
    source_id = str(claim.get("source_id") or "")
    source_family = str(claim.get("source_family") or "")

    if discovery_only or not accessible:
        structure = extract_event_structure(title, raw_text or summary, summary=summary, metadata=metadata, published_at=claim.get("published_at"))
        return {
            "substantive": False,
            "evidence_class": "discovery_or_inaccessible",
            "evidence_status_class": "discovery_only" if discovery_only else "inaccessible",
            "boilerplate_detected": False,
            "boilerplate_ratio": 0.0,
            "substantive_chars": 0,
            "clean_text": raw_text or summary,
            "supports_event_claim": False,
            "supports_publication_only": False,
            "specific_claim_detected": False,
            "claim_tokens": [],
            "missing_elements": structure["missing_elements"],
            "structured_event": structure,
        }

    if _is_statistical_observation(claim):
        observation_text = raw_text or summary or title
        structure = extract_event_structure(title, observation_text, summary=summary, metadata=metadata, published_at=claim.get("published_at"))
        return {
            "substantive": True,
            "evidence_class": "statistical_observation",
            "evidence_status_class": "statistical_observation",
            "boilerplate_detected": False,
            "boilerplate_ratio": 0.0,
            "substantive_chars": len(observation_text),
            "clean_text": observation_text,
            "supports_event_claim": False,
            "supports_publication_only": True,
            "specific_claim_detected": False,
            "claim_tokens": [],
            "missing_elements": structure["missing_elements"],
            "structured_event": structure,
        }

    # Prefer the source text; fall back to summary only when the item has no body text.
    primary_text = raw_text or ""
    secondary_text = summary
    stripped_primary = strip_document_boilerplate(primary_text) if primary_text else None
    stripped_secondary = strip_document_boilerplate(secondary_text) if secondary_text else None
    clean_primary = stripped_primary["clean_text"] if stripped_primary else ""
    clean_secondary = stripped_secondary["clean_text"] if stripped_secondary else ""

    # A generic SEC filing metadata summary ("Form 8-K filing with items n/a") is not content.
    generic_summary = bool(
        re.fullmatch(
            r"form\s+\S+\s+filing\s+with\s+items?\s+(?:n/a|[0-9., ]+|not specified)\.?",
            secondary_text.strip(),
            re.IGNORECASE,
        )
    )
    if generic_summary:
        clean_secondary = ""

    filing_header_title = bool(re.search(r"\b(?:8-K|6-K|10-Q|10-K|20-F|40-F)\b", title, re.IGNORECASE) and re.search(r"\bfiled\s+\d{4}-\d{2}-\d{2}\b", title, re.IGNORECASE))
    used_primary = bool(clean_primary)
    clean_text = clean_primary if used_primary else clean_secondary
    boilerplate_ratio = 1.0
    substantive_chars = 0
    boilerplate_detected = False
    if used_primary and stripped_primary:
        boilerplate_ratio = stripped_primary["boilerplate_ratio"]
        substantive_chars = stripped_primary["substantive_chars"]
        boilerplate_detected = bool(stripped_primary["boilerplate_segments"]) or boilerplate_ratio > 0.25
    elif stripped_secondary:
        boilerplate_ratio = stripped_secondary["boilerplate_ratio"]
        substantive_chars = stripped_secondary["substantive_chars"]
        boilerplate_detected = bool(stripped_secondary["boilerplate_segments"]) or boilerplate_ratio > 0.25

    # SEC cover/exhibit-list documents can retain long Item 2.02/non-GAAP or exhibit-title prose
    # without reporting any actual event content. Those are publication shells, not substantive
    # evidence, even when the extracted text is large.
    form_hint = " ".join(
        part
        for part in (
            title,
            str(metadata.get("form") or ""),
            str(metadata.get("filing_type") or ""),
            primary_text[:700],
        )
        if part
    )
    financial_figures = bool(
        re.search(r"\$\s?\d[\d,]*(?:\.\d+)?", clean_text) or re.search(r"\b\d+(?:\.\d+)?\s?%", clean_text) or re.search(r"\b\d+(?:\.\d+)?\s*(?:billion|million|trillion)\b", clean_text, re.IGNORECASE)
    )
    sec_filing_shell = False
    if source_id == "sec_edgar":
        if re.search(r"\b8-K\b", form_hint, re.IGNORECASE) and re.search(r"\bItem\s+2\.02\b", clean_text, re.IGNORECASE):  # noqa: SIM102
            if not financial_figures and not re.search(r"\bItem\s+(?:1\.01|2\.01|5\.02|7\.01|8\.01)\b", clean_text, re.IGNORECASE):
                sec_filing_shell = True
        if (
            re.search(r"\b6-K\b", form_hint, re.IGNORECASE)
            and re.search(r"\bexhibits?\s+99\.1\b", clean_text, re.IGNORECASE)
            and not re.search(r"\bItem\s+[1-9]\.\d{2}\b", clean_text, re.IGNORECASE)
            and len(clean_text) < 4500
        ):
            sec_filing_shell = True

    generic_release_title = bool(
        re.search(r"\b(?:press release|news release|media release|ad hoc release)\b", title.lower())
        and not re.search(
            r"\b(?:awarded|contract|order|acquires?|reports?|announces?|raises?|cuts?|launches?|completes?|signs?|agrees?|wins?)\b",
            title.lower(),
        )
    )
    # A cover-page-only excerpt frequently retains a few stray words after boilerplate removal.
    header_only = (
        sec_filing_shell
        or (substantive_chars < 120 and (filing_header_title or boilerplate_detected or generic_release_title))
        or bool(filing_header_title and substantive_chars < 220 and len(_tokenize(clean_text)) < 22)
    )
    if not clean_text.strip():
        header_only = True

    if header_only:
        structure = extract_event_structure(title, clean_text, summary=summary if not generic_summary else "", metadata=metadata, published_at=claim.get("published_at"))
        return {
            "substantive": False,
            "evidence_class": "header_or_boilerplate_only",
            "evidence_status_class": "header_or_boilerplate_only",
            "boilerplate_detected": True,
            "boilerplate_ratio": boilerplate_ratio,
            "substantive_chars": substantive_chars,
            "clean_text": clean_text,
            "supports_event_claim": False,
            "supports_publication_only": True,
            "specific_claim_detected": False,
            "claim_tokens": [],
            "missing_elements": structure["missing_elements"],
            "structured_event": structure,
        }

    # Check that the source content actually supports a specific claim rather than merely a filing/publication.
    title_tokens = _tokenize(re.sub(r"\b(?:8-k|6-k|10-q|10-k|20-f|40-f)\b", " ", title, flags=re.IGNORECASE))
    summary_tokens = _tokenize(secondary_text) if not generic_summary else set()
    claim_tokens = title_tokens | summary_tokens
    clean_tokens = _tokenize(clean_text)
    overlap = sorted(claim_tokens & clean_tokens)
    specific_claim = bool(overlap) and not (filing_header_title and not title_tokens)
    if filing_header_title and not summary_tokens:
        # A filing title alone identifies a routine filing, but a full 8-K/10-Q body with concrete
        # contractual or financial terms can still support a specific event claim.
        specific_claim = financial_figures
    supports_claim = (specific_claim and not boilerplate_detected) or (specific_claim and substantive_chars >= 200 and bool(overlap))
    if filing_header_title and not summary_tokens and financial_figures:
        supports_claim = True
    if boilerplate_detected and boilerplate_ratio > 0.85:
        supports_claim = False

    if filing_header_title and not supports_claim:
        structure = extract_event_structure(title, clean_text, summary=secondary_text if not generic_summary else "", metadata=metadata, published_at=claim.get("published_at"))
        return {
            "substantive": False,
            "evidence_class": "header_or_boilerplate_only",
            "evidence_status_class": "header_or_boilerplate_only",
            "boilerplate_detected": True,
            "boilerplate_ratio": boilerplate_ratio,
            "substantive_chars": substantive_chars,
            "clean_text": clean_text,
            "supports_event_claim": False,
            "supports_publication_only": True,
            "specific_claim_detected": False,
            "claim_tokens": sorted(claim_tokens)[:30],
            "missing_elements": structure["missing_elements"],
            "structured_event": structure,
        }

    structure = extract_event_structure(title, clean_text, summary=secondary_text if not generic_summary else "", metadata=metadata, published_at=claim.get("published_at"))
    evidence_class = "substantive_primary_text" if (accessible and not discovery_only) else "substantive_secondary_text"
    if source_family in {"official_regulator", "company_filing"} or source_id in {"sec_edgar", "federal_register"}:
        evidence_class = "substantive_primary_text"
    return {
        "substantive": True,
        "evidence_class": evidence_class,
        "evidence_status_class": "substantive_primary_text" if evidence_class == "substantive_primary_text" else "substantive_secondary_text",
        "boilerplate_detected": boilerplate_detected,
        "boilerplate_ratio": boilerplate_ratio,
        "substantive_chars": substantive_chars,
        "clean_text": clean_text,
        "supports_event_claim": bool(supports_claim),
        "supports_publication_only": bool(filing_header_title and not supports_claim),
        "specific_claim_detected": bool(specific_claim),
        "claim_tokens": sorted(claim_tokens)[:30],
        "token_overlap": overlap[:30],
        "missing_elements": structure["missing_elements"],
        "structured_event": structure,
    }


def claim_substance(claim: dict) -> dict:
    """Return stored full-text substance assessment for normalized claims.

    Registry claims retain only a short text_excerpt for display. Re-assessing that excerpt
    would turn a substantive 8-K body into a filing shell or vice versa, so normalized
    claims carry their full-text substance assessment forward.
    """
    claim = claim if isinstance(claim, dict) else {}
    has_stored = ("supports_event_claim" in claim or "substantive" in claim) and bool(claim.get("evidence_status_class"))
    if not has_stored:
        return assess_substantive_evidence(claim)
    stored = claim.get("substance") if isinstance(claim.get("substance"), dict) else {}
    structure = claim.get("structured_event") if isinstance(claim.get("structured_event"), dict) else {}
    clean_text = claim.get("text_excerpt") or claim.get("text") or claim.get("summary") or ""
    status_class = claim.get("evidence_status_class") or claim.get("evidence_class") or "unknown"
    return {
        "substantive": bool(claim.get("substantive")),
        "evidence_class": claim.get("evidence_class") or status_class,
        "evidence_status_class": status_class,
        "boilerplate_detected": bool(stored.get("boilerplate_detected")),
        "boilerplate_ratio": stored.get("boilerplate_ratio", 0.0),
        "substantive_chars": stored.get("substantive_chars", len(clean_text)),
        "clean_text": clean_text,
        "supports_event_claim": bool(claim.get("supports_event_claim")),
        "supports_publication_only": bool(stored.get("supports_publication_only")),
        "specific_claim_detected": bool(stored.get("specific_claim_detected")),
        "claim_tokens": [],
        "missing_elements": structure.get("missing_elements") or [],
        "structured_event": structure,
    }


def _as_of_date(value: object) -> date:
    parsed = _parse_date(value)
    if parsed:
        return parsed
    if isinstance(value, datetime):
        return value.astimezone(UTC).date()
    return datetime.now(UTC).date()


# Ordered event-kind rules: (kind, required flags, forbidden flags). Flag names are booleans
# computed in classify_event_kind; entry order is the precedence order of the original phases
# (statistical observations, claim types, politician trades, filing shells, discovery-only
# leads, publication-only, commentary, historical, regulatory stages, guidance/results,
# supply events, speculation, corporate announcements, substantive fallback).
_EVENT_KIND_RULES = (
    # 1. Statistical observations and commodity prices are facts about market conditions, not events.
    ("commodity_price_movement", ("statistical_commodity",), ()),
    ("economic_observation", ("statistical",), ()),
    # 2. Explicit opinion/speculation claim types take precedence when they are the source's nature.
    ("market_commentary", ("claim_commentary_type",), ()),
    ("speculation", ("claim_rumor_type",), ()),
    ("unverified_claim", ("claim_unverified_type",), ()),
    # 3. Individual politician/insider trade headlines are not company-specific economic events.
    ("unverified_claim", ("politician_trade_unsupported",), ()),
    # 4. Formal primary filing cover pages are publication events, not the substantive event inside.
    ("document_publication", ("header_shell", "header_form"), ()),
    ("unverified_claim", ("header_shell",), ()),
    # 5. Discovery-only/inaccessible items are leads: classified by clear headline wording
    #    only, never gaining substantive verification from an inaccessible body.
    ("unverified_claim", ("lead", "lead_politician"), ()),
    ("market_commentary", ("lead", "commentary_title_or_summary"), ()),
    ("market_commentary", ("lead", "historical_title"), ()),
    ("speculation", ("lead", "lead_speculation"), ()),
    ("regulatory_proposal", ("lead", "lead_proposal"), ()),
    ("effective_restriction", ("lead", "lead_final_rule", "title_effective"), ()),
    ("enacted_regulation", ("lead", "lead_final_rule"), ()),
    ("guidance_revision", ("lead", "lead_guidance_revision"), ()),
    ("reported_financial_result", ("lead", "lead_result"), ()),
    ("underlying_supply_demand_event", ("lead", "lead_supply"), ()),
    ("corporate_announcement", ("lead", "lead_corporate"), ()),
    ("material_economic_development", ("lead", "lead_distress_scope"), ()),
    ("document_publication", ("lead", "lead_filed"), ()),
    ("unverified_claim", ("lead",), ()),
    # Publication-only headers (no substantive body/summary), unless the headline itself
    # carries a corporate action, result, proposal or final rule.
    ("document_publication", ("publication_only",), ("publication_corporate_blocker",)),
    # 6. Commentary/opinion without a substantive official action.
    ("market_commentary", ("commentary_title_or_summary",), ("official_action",)),
    # 7. Historical discussion/recap without a new development.
    ("market_commentary", ("historical_title",), ()),
    ("market_commentary", ("recap_title",), ()),
    # 8. Regulatory stages distinguished by actual legal text and explicit metadata. The
    #    enacted entry covers both scope branches of the original final-rule check (the
    #    effective entry above it has already claimed due-and-not-easing rules).
    ("regulatory_proposal", ("proposed_metadata",), ()),
    ("regulatory_proposal", ("proposal_text",), ()),
    ("effective_restriction", ("final_scope_effective",), ()),
    ("enacted_regulation", ("final_rule_text",), ()),
    # 9. Corporate financial results, guidance revisions and new guidance are distinct.
    #    Statistical/energy outlooks and government policy notices are not company guidance.
    ("guidance_revision", ("guidance_guard", "guidance_revision_headline"), ()),
    ("reported_financial_result", ("guidance_guard", "result_detected"), ("guidance_issuance_title",)),
    ("guidance_revision", ("guidance_guard", "guidance_condition", "guidance_revision_combined"), ()),
    ("guidance_issuance", ("guidance_guard", "guidance_condition"), ()),
    ("guidance_issuance", ("guidance_guard", "guidance_issuance_text"), ()),
    # 10. Underlying supply/demand event versus a price/observation.
    ("underlying_supply_demand_event", ("supply_event",), ()),
    # 11. Speculation/rumour patterns when no established official action is present.
    ("speculation", ("title_speculation",), ()),
    ("speculation", ("summary_speculation",), ()),
    # 12. Corporate announcements and disclosed policy impacts.
    ("corporate_announcement", ("corporate_detected",), ()),
    ("effective_restriction", ("distress_scope", "distress_established", "effective_on_due"), ()),
    ("enacted_regulation", ("distress_scope", "distress_established"), ()),
    ("material_economic_development", ("distress_scope",), ()),
    # Substantive verified developments, then announced/reported headlines, then unverified.
    ("material_economic_development", ("subst_supports", "scope_detected"), ()),
    ("material_economic_development", ("subst_supports", "official_family"), ()),
    ("corporate_announcement", ("subst_supports",), ()),
    ("corporate_announcement", ("announce_title", "accessible"), ()),
    ("unverified_claim", ("announce_title",), ("accessible",)),
    ("unverified_claim", (), ()),
)


def _event_kind_from_flags(flags: dict) -> str:
    """Return the kind of the first rule whose required flags hold and forbidden ones do not."""
    for kind, required, forbidden in _EVENT_KIND_RULES:
        if all(flags[name] for name in required) and not any(flags[name] for name in forbidden):
            return kind
    return "unverified_claim"


def classify_event_kind(
    claim: dict,
    *,
    as_of: str | date | datetime | None = None,
    substance: dict | None = None,
) -> str:
    """Classify the *nature* of a claim into an explicit event ontology.

    Classification never relies on keywords inside cover-page boilerplate: only the cleaned
    substantive text and explicit structured metadata contribute.
    """
    claim = claim if isinstance(claim, dict) else {}
    substance = substance or assess_substantive_evidence(claim)
    metadata = claim.get("metadata") if isinstance(claim.get("metadata"), dict) else {}
    title = _normalize(claim.get("title") or claim.get("original_title") or "")
    summary = _normalize(claim.get("summary") or "")
    raw = _normalize(claim.get("text") or claim.get("text_excerpt") or "")
    clean = substance.get("clean_text") or ""
    combined = _normalize(" ".join((title, summary if not str(summary).lower().startswith("form ") else "", clean, raw)))
    lowered = combined.lower()
    clean_lower = (clean or "").lower()
    title_lower = title.lower()
    source_id = str(claim.get("source_id") or "")
    source_family = str(claim.get("source_family") or "")
    claim_type = str(claim.get("claim_type") or "").lower()
    discovery_only = bool(claim.get("discovery_only"))
    accessible = bool(claim.get("accessible"))
    as_of_day = _as_of_date(as_of)
    text_for_events = clean_lower if clean else lowered

    # Named boolean conditions for _EVENT_KIND_RULES. Computing every predicate up front is
    # behaviour-neutral (all are pure regex/metadata checks); the table preserves the
    # original phase precedence.
    statistical = substance.get("evidence_class") == "statistical_observation" or _is_statistical_observation(claim)
    clear_confirmation = bool(re.search(r"\b(?:confirms?|confirmed|announces?|announced|signs?|signed|wins?|won)\b", title_lower))
    fr_type = str(metadata.get("type") or "").lower()
    lifecycle_stage = str(metadata.get("lifecycle_stage") or "").lower()
    effective_on = _parse_date(metadata.get("effective_on")) or _parse_date(metadata.get("effective_date"))
    if effective_on is None:
        effective_match = _EFFECTIVE_DATE_RE.search(text_for_events)
        if effective_match:
            effective_on = _parse_date(effective_match.group(1))
    easing_rule = bool(
        re.search(
            r"\b(?:eases?|relaxes?|removes?|lifts?|terminates?|eliminates?|exempts?)\b.{0,100}"
            r"\b(?:export controls?|restrictions?|sanctions?|license requirements?|country group)\b",
            f"{title_lower} {text_for_events[:2000]}",
            re.IGNORECASE,
        )
    )
    final_signal = fr_type in {"rule", "final rule"} or lifecycle_stage == "enacted" or bool(_FINAL_RULE_RE.search(combined))
    has_rule_text = bool(clean_lower) or bool(_FINAL_RULE_RE.search(combined))
    eia_mechanism = source_id == "eia" and bool(
        re.search(r"\b(?:production shut[- ]?ins?|supply (?:disruption|shortage|cut)|attacks? on (?:oil|energy) infrastructure|constrained flows?|blockade|outage)\b", text_for_events)
    )
    summary_nonform = summary if not summary.lower().startswith("form ") else ""
    guidance_revision_combined = bool(_GUIDANCE_REVISION_RE.search(combined))
    guidance_condition = bool(_GUIDANCE_ISSUANCE_RE.search(title)) or (
        bool(re.search(r"\b(?:guidance|outlook)\b", title_lower)) and guidance_revision_combined
    )
    lead_distress_scope = bool(_CORPORATE_DISTRESS_OR_POLICY_RE.search(title)) and bool(_REGULATORY_SCOPE_RE.search(combined))
    flags = {
        "statistical": statistical,
        "statistical_commodity": statistical and bool(_COMMODITY_RE.search(combined)),
        "claim_commentary_type": claim_type in {"analysis", "opinion", "market_commentary", "commentary", "price_target"},
        "claim_rumor_type": claim_type in {"rumor", "rumoured", "speculation", "unconfirmed_report"}
        and (not clear_confirmation or bool(_SPECULATION_RE.search(title_lower))),
        "claim_unverified_type": claim_type in {"unverified_claim", "social_media_claim", "anonymous_claim"},
        "politician_trade_unsupported": bool(_POLITICIAN_TRADE_RE.search(title)) and not bool(substance.get("supports_event_claim")),
        "header_shell": not substance.get("substantive") and substance.get("evidence_status_class") == "header_or_boilerplate_only",
        "header_form": bool(
            re.search(r"\b(?:8-K|6-K|10-Q|10-K|20-F|40-F)\b", title, re.IGNORECASE) or metadata.get("form") or "primary document excerpt" in title_lower
        ),
        "lead": discovery_only or not accessible,
        "lead_politician": bool(_POLITICIAN_TRADE_RE.search(title)),
        "commentary_title_or_summary": bool(_COMMENTARY_RE.search(title) or _COMMENTARY_RE.search(summary)),
        "historical_title": bool(_HISTORICAL_REFERENCE_RE.search(title)) and not bool(_ESTABLISHED_RE.search(title)),
        "lead_speculation": bool(_SPECULATION_RE.search(title_lower)) and not bool(_ESTABLISHED_RE.search(title_lower)),
        "lead_proposal": bool(_PROPOSAL_RE.search(title)),
        "lead_final_rule": bool(_FINAL_RULE_RE.search(title)),
        "title_effective": bool(re.search(r"\b(?:effective|takes? effect|in force)\b", title_lower)),
        "lead_guidance_revision": bool(_GUIDANCE_REVISION_RE.search(title)),
        "lead_result": bool(_RESULT_RE.search(title)),
        "lead_supply": bool(_SUPPLY_DEMAND_EVENT_RE.search(title_lower)),
        "lead_corporate": bool(_CORPORATE_RE.search(title)),
        "lead_distress_scope": lead_distress_scope,
        "lead_filed": bool(re.search(r"\b(?:8-K|6-K|10-Q|10-K|20-F|40-F)\b|\bfiled\b", title_lower)),
        "publication_only": bool(substance.get("supports_publication_only")) and not bool(substance.get("supports_event_claim")),
        "publication_corporate_blocker": bool(
            _CORPORATE_RE.search(title) or _RESULT_RE.search(title) or _PROPOSAL_RE.search(title) or _FINAL_RULE_RE.search(title)
        ),
        "official_action": bool(
            _FINAL_RULE_RE.search(text_for_events)
            or re.search(r"\b(?:adopted|issued final rule|signed an executive order|announced final)\b", text_for_events)
        ),
        "recap_title": bool(re.search(r"\b(?:recap|years? ago|one year later|what happened when|recalling)\b", title_lower)),
        "proposed_metadata": (fr_type == "proposed rule" or lifecycle_stage == "proposed")
        and (bool(substance.get("substantive")) or accessible),
        "proposal_text": (bool(_PROPOSAL_RE.search(title)) or bool(_PROPOSAL_RE.search(substance.get("clean_text") or "")))
        and not (bool(_FINAL_RULE_RE.search(text_for_events)) or fr_type in {"rule", "final rule"} or lifecycle_stage == "enacted"),
        "final_scope_effective": final_signal
        and has_rule_text
        and bool(_REGULATORY_SCOPE_RE.search(combined))
        and effective_on is not None
        and effective_on <= as_of_day
        and not easing_rule,
        "final_rule_text": final_signal and has_rule_text,
        "guidance_guard": source_id not in {"eia", "fred"} and source_family not in {"official_government", "monetary_macro", "commodities_energy"},
        "guidance_revision_headline": bool(_GUIDANCE_REVISION_RE.search(title) or _GUIDANCE_REVISION_RE.search(summary_nonform)),
        "result_detected": bool(
            _RESULT_RE.search(title) or _RESULT_RE.search(substance.get("clean_text") or "") or _RESULT_RE.search(summary_nonform)
        ),
        "guidance_issuance_title": bool(_GUIDANCE_ISSUANCE_RE.search(title)),
        "guidance_revision_combined": guidance_revision_combined,
        "guidance_condition": guidance_condition,
        "guidance_issuance_text": bool(re.search(r"\b(?:issues?|provides?|sets?|introduces?)\b.{0,30}\b(?:guidance|outlook)\b", text_for_events)),
        "supply_event": bool(_SUPPLY_DEMAND_EVENT_RE.search(text_for_events))
        and bool(substance.get("substantive") or source_id in {"eia", "federal_register"})
        and (
            eia_mechanism
            or not bool(_COMMODITY_RE.search(title))
            or bool(re.search(r"\b(?:cut|shutdown|outage|attack|ban|sanction|embargo|disruption|shortage|increase|decision|agreement)\b", title_lower))
        ),
        "title_speculation": bool(_SPECULATION_RE.search(title))
        and not bool(re.search(r"\b(?:final rule|announces|reported|agreed|imposed|effective)\b", title_lower)),
        "summary_speculation": bool(_SPECULATION_RE.search(summary))
        and not bool(_ESTABLISHED_RE.search(text_for_events))
        and not bool(_CORPORATE_RE.search(title)),
        "corporate_detected": bool(_CORPORATE_RE.search(title) or _CORPORATE_RE.search((substance.get("clean_text") or "")[:600])),
        "distress_scope": lead_distress_scope,
        "distress_established": bool(substance.get("substantive")) and bool(_ESTABLISHED_RE.search(text_for_events)),
        "effective_on_due": effective_on is not None and effective_on <= as_of_day,
        "subst_supports": bool(substance.get("substantive")) and bool(substance.get("supports_event_claim")),
        "scope_detected": bool(_REGULATORY_SCOPE_RE.search(combined)),
        "official_family": source_family in {"official_regulator", "official_corporate", "company_filing"},
        "announce_title": bool(re.search(r"\b(?:announces?|announced|reports?|reported)\b", title_lower)),
        "accessible": accessible,
    }
    return _event_kind_from_flags(flags)










def compose_substantive_excerpt(text: object, *, max_chars: int = 12000) -> dict:
    """Return substantive extracted sections from a raw document, stripping boilerplate."""
    stripped = strip_document_boilerplate(text)
    segments = stripped["substantive_segments"]
    excerpt_parts: list[str] = []
    used = 0
    for segment in segments:
        words = re.findall(r"[A-Za-z]{2,}", segment)
        if len(segment) < 40 and not excerpt_parts:
            continue
        if len(words) < 5:
            continue
        if re.search(r'(?:\bfunction\s*\(|=>|\.fn\.|window\.|gtag\(|\{\s*"service"|dataLayer|Incapsula incident|Skip to (?:main|sub))', segment, re.IGNORECASE):
            continue
        remaining = max_chars - used
        if remaining <= 0:
            break
        chunk = segment[:remaining]
        excerpt_parts.append(chunk)
        used += len(chunk) + 1
    excerpt = "\n".join(excerpt_parts)
    return {
        "excerpt": excerpt[:max_chars],
        "substantive": stripped["substantive_chars"] >= 120 and len(excerpt) >= 100,
        "substantive_chars": stripped["substantive_chars"],
        "boilerplate_ratio": stripped["boilerplate_ratio"],
        "sections": excerpt_parts[:200],
        "effective_dates": sorted({match.group(0) for pattern in (_DATE_PATTERNS[0], _DATE_PATTERNS[1], _DATE_PATTERNS[2]) for match in pattern.finditer(stripped["clean_text"])}),
    }


def assess_financial_materiality(
    event: dict,
    company_context: dict,
    *,
    verification: dict | None = None,
    geopolitical: dict | None = None,
    evidence: dict | None = None,
) -> dict:
    """Assess financial materiality on explicit dimensions and required elements.

    Topical relevance is not financial materiality. A headline, analyst view, filing cover page,
    politician trade or commodity price observation cannot become material by keyword overlap alone.
    """
    event = event if isinstance(event, dict) else {}
    context = company_context if isinstance(company_context, dict) else {}
    metadata = event.get("metadata") if isinstance(event.get("metadata"), dict) else {}
    title = str(event.get("title") or "")
    summary = str(event.get("summary") or "")
    claims = event.get("claims") if isinstance(event.get("claims"), list) else []
    claim_for_kind = {
        "title": title,
        "summary": summary,
        "text": event.get("raw_text") or event.get("text") or "",
        "source_id": event.get("source_id") or (claims[0].get("source_id") if claims else ""),
        "source_family": event.get("source_family") or (claims[0].get("source_family") if claims else ""),
        "accessible": event.get("accessible", True if event.get("claims") is None else bool(claim_for_event_text(event))),
        "discovery_only": event.get("discovery_only", False),
        "metadata": metadata,
        "claim_type": event.get("claim_type") or (claims[0].get("claim_type") if claims else ""),
        "published_at": event.get("published_at") or event.get("first_known_at"),
    }
    substance = evidence or assess_substantive_evidence(claim_for_kind)
    event_kind = str(event.get("event_kind") or classify_event_kind(claim_for_kind, substance=substance))
    verification = verification if isinstance(verification, dict) else {}
    verification_status = str(verification.get("verification_status") or ("verified_primary" if substance.get("supports_event_claim") else "unverified"))
    status_verified = verification_status in {"verified_primary", "verified_primary_and_corroborated", "corroborated_independent_reporting"}
    if not status_verified and verification.get("claim_count", 0) == 0 and substance.get("substantive") and substance.get("supports_event_claim"):
        # Component-level events may be supplied directly (without a registry claim); their own
        # substantive text is assessed above, so they are not discarded as discovery-only.
        status_verified = True
    geopolitical = geopolitical if isinstance(geopolitical, dict) else {}
    applicability_status = str(geopolitical.get("applicability_status") or "")

    context_text = " ".join(
        str(part)
        for part in (
            context.get("name"),
            context.get("industry"),
            context.get("description"),
            context.get("segments"),
            context.get("products"),
            context.get("services"),
            context.get("customers"),
            context.get("commodities"),
            context.get("geography_sales"),
            context.get("geography_production"),
            context.get("dependencies_summary"),
        )
    ).lower()
    evidence_text = str((evidence or {}).get("clean_text") or "")[:3000]
    event_text = f"{title} {summary} {event.get('raw_text') or ''} {evidence_text}".lower()
    direct_company_mention = bool(
        company_name_matches_text(context, event_text)
        or any(str(entity).lower() == str(context.get("company_id") or "").lower() for entity in (event.get("entities") or []))
        or any(str(entity).lower() in str(context.get("name") or "").lower() for entity in (event.get("entities") or []) if entity)
    )
    context_tokens = _tokenize(context_text)
    event_tokens = _tokenize(event_text)
    # Only distinctive alphabetic tokens count toward topical relevance. Numeric fragments
    # (years, amounts) and generic words shared with a company description are not evidence
    # of an affected business and must not create materiality.
    company_name_tokens = _tokenize(str(context.get("name") or ""))
    overlap = sorted(_distinctive_tokens(context_tokens & event_tokens) - company_name_tokens)
    direct_mention = direct_company_mention or bool(event.get("direct_company_mention"))
    commodity_tokens = _tokenize(" ".join(context.get("commodities") or []))
    commodity_overlap = sorted(commodity_tokens & event_tokens)
    factor_tokens = {"brent", "crude", "fuel", "oil", "gas", "gold", "copper", "steel", "lithium", "cobalt", "wheat", "aluminium", "aluminum"}
    dependency_match = (
        bool(event.get("matched_dependencies"))
        or bool(geopolitical.get("dependency_matches"))
        or bool(commodity_overlap)
        or (
            any(token in context_tokens and token in event_tokens for token in factor_tokens)
            and any(token in context_text for token in ("fuel", "refinery", "upstream", "energy", "airline", "aircraft", "oil", "dependency", "supplier"))
        )
    )
    product_applicability = bool(geopolitical.get("distinctions", {}).get("direct_legal_applicability"))
    supply_chain = applicability_status == "supply_chain_exposure" or bool(geopolitical.get("distinctions", {}).get("supply_chain_exposure"))
    indirect_customer = applicability_status == "indirect_customer_exposure"
    geographic_relevance = applicability_status in {
        "geographic_exposure_without_direct_scope_match",
        "geographic_exposure_only",
        "direct_scope_match_geographic_exposure",
        "direct_scope_match_no_geographic_exposure",
    }

    topical_relevance = bool(direct_mention or overlap or dependency_match or product_applicability or geographic_relevance or indirect_customer)
    company_relevance = bool(direct_mention or dependency_match or product_applicability or indirect_customer or supply_chain)
    legal_applicability: bool | None
    if applicability_status in {"direct_legal_scope_match", "direct_legal_applicability_likely"}:
        legal_applicability = True
    elif applicability_status in {"geographic_exposure_without_direct_scope_match", "geographic_exposure_only", "no_supported_applicability", "indirect_customer_exposure", "supply_chain_exposure"}:
        legal_applicability = False
    elif applicability_status in {"unresolved_applicability", ""}:
        legal_applicability = None
    else:
        legal_applicability = False
    economic_applicability = bool(dependency_match or product_applicability or supply_chain or (direct_mention and topical_relevance) or (indirect_customer and topical_relevance))
    mechanism = event.get("economic_mechanism") or event.get("mechanism") or metadata.get("mechanism")
    if not mechanism:
        category = str(event.get("event_category") or "")
        mechanism_map = {
            "export_control": "restriction on products, customers or geography can reduce revenue or raise compliance cost",
            "sanctions": "restricted counterparties or payment channels can reduce revenue or disrupt cash conversion",
            "tariff": "tariffs can raise input cost or reduce demand depending on pass-through",
            "supply_disruption": "reduced supply availability can raise input cost or lower volumes",
            "commodity_supply_or_demand_change": "supply or demand shift can change prices, margins and volumes",
            "interest_rate_decision": "interest-rate changes can affect financing cost, discount rates and demand",
            "guidance_change": "updated management expectations change near-term earnings and cash flow expectations",
            "earnings_revision": "updated financial expectations change earnings and cash flow",
            "mergers_acquisitions": "acquisition changes scale, capital structure and future cash flows",
            "regulatory_change": "new regulation can change operating cost, revenue or capital requirements",
            "litigation": "litigation can create cash costs, restrictions or contingent liabilities",
            "management_change": "leadership changes can alter execution and capital allocation",
        }
        mechanism = mechanism_map.get(category)
    if not mechanism:
        kind_fallback = {
            "corporate_announcement": "announced contract, order or corporate action can change future revenue, cost or capital allocation over its stated terms",
            "material_economic_development": "a substantive economic or policy development can change demand, supply, costs or regulation in the affected market",
            "enacted_regulation": "enacted regulation can change operating requirements, compliance cost or permitted activity",
            "effective_restriction": "an effective legal restriction can change permitted sales, licensing requirements or compliance cost",
            "underlying_supply_demand_event": "a physical or policy supply/demand event can change commodity availability, prices and margins",
            "reported_financial_result": "reported financial results update near-term earnings and cash-flow expectations",
            "guidance_issuance": "new management guidance updates expected revenue, margins and cash flow",
            "guidance_revision": "revised management guidance updates expected revenue, margins and cash flow",
            "regulatory_proposal": "a proposal could change future regulation if formally adopted",
        }
        mechanism = kind_fallback.get(event_kind)
    timing = event.get("effective_date") or event.get("announcement_date") or event.get("published_at") or event.get("first_known_at") or metadata.get("effective_on")
    if not timing and event_kind in {"effective_restriction", "material_economic_development", "underlying_supply_demand_event"}:
        timing = "unspecified_present_condition"
    scope = event.get("affected_scope") or event.get("exposure_scope") or metadata.get("scope")
    magnitude_rationale = event.get("magnitude_rationale") or metadata.get("magnitude_rationale")
    if not magnitude_rationale:
        if dependency_match:
            magnitude_rationale = "a verified company dependency or disclosed sensitivity links the factor to financial statements"
        elif direct_mention and topical_relevance:
            magnitude_rationale = "the event names the company and overlaps its business/geography, so an economic consequence is plausible but the affected scope is unresolved"
        elif product_applicability or indirect_customer:
            magnitude_rationale = "the event overlaps a product line, customer or supply-chain dependency, so magnitude depends on affected revenue share"
    counterarguments = []
    if event_kind in {"regulatory_proposal", "enacted_regulation"} and not legal_applicability:
        counterarguments.append("legal applicability to specific products/customers is not established")
    if event_kind == "guidance_revision" and re.search(r"\b(?:one-time|non-recurring|temporary)\b", summary.lower()):
        counterarguments.append("management describes part of the change as temporary or non-recurring")
    if event.get("already_reflected") or event.get("priced_in"):
        counterarguments.append("effect may already be reflected in current expectations or baseline financials")
    if geographic_relevance and not product_applicability and not direct_mention:
        counterarguments.append("geographic footprint alone is not direct legal applicability")

    required_elements = {
        "substantive_event_or_verified_development": bool(
            event_kind not in NON_EVENT_KINDS and (status_verified or substance.get("supports_event_claim") or event_kind in {"material_economic_development", "effective_restriction"})
        ),
        "specific_affected_business_or_dependency": bool(company_relevance and (dependency_match or product_applicability or indirect_customer or direct_mention)),
        "causal_mechanism": bool(mechanism),
        "exposure_scope_or_explicit_unknown": bool(scope) or bool(event.get("exposure_scope") == "unknown" or (company_relevance and not scope)),
        "timing": bool(timing),
        "reason_magnitude_could_matter": bool(magnitude_rationale),
        "supporting_evidence": bool(substance.get("substantive") and (evidence.get("supports_event_claim") if evidence else True)),
        "counterarguments_or_mitigating_factors": "not_required_for_materiality_but_recorded",
    }

    if event_kind in NON_EVENT_KINDS:
        classification = "background_or_commentary"
        if event_kind in {"economic_observation", "commodity_price_movement"}:
            classification = "background_or_commentary"
            if dependency_match or context.get("commodities"):
                classification = "relevant_but_immaterial"
        elif event_kind == "document_publication":
            classification = "irrelevant" if not topical_relevance else "background_or_commentary"
    elif event_kind in LEAD_ONLY_KINDS:
        classification = "potential_important_lead" if (topical_relevance and (direct_mention or geographic_relevance or product_applicability)) else "background_or_commentary"
    elif not substance.get("substantive") or not status_verified:
        classification = "potential_important_lead" if (topical_relevance and (direct_mention or product_applicability or dependency_match)) else "background_or_commentary"
    elif not company_relevance or not economic_applicability:
        classification = "relevant_but_immaterial" if topical_relevance else "irrelevant"
    elif not mechanism or not timing or (legal_applicability is False and not (dependency_match or indirect_customer or supply_chain or direct_mention)):
        classification = "relevant_but_immaterial"
    else:
        explicit_magnitude = bool(
            re.search(
                r"(?:\$|\u20ac|\u00a3)\s?\d|\b\d[\d,]*(?:\.\d+)?\s?(?:%|percent|billion|million|bn|m|tonnes?|units?|rounds?|vessels?|aircraft|shares)\b|"
                r"\b(?:one|two|three|four|five|six|seven|eight|nine|ten|\d+(?:\.\d+)?)\s+(?:billion|million|trillion)\b",
                event_text,
                re.IGNORECASE,
            )
        )
        debt_refinancing_neutral = bool(
            event_kind == "corporate_announcement"
            and (category == "debt_refinancing" or re.search(r"\brefinanc", event_text, re.IGNORECASE))
            and re.search(r"\b(?:repay|repayment|redeem|refinanc|notes due|loan)\b", event_text, re.IGNORECASE)
            and not re.search(r"\b(?:acquisition|expansion|capex|capital expenditure|new investment|growth investment|dividend)\b", event_text, re.IGNORECASE)
        )
        if debt_refinancing_neutral:
            classification = "relevant_but_immaterial"
            magnitude_rationale = magnitude_rationale or "financing terms extend/replace existing debt without an established incremental earnings or cash-flow effect"
        elif event_kind == "corporate_announcement" and not dependency_match and not explicit_magnitude:
            classification = "potential_important_lead" if topical_relevance else "relevant_but_immaterial"
            magnitude_rationale = magnitude_rationale or "no contract value, quantity, financial magnitude or verified dependency is disclosed"
        else:
            classification = "verified_material_event"

    missing_for_materiality = [
        key
        for key in (
            "substantive_event_or_verified_development",
            "specific_affected_business_or_dependency",
            "causal_mechanism",
            "exposure_scope_or_explicit_unknown",
            "timing",
            "reason_magnitude_could_matter",
            "supporting_evidence",
        )
        if not required_elements.get(key)
    ]
    if classification == "verified_material_event" and missing_for_materiality:
        classification = "potential_important_lead"

    urgency = "routine"
    if event_kind in {"effective_restriction", "guidance_revision", "reported_financial_result"}:
        urgency = "timely"
    if event_kind == "underlying_supply_demand_event" and re.search(r"\b(?:today|immediate|breaking|emergency)\b", event_text):
        urgency = "immediate"

    affected_phrases = _affected_business_phrases(event, context, geopolitical, event_tokens=event_tokens, event_text=event_text)

    return {
        "schema": "m7_5_4b_1_financial_materiality_v1",
        "event_kind": event_kind,
        "event_kind_label": EVENT_KIND_LABELS.get(event_kind, event_kind),
        "classification": classification,
        "dimensions": {
            "topical_relevance": topical_relevance,
            "company_relevance": company_relevance,
            "legal_applicability": legal_applicability,
            "economic_applicability": economic_applicability,
            "financial_materiality": classification == "verified_material_event",
            "investment_thesis_materiality": classification == "verified_material_event" and bool(context.get("thesis_conditions")),
            "urgency": urgency,
        },
        "required_elements": required_elements,
        "missing_for_materiality": missing_for_materiality,
        "affected_business_or_dependency": affected_phrases,
        "affected_business_or_dependency_basis": "structured_phrase_match" if affected_phrases else "unresolved_no_structured_phrase_match",
        "mechanism": mechanism,
        "exposure_scope": scope or ("unknown" if company_relevance else None),
        "timing": timing,
        "magnitude_rationale": magnitude_rationale,
        "counterarguments_or_mitigating_factors": counterarguments or ["counterarguments require case-specific evidence review"],
        "evidence_basis": substance.get("evidence_status_class"),
        "verification_status": verification_status,
        "keyword_only_match_is_not_materiality": True,
        "unverified_leads_kept_separate": not status_verified,
        "explanation": _materiality_explanation(classification, event_kind, missing_for_materiality),
    }


_LEGAL_NAME_SUFFIX_RE = re.compile(
    r"\b(?:incorporated|inc|corp(?:oration)?|co|company|limited|ltd|plc|ag|nv|n\.v\.|sa|s\.a\.|se|spa|s\.p\.a\.|holdings?|group)\b\.?",
    re.IGNORECASE,
)


def _normalized_company_name(name: str) -> str:
    text = re.sub(r"[^a-z0-9 ]+", " ", str(name or "").lower())
    text = _LEGAL_NAME_SUFFIX_RE.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip()


def company_name_matches_text(company: dict, text: str) -> bool:
    """Match company name, a legal-suffix-stripped stem, or ticker against text.

    Exact full-name matching misses normal headlines such as "Adobe reports..." for
    "Adobe Inc." or "Rheinmetall wins..." for "Rheinmetall AG".
    """
    lowered = str(text or "").lower()
    if not lowered:
        return False
    company = company if isinstance(company, dict) else {}
    candidates = [company.get("name"), company.get("company_id"), *(company.get("tickers") or [])]
    for candidate in candidates:
        if not candidate:
            continue
        raw = str(candidate).strip().lower()
        if len(raw) > 3 and raw in lowered:
            return True
        stem = _normalized_company_name(raw)
        if len(stem) > 3 and stem in lowered:
            return True
        if raw.isupper() and len(raw) >= 2 and re.search(rf"\b{re.escape(raw)}\b", str(text or "")):
            return True
    return False


def claim_for_event_text(event: dict) -> str:
    """Return any text carried directly on an event or its first claim."""
    if not isinstance(event, dict):
        return ""
    if event.get("raw_text") or event.get("text"):
        return str(event.get("raw_text") or event.get("text"))
    for claim in event.get("claims") or []:
        if isinstance(claim, dict) and (claim.get("text_excerpt") or claim.get("text")):
            return str(claim.get("text_excerpt") or claim.get("text"))
    return ""


def _materiality_explanation(classification: str, event_kind: str, missing: list[str]) -> str:
    if classification == "verified_material_event":
        return f"Substantive {EVENT_KIND_LABELS.get(event_kind, event_kind)} with company-specific mechanism, known timing and magnitude rationale."
    if classification == "potential_important_lead":
        return f"{EVENT_KIND_LABELS.get(event_kind, event_kind)} is a lead requiring verification/scope; missing: {', '.join(missing) or 'company-specific evidence'}."
    if classification == "relevant_but_immaterial":
        return f"Relevant to the company but not established as financially material ({EVENT_KIND_LABELS.get(event_kind, event_kind)})."
    if classification == "background_or_commentary":
        return f"{EVENT_KIND_LABELS.get(event_kind, event_kind)} is background/commentary, not a verified company event."
    return "No supported relevance to this company."
