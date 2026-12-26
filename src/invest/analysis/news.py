"""Independent news acquisition and evidence-quality assessment (Milestone 7.2G R9 §H).

News is treated as a **discovery and qualitative** channel only. Every assessed event carries
``numeric_use_allowed = False``: headline snippets, wire copies and even verified articles are not
primary financial evidence. Quantitative claims must be sourced from filings, earnings releases or
statistical series elsewhere in the pipeline.

The module is deterministic and offline-testable. It never performs network I/O itself; verification
fetches go through an injected executor (the existing ``ResearchExecutor`` in production, a fake in
tests) so a denied/unavailable fetch can never bypass the evidence-quality rules.

Public API
----------
``assess_news_evidence(*, items, identity, as_of)``
    Normalise news records, drop boilerplate/cover fragments, match the issuer with collision
    safeguards, group items into events only when entity + subject + timing agree, classify source
    tiers, deduplicate syndicated reporting and return deterministic event verdicts.
``acquire_news_verification(*, event, executor, catalog, as_of, remaining_budget)``
    Best-effort bounded fetch of accessible original reporting for one assessed event. Denied or
    unavailable fetches leave the verdict unverified; an accessible independent source can upgrade a
    ``single_source``/``discovery_only`` event to corroborated/verified.

Verdicts
--------
``verified_event``
    Accessible attributable source(s) plus either independent corroboration or an authoritative
    primary source (company IR / regulator / official). Still not quantitative evidence.
``single_source``
    Exactly one accessible attributable independent source (tier1/unknown), no corroboration yet.
``discovery_only``
    Only RSS/snippet/discovery records; nothing accessible and attributable was fetched.
``conflicting``
    Accessible/dated sources materially disagree (explicit conflict marker, denial polarity or
    contradictory percentage values for the same grouped event).
``irrelevant``
    Boilerplate/cover text or a different issuer (including collision-guarded ambiguous tokens).
``stale``
    Published after ``as_of``: excluded from point-in-time evidence (never treated as current).
``unknown``
    Issuer-matched but freshness cannot be established (undated/unparsable publication date).
"""

from __future__ import annotations

import copy
import hashlib
import re
import urllib.parse
from datetime import UTC, date, datetime
from email.utils import parsedate_to_datetime

from ..data.http import OfflineViolation
from ..errors import ValidationError
from .classification import is_boilerplate_or_cover

NEWS_VERDICTS = ("verified_event", "single_source", "discovery_only", "conflicting", "irrelevant", "stale", "unknown")
VERDICT_SUMMARY_KEYS = {
    "verified_event": "verified",
    "single_source": "single_source",
    "discovery_only": "discovery_only",
    "conflicting": "conflicting",
    "irrelevant": "irrelevant",
    "stale": "stale",
    "unknown": "unknown",
}
SOURCE_TIERS = ("primary", "tier1", "discovery", "unknown")

_NUMERIC_LIMITATION = "numeric_use_allowed=false: news is discovery/qualitative evidence only; quantitative claims require primary financial evidence (filings, releases or statistical series)"
_GLOBAL_LIMITATIONS = [
    _NUMERIC_LIMITATION,
    "news verification is limited to accessible, attributable, point-in-time sources; unverified snippets are never promoted to facts",
    "source independence excludes repeated publishers and syndicated copies of the same wire text",
]

_ACCESSIBLE_KINDS = {
    "article",
    "news_article",
    "verified_article",
    "press_release",
    "filing_excerpt",
    "earnings_release_excerpt",
    "sec_filing",
}
_CONFLICT_STANCES = {"denies", "denied", "disputes", "disputed", "rejects", "rejected", "refutes", "refuted", "contradicts", "contradicted", "conflicting"}

_STOPWORDS = {
    "a",
    "about",
    "after",
    "all",
    "an",
    "and",
    "announces",
    "announced",
    "are",
    "as",
    "at",
    "be",
    "been",
    "before",
    "but",
    "by",
    "can",
    "could",
    "for",
    "from",
    "has",
    "have",
    "in",
    "into",
    "is",
    "its",
    "it",
    "new",
    "of",
    "on",
    "or",
    "over",
    "said",
    "says",
    "that",
    "the",
    "their",
    "this",
    "to",
    "up",
    "was",
    "were",
    "will",
    "with",
    "would",
}
_GENERIC_NAME_TOKENS = {
    "and",
    "ag",
    "bhd",
    "class",
    "co",
    "common",
    "company",
    "corp",
    "corporation",
    "for",
    "group",
    "gmbh",
    "holding",
    "holdings",
    "inc",
    "incorporated",
    "limited",
    "llc",
    "ltd",
    "nv",
    "of",
    "plc",
    "sa",
    "se",
    "shares",
    "spa",
    "stock",
    "the",
}
# Single-token names that collide with everyday English words. A lone occurrence needs a
# financial/corporate context token before it counts as an issuer match. Stored as a generic
# whitespace word-list (these are common dictionary words, not issuer-specific business logic).
_AMBIGUOUS_ENTITY_TOKENS = frozenset(
    """
    alpha american apple beta block circle cloud crown delta diamond earth fire first ford gap
    general global guard horizon international iron legend match meta national oil pioneer planet
    prime pulse shell square standard star steel summit sun target united unity victory visa water wind
    """.split()  # noqa: SIM905 - generic English-word collision dictionary, not ticker literals
)

_FINANCIAL_CONTEXT_RE = re.compile(
    r"\b(?:stock|stocks|shares?|shareholders?|investors?|nasdaq|nyse|amex|lse|tse|hkex|earnings|revenue|profit|company|corp|inc|ltd|plc|ticker|equity|market|valuation|merger|acquisition)\b",
    re.IGNORECASE,
)
_DENIAL_RE = re.compile(
    r"\b(?:denies|denied|deny|rejects|rejected|refutes|refuted|disputes|disputed|dismisses|dismissed|contradicts|contradicted|false report|not true)\b",
    re.IGNORECASE,
)
_PERCENT_RE = re.compile(r"\b\d{1,3}(?:\.\d+)?\s*%")
_MATERIAL_EVENT_RE = re.compile(
    r"\b(?:acqui(?:re|res|red|sition)|mergers?|merge[sd]?|takeover|divest\w*|guidance|outlook|forecast\w*|earnings|results|revenue|profit\w*|loss(?:es)?|"
    r"contract\w*|award\w*|partnership\w*|agreement\w*|layoff\w*|job cuts?|restructur\w*|recall\w*|investigat\w*|lawsuit\w*|litigation|settlement\w*|"
    r"fine[sd]?|penalt\w*|regulat\w*|approval|tariffs?|export controls?|sanction\w*|bankrupt\w*|insolven\w*|default\w*|restatement\w*|impairment\w*|"
    r"dividends?|buybacks?|repurchas\w*|resign\w*|appoint\w*|strike[sd]?|shutdown\w*|capacity|plant|factory|fda|patent\w*|licen[sc]\w*|antitrust|"
    r"probe[sd]?|class action|subpoena\w*|breach\w*|outage\w*|cyberattack\w*|delist\w*|going concern)\b",
    re.IGNORECASE,
)

_PRIMARY_DOMAINS = {
    "sec.gov",
    "federalreserve.gov",
    "ecb.europa.eu",
    "europa.eu",
    "ftc.gov",
    "justice.gov",
    "fda.gov",
    "ema.europa.eu",
    "bankofengland.co.uk",
    "bis.org",
    "imf.org",
    "oecd.org",
}
_TIER1_DOMAINS = {
    "reuters.com",
    "bloomberg.com",
    "wsj.com",
    "ft.com",
    "cnbc.com",
    "barrons.com",
    "marketwatch.com",
    "apnews.com",
    "afp.com",
    "nikkei.com",
    "economist.com",
    "fortune.com",
    "forbes.com",
    "businessinsider.com",
    "nytimes.com",
    "washingtonpost.com",
    "theguardian.com",
    "bbc.com",
    "bbc.co.uk",
    "handelsblatt.com",
    "faz.net",
    "lemonde.fr",
    "lesechos.fr",
    "ilsole24ore.com",
    "scmp.com",
    "straitstimes.com",
    "prnewswire.com",
    "businesswire.com",
    "globenewswire.com",
    "accesswire.com",
    "newsfilecorp.com",
    "dowjones.com",
}
_DISCOVERY_DOMAINS = {
    "news.google.com",
    "google.com",
    "finance.yahoo.com",
    "yahoo.com",
    "msn.com",
    "aol.com",
    "flipboard.com",
    "smartnews.com",
    "seekingalpha.com",
    "benzinga.com",
    "marketbeat.com",
    "zacks.com",
    "stocktwits.com",
    "reddit.com",
    "feedspot.com",
}
_PRIMARY_NAME_HINTS = ("investor relations", "securities and exchange commission", "sec edgar", "federal reserve", "european central bank", "official regulator")
_TIER1_NAME_HINTS = (
    "reuters",
    "bloomberg",
    "wall street journal",
    "financial times",
    "cnbc",
    "barron",
    "marketwatch",
    "associated press",
    "ap news",
    "afp",
    "nikkei",
    "economist",
    "fortune",
    "forbes",
    "business insider",
    "new york times",
    "washington post",
    "guardian",
    "bbc",
    "handelsblatt",
    "les echos",
    "il sole 24 ore",
    "south china morning post",
    "straits times",
    "pr newswire",
    "business wire",
    "globe newswire",
    "globenewswire",
    "accesswire",
    "dow jones",
)
_DISCOVERY_NAME_HINTS = ("google news", "yahoo", "msn", "flipboard", "smartnews", "seeking alpha", "benzinga", "marketbeat", "zacks", "stocktwits", "reddit", "feedspot", "aggregator", "rss")


# ---------------------------------------------------------------------------
# Normalisation helpers
# ---------------------------------------------------------------------------


def _norm_text(value: str) -> str:
    """Lowercase alphanumeric token stream used for deterministic matching/deduping."""
    return re.sub(r"[^a-z0-9]+", " ", str(value or "").lower()).strip()


def _host(value: str) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    parts = urllib.parse.urlsplit(raw if "://" in raw else f"https://{raw}")
    return (parts.netloc or "").lower().removeprefix("www.")


def _canonical_url(url: str) -> str:
    raw = str(url or "").strip()
    if not raw:
        return ""
    parts = urllib.parse.urlsplit(raw)
    netloc = (parts.netloc or "").lower()
    path = (parts.path or "").rstrip("/")
    query = f"?{parts.query}" if parts.query else ""
    return f"{netloc}{path}{query}" or raw.lower()


def _text_digest(text: str) -> str | None:
    normalized = _norm_text(text)
    if not normalized:
        return None
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]


def _as_date(value) -> date | None:
    """Parse ISO/RFC-2822/date values into a UTC date; unparsable values stay unknown."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        aware = value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)
        return aware.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text).date()
    except ValueError:
        pass
    try:
        return parsedate_to_datetime(text).date()
    except (TypeError, ValueError):
        pass
    match = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", text)
    if match:
        try:
            return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        except ValueError:
            return None
    return None


def _as_of_date(value) -> date:
    parsed = _as_date(value)
    if parsed is None:
        raise ValidationError("news assessment as_of must be a date or datetime")
    return parsed


def _as_of_datetime(value) -> datetime:
    if isinstance(value, datetime):
        return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)
    parsed = _as_date(value)
    if parsed is None:
        raise ValidationError("news acquisition as_of must be a date or datetime")
    return datetime(parsed.year, parsed.month, parsed.day, tzinfo=UTC)


def _first_value(item: dict, metadata: dict, *names):
    for container in (item, metadata):
        for name in names:
            value = container.get(name)
            if value not in (None, ""):
                return value
    return None


def _boolean_flag(item: dict, metadata: dict, *names) -> bool | None:
    for container in (item, metadata):
        for name in names:
            if name in container and container[name] is not None:
                return bool(container[name])
    return None


def _normalize_record(item: dict, index: int, *, fetched: bool = False) -> dict:
    """Normalise one news/candidate record without any network side effects."""
    metadata = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
    title = str(_first_value(item, metadata, "title", "headline") or "").strip()
    summary = str(_first_value(item, metadata, "summary", "snippet", "description", "event") or "").strip()
    body = str(_first_value(item, metadata, "text", "body", "content") or summary or "").strip()
    if not title and body:
        # RSS records (e.g. the existing public_news_rss route) carry a combined text blob, not a title.
        title = re.split(r"(?<=[.!?])\s+", body, maxsplit=1)[0].strip()[:240]
    text = " ".join(part for part in (title, body) if part).strip()
    url = str(_first_value(item, metadata, "url", "source_url", "link", "sourceUrl") or "").strip()
    publisher = str(_first_value(item, metadata, "publisher", "source", "site") or "").strip()
    provider = str(_first_value(item, metadata, "provider") or "").strip()
    published = _as_date(_first_value(item, metadata, "published", "published_at", "pubDate", "date", "datetime"))
    evidence_id = str(_first_value(item, metadata, "evidence_id", "id") or "").strip()
    kind = str(_first_value(item, metadata, "kind") or "").strip().lower()
    explicit_accessible = _boolean_flag(item, metadata, "accessible", "fetched", "content_available")
    accessible = explicit_accessible if explicit_accessible is not None else (fetched or kind in _ACCESSIBLE_KINDS)
    stance = str(_first_value(item, metadata, "stance", "polarity") or "").strip().lower()
    conflict_marker = _first_value(item, metadata, "conflict", "contradicts")
    # Explicit, evidence-supplied enrichment fields are carried through verbatim
    # (validated by type in the enrichment builder); nothing is inferred here.
    explicit = {}
    for key in (
        "affected_segment",
        "segment",
        "event_date",
        "occurred_at",
        "happened_at",
        "transmission_mechanism",
        "transmission_mechanisms",
        "affected_financial_variables",
        "direction",
        "expected_duration",
        "duration",
        "reversibility",
        "monitoring_indicators",
        "lifecycle_stage",
        "counterevidence",
    ):
        value = _first_value(item, metadata, key)
        if value is not None:
            explicit[key] = value
    return {
        "index": index,
        "title": title,
        "summary": summary,
        "text": text,
        "wire_text": summary or body or title,
        "url": url,
        "publisher": publisher,
        "provider": provider,
        "published": published,
        "evidence_id": evidence_id,
        "company_id": str(_first_value(item, metadata, "company_id") or ""),
        "kind": kind,
        "accessible": accessible,
        "conflict_marker": bool(conflict_marker) if conflict_marker is not None else stance in _CONFLICT_STANCES,
        "stance": stance,
        "explicit": explicit,
    }


# ---------------------------------------------------------------------------
# Entity matching with collision safeguards
# ---------------------------------------------------------------------------


def _identity_terms(identity: dict) -> dict:
    identity = identity or {}
    names: list[str] = []
    for key in ("name", "legal_name", "display_name"):
        value = str(identity.get(key) or "").strip()
        if value and value not in names:
            names.append(value)
    for alias in identity.get("aliases") or []:
        value = str(alias or "").strip()
        if value and value not in names:
            names.append(value)
    raw_tickers = identity.get("tickers") or []
    if isinstance(raw_tickers, str):
        raw_tickers = [raw_tickers]
    tickers: list[str] = []
    for raw in [identity.get("ticker"), *raw_tickers]:
        ticker = re.sub(r"[^A-Za-z0-9]", "", str(raw or "")).upper()
        if ticker and ticker not in tickers:
            tickers.append(ticker)
    phrases: list[str] = []
    name_tokens: set[str] = set()
    for name in names:
        normalized = _norm_text(name)
        if not normalized:
            continue
        phrases.append(normalized)
        name_tokens.update(token for token in normalized.split() if len(token) >= 3 and token not in _GENERIC_NAME_TOKENS)
    domains: set[str] = set()
    for key in ("website", "domain", "url", "homepage"):
        value = str(identity.get(key) or "").strip()
        host = _host(value)
        if host:
            domains.add(host)
    label = names[0] if names else (tickers[0] if tickers else "")
    segments: list[str] = []
    for key in ("segments", "segment_classifications", "segment_labels"):
        raw_segments = identity.get(key)
        if isinstance(raw_segments, (list, tuple)):
            for segment in raw_segments:
                label_text = str(segment.get("name") if isinstance(segment, dict) else segment or "").strip()
                if label_text and label_text not in segments:
                    segments.append(label_text)
        elif isinstance(raw_segments, str) and raw_segments.strip():
            segments.append(raw_segments.strip())
    return {"names": names, "phrases": phrases, "tokens": sorted(name_tokens), "tickers": tickers, "domains": domains, "label": label, "segments": segments}


def _match_entity(text: str, terms: dict) -> dict:
    """Match issuer name/ticker tokens with safeguards against common-word collisions."""
    normalized = _norm_text(text)
    padded = f" {normalized} "
    matched: list[str] = []
    ambiguous = False
    for phrase in terms["phrases"]:
        phrase_tokens = phrase.split()
        if len(phrase_tokens) == 1 and phrase_tokens[0] in _AMBIGUOUS_ENTITY_TOKENS and not _FINANCIAL_CONTEXT_RE.search(text):
            ambiguous = True
            continue
        if f" {phrase} " in padded:
            matched.append(phrase)
    if not matched:
        text_tokens = set(normalized.split())
        for token in terms["tokens"]:
            if token not in text_tokens:
                continue
            if token in _AMBIGUOUS_ENTITY_TOKENS and not _FINANCIAL_CONTEXT_RE.search(text):
                ambiguous = True
                continue
            matched.append(token)
    if not matched:
        for ticker in terms["tickers"]:
            if len(ticker) >= 4:
                if re.search(rf"(?<![A-Za-z0-9]){re.escape(ticker)}(?![A-Za-z0-9])", text, re.IGNORECASE):
                    matched.append(ticker)
            elif len(ticker) >= 2:
                exact = re.search(rf"(?<![A-Za-z0-9]){re.escape(ticker)}(?![A-Za-z0-9])", text)
                prefixed = re.search(rf"(?:\$|(?:NASDAQ|NYSE|AMEX|LSE|TSE|HKEX)\s*[:\-]\s*){re.escape(ticker)}(?![A-Za-z0-9])", text, re.IGNORECASE)
                if (exact or prefixed) and _FINANCIAL_CONTEXT_RE.search(text):
                    matched.append(ticker)
    return {"matched": bool(matched), "terms": list(dict.fromkeys(matched)), "ambiguous": ambiguous}


# ---------------------------------------------------------------------------
# Source tiers, grouping and corroboration
# ---------------------------------------------------------------------------


def _host_is(host: str, domain: str) -> bool:
    return host == domain or host.endswith("." + domain)


def _name_tier(publisher: str) -> str | None:
    name = _norm_text(publisher)
    if not name:
        return None
    if any(hint in name for hint in _DISCOVERY_NAME_HINTS):
        return "discovery"
    if any(hint in name for hint in _PRIMARY_NAME_HINTS):
        return "primary"
    if any(hint in name for hint in _TIER1_NAME_HINTS):
        return "tier1"
    return None


def _is_primary_host(host: str) -> bool:
    if host.endswith((".gov", ".gov.uk", ".europa.eu", ".mil")):
        return True
    return any(_host_is(host, domain) for domain in _PRIMARY_DOMAINS)


def _source_tier(publisher: str, url: str, identity_domains: set[str] | None = None) -> str:
    """Map a known publisher name/domain to primary, tier1, discovery or unknown deterministically."""
    name_tier = _name_tier(publisher)
    if name_tier:
        return name_tier
    host = _host(url)
    if not host:
        return "unknown"
    identity_domains = identity_domains or set()
    if any(_host_is(host, domain) for domain in identity_domains):
        return "primary"
    if host.startswith(("ir.", "investor.", "investors.")) or _is_primary_host(host):
        return "primary"
    if any(_host_is(host, domain) for domain in _DISCOVERY_DOMAINS):
        return "discovery"
    if any(_host_is(host, domain) for domain in _TIER1_DOMAINS):
        return "tier1"
    return "unknown"


def _title_tokens(title: str, entity_tokens: set[str]) -> set[str]:
    return {token for token in re.findall(r"[a-z0-9]+", str(title or "").lower()) if len(token) >= 2 and token not in _STOPWORDS and token not in entity_tokens}


def _same_subject(tokens_a: set[str], tokens_b: set[str]) -> bool:
    if not tokens_a or not tokens_b:
        return False
    shared = tokens_a & tokens_b
    return len(shared) >= 2 and len(shared) / min(len(tokens_a), len(tokens_b)) >= 0.5


def _same_timing(left: date | None, right: date | None) -> bool:
    if left is None and right is None:
        return True
    return left is not None and right is not None and left == right


def _cluster_records(records: list[dict], entity_tokens: set[str]) -> list[list[dict]]:
    """Greedy, deterministically ordered clustering: entity matches are pre-filtered."""
    clusters: list[list[dict]] = []
    ordered = sorted(records, key=lambda record: (record["published"] or date.max, record["title"].lower(), record["url"], record["index"]))
    for record in ordered:
        tokens = _title_tokens(record["title"], entity_tokens)
        placed = False
        for cluster in clusters:
            representative = cluster[0]
            if _same_subject(tokens, _title_tokens(representative["title"], entity_tokens)) and _same_timing(record["published"], representative["published"]):
                cluster.append(record)
                placed = True
                break
        if not placed:
            clusters.append([record])
    return clusters


def _event_key(label: str, published: date | None, title: str, suffix: str = "") -> str:
    payload = f"{label}|{published.isoformat() if published else 'undated'}|{_norm_text(title)}|{suffix}"
    return "NEWS_EVT_" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]


def _conflicting(records: list[dict]) -> bool:
    """Deterministic material-disagreement heuristic for one grouped event."""
    if any(record["conflict_marker"] for record in records):
        return True
    texts = [record["text"] for record in records if record["text"]]
    if len(texts) < 2:
        return False
    denials = [bool(_DENIAL_RE.search(text)) for text in texts]
    if any(denials) and not all(denials):
        return True
    value_sets = [set(_PERCENT_RE.findall(text)) for text in texts]
    value_sets = [values for values in value_sets if values]
    for left_index, left in enumerate(value_sets):
        for right in value_sets[left_index + 1 :]:
            if left.isdisjoint(right):
                return True
    return False


def _freshness(records: list[dict], as_of: date) -> str:
    dates = [record["published"] for record in records if record["published"]]
    if not dates:
        return "unknown"
    return "current" if any(value <= as_of for value in dates) else "stale"


def _source_records(records: list[dict], identity_domains: set[str]) -> list[dict]:
    sources: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for record in records:
        key = (record["publisher"].lower(), _canonical_url(record["url"]))
        if key in seen:
            continue
        seen.add(key)
        sources.append(
            {
                "publisher": record["publisher"] or "unknown",
                "url": record["url"],
                "published": record["published"].isoformat() if record["published"] else None,
                "source_tier": _source_tier(record["publisher"], record["url"], identity_domains),
                "independent": False,
                "accessible": record["accessible"] and bool(record["publisher"]) and bool(record["url"]),
                "text_digest": _text_digest(record["wire_text"]),
                "evidence_id": record["evidence_id"] or None,
            }
        )
    return sources


def _annotate_independence(sources: list[dict]) -> tuple[list[dict], int, bool]:
    """Count independent origins: one per publisher and one per distinct wire-text digest."""
    ordered = sorted(sources, key=lambda source: (str(source.get("publisher") or "").lower(), str(source.get("url") or ""), str(source.get("published") or "")))
    seen_publishers: set[str] = set()
    seen_digests: set[str] = set()
    duplicate_present = False
    for source in ordered:
        source["independent"] = False
        if not source.get("accessible"):
            continue
        publisher_key = _norm_text(str(source.get("publisher") or ""))
        digest = source.get("text_digest")
        if publisher_key in seen_publishers or (digest is not None and digest in seen_digests):
            duplicate_present = True
            continue
        source["independent"] = True
        seen_publishers.add(publisher_key)
        if digest:
            seen_digests.add(digest)
    count = sum(1 for source in ordered if source["independent"])
    return ordered, count, duplicate_present


def _corroboration(conflicting: bool, independent_count: int) -> str:
    if conflicting:
        return "conflicting"
    if independent_count >= 2:
        return "corroborated"
    if independent_count == 1:
        return "single_source"
    return "none"


def _verdict(*, issuer_match: bool, freshness: str, conflicting: bool, independent_count: int, sources: list[dict]) -> str:
    if not issuer_match:
        return "irrelevant"
    if freshness == "stale":
        return "stale"
    if conflicting:
        return "conflicting"
    if freshness == "unknown":
        return "unknown"
    if independent_count >= 2:
        return "verified_event"
    if independent_count == 1:
        authoritative = any(source["independent"] and source.get("source_tier") == "primary" for source in sources)
        return "verified_event" if authoritative else "single_source"
    return "discovery_only"


def _event_limitations(verdict: str, freshness: str, duplicate_present: bool, extra: tuple[str, ...] = ()) -> list[str]:
    limitations = [_NUMERIC_LIMITATION]
    if verdict == "discovery_only":
        limitations.append("discovery_only: no accessible attributable original article was fetched; RSS/snippet is discovery evidence")
    elif verdict == "single_source":
        limitations.append("single_source: one accessible source, no independent corroboration yet")
    elif verdict == "verified_event":
        limitations.append("verified_event: accessible attributable source(s) satisfy verification; verification is journalistic, not quantitative")
    elif verdict == "conflicting":
        limitations.append("conflicting: grouped sources disagree materially; the event is unresolved")
    elif verdict == "unknown":
        limitations.append("unknown: issuer-matched item has no verifiable publication date")
    elif verdict == "stale":
        limitations.append("stale: published after as_of; excluded from point-in-time evidence")
    elif verdict == "irrelevant":
        limitations.append("irrelevant: item is not attributable to the issuer")
    if freshness == "unknown":
        limitations.append("freshness_unknown: no usable publication date; the item is not treated as current")
    if duplicate_present:
        limitations.append("syndicated_or_repeated_sources_counted_once")
    for note in extra:
        if note not in limitations:
            limitations.append(note)
    return limitations


def _what_when(records: list[dict], freshness: str) -> dict:
    dates = sorted({record["published"].isoformat() for record in records if record["published"]})
    publishers = sorted({record["publisher"] for record in records if record["publisher"]})
    representative = records[0]
    return {
        "what": representative["title"] or "(untitled news item)",
        "when": dates[0] if dates else None,
        "dates": dates,
        "publishers": publishers,
        "freshness": freshness,
    }


def _relevance(records: list[dict]) -> str:
    text = " ".join(record["text"] for record in records)
    return "material" if _MATERIAL_EVENT_RE.search(text) else "contextual"


_EVENT_CATEGORIES = (
    (
        "tariff_trade",
        re.compile(r"\btariffs?|sanctions?|customs duties|trade restrictions?\b", re.IGNORECASE),
        ["cross-border trade cost / market-access channel"],
        ["revenue", "cost_of_revenue", "operating_margin"],
        ["official rule schedule and effective date", "issuer filing geography/product disclosure"],
    ),
    (
        "termination_fee",
        re.compile(r"\btermination\s+fee\b|\bbreak[- ]?up\s+fee\b|\btermination\s+payment\b", re.IGNORECASE),
        ["one-time contractual termination fee / deal-break cash channel"],
        ["cash", "net_income", "operating_income", "deferred_tax"],
        ["issuer 8-K/6-K disclosure", "termination fee amount, payer/payee, payment date and accounting classification"],
    ),
    (
        "asset_disposal",
        re.compile(
            r"\bdivest\w*|\basset\s+sale\b|\bsale\s+of\s+(?:a\s+|the\s+)?(?:business|subsidiary|assets|operations|division|property|properties|plant|facility)\b|\b(?:disposal|sale)\s+of\s+(?:a\s+|the\s+)?(?:business|subsidiary|assets|operations|property|plant|facility)\b",
            re.IGNORECASE,
        ),
        ["portfolio / asset sale proceeds and earnings deconsolidation channel"],
        ["assets", "cash", "revenue", "operating_income"],
        ["purchase agreement disclosure", "closing and gain/loss disclosure in next filing"],
    ),
    (
        "insurance_recovery",
        re.compile(r"\binsurance\s+recover\w*|\binsurance\s+proceeds?\b", re.IGNORECASE),
        ["one-time insurance recovery / loss mitigation channel"],
        ["cash", "operating_income", "other_income"],
        ["insurer or issuer disclosure clarifying recurring versus one-time recovery"],
    ),
    (
        "export_restriction",
        re.compile(r"\bexport\s+control\w*|\bexport\s+restriction\w*|\bexport\s+ban\b", re.IGNORECASE),
        ["market access / licensing restriction and supply-chain channel"],
        ["revenue", "operating_costs", "geographic_mix"],
        ["regulator rule or license update", "segment revenue and geographic mix in next filing"],
    ),
    (
        "contract_award",
        re.compile(r"\bcontract|award(?:ed)?|wins?\b[^.]{0,40}\bcontract\b", re.IGNORECASE),
        ["order backlog / future revenue channel"],
        ["revenue", "backlog"],
        ["issuer filing or press-release confirmation", "segment revenue in next filing"],
    ),
    (
        "earnings_guidance",
        re.compile(r"\bearnings|guidance|outlook|forecast\w*\b", re.IGNORECASE),
        ["reported performance / forward guidance channel"],
        ["revenue", "operating_income", "eps"],
        ["next filing versus guidance", "results release"],
    ),
    (
        "workforce_restructuring",
        re.compile(r"\blayoff\w*|job cuts?|restructur\w*|workforce", re.IGNORECASE),
        ["cost reduction / restructuring charge channel"],
        ["operating_costs", "restructuring_charges", "operating_margin"],
        ["restructuring charges in next filing", "issuer press release"],
    ),
    (
        "litigation_regulatory",
        re.compile(r"\blawsuit\w*|litigation|fine[sd]?|penalt\w*|regulator\w*|investigat\w*|settlement\w*\b", re.IGNORECASE),
        ["legal / regulatory cost and contingency channel"],
        ["legal_costs", "contingent_liabilities", "operating_income"],
        ["court or regulator docket", "settlement or provision disclosure in next filing"],
    ),
    (
        "acquisition_merger",
        re.compile(r"\bacqui(?:re|res|red|sition)|mergers?|takeover\b", re.IGNORECASE),
        ["ownership / consolidation channel"],
        ["assets", "debt", "revenue"],
        ["definitive agreement filing", "closing conditions update"],
    ),
    (
        "capital_return",
        re.compile(r"\bdividends?|buybacks?|repurchas\w*\b", re.IGNORECASE),
        ["capital distribution channel"],
        ["dividends", "share_count", "cash"],
        ["board declaration filing", "payment date confirmation"],
    ),
    (
        "cyber_outage_operations",
        re.compile(r"\bcyberattack\w*|breach\w*|outage\w*|shutdown\w*|plant|factory\b", re.IGNORECASE),
        ["operations disruption channel"],
        ["revenue", "operating_costs"],
        ["issuer incident disclosure", "operational recovery update"],
    ),
    (
        "product_regulatory_approval",
        re.compile(r"\bfda|approv(?:al|ed)|patent\w*|licen[sc]\w*|recall\w*\b", re.IGNORECASE),
        ["product market-access channel"],
        ["revenue", "regulatory_costs"],
        ["regulator decision document", "launch or recall update"],
    ),
)
_POSITIVE_RE = re.compile(r"\b(?:wins?|won|secur(?:es|ed)|award(?:ed)?|approv(?:al|ed)|buyback|repurchas\w*|dividend increase|beats?|growth|strong results)\b", re.IGNORECASE)
_NEGATIVE_RE = re.compile(r"\b(?:layoff\w*|job cuts?|lawsuit\w*|litigation|fine[sd]?|penalt\w*|recall\w*|bankrupt\w*|insolven\w*|decline[sd]?|loss(?:es)?|downgrad\w*|miss(?:es|ed)?)\b", re.IGNORECASE)
_LIFECYCLE_PATTERNS = (
    ("enforcement", re.compile(r"\benforcement|fined|penalty imposed|charged|sanctions imposed\b", re.IGNORECASE)),
    ("legal_implementation", re.compile(r"\beffective|final rule|enacted|in force|signed into law|implemented\b", re.IGNORECASE)),
    ("proposal", re.compile(r"\bpropos(?:e|es|ed|al)|draft rule|under consideration\b", re.IGNORECASE)),
    ("observed_consequence", re.compile(r"\bresulted in|led to|caused|impacted|revenue fell|reported a loss\b", re.IGNORECASE)),
    ("announcement", re.compile(r"\bannounc\w*|said|reports?\b", re.IGNORECASE)),
)


def _event_category(text: str) -> tuple[str, list[str], list[str], list[str]]:
    for name, pattern, mechanisms, variables, indicators in _EVENT_CATEGORIES:
        if pattern.search(text):
            return name, list(mechanisms), list(variables), list(indicators)
    return "unknown", [], [], ["next issuer filing mentioning the event", "primary source update"]


def _str_list(value) -> list[str]:
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    if isinstance(value, (list, tuple)):
        return [str(item).strip() for item in value if str(item or "").strip()]
    return []


def _enrichment(records: list[dict], *, verdict: str, relevance: str, terms: dict) -> dict:
    """Evidence-grounded event enrichment; unknowns stay explicit, never invented."""
    text = " ".join(record.get("text") or "" for record in records)
    titles = [record.get("title") or "" for record in records if record.get("title")]
    combined = " ".join([*titles, text])
    explicit: dict = {}
    for record in records:
        for key, value in (record.get("explicit") or {}).items():
            explicit.setdefault(key, value)
    category, mechanisms, variables, indicators = _event_category(combined)
    supplied_mechanisms = _str_list(explicit.get("transmission_mechanism") or explicit.get("transmission_mechanisms"))
    if supplied_mechanisms:
        mechanisms = supplied_mechanisms
    supplied_variables = _str_list(explicit.get("affected_financial_variables"))
    if supplied_variables:
        variables = supplied_variables
    supplied_indicators = _str_list(explicit.get("monitoring_indicators"))
    if supplied_indicators:
        indicators = supplied_indicators
    direction = str(explicit.get("direction") or "").strip().lower()
    if direction not in {"positive", "negative", "mixed", "unknown"}:
        positive = bool(_POSITIVE_RE.search(combined))
        negative = bool(_NEGATIVE_RE.search(combined))
        direction = "mixed" if positive and negative else "positive" if positive else "negative" if negative else "unknown"
    lifecycle = str(explicit.get("lifecycle_stage") or "").strip().lower()
    if lifecycle not in {"announcement", "proposal", "legal_implementation", "enforcement", "observed_consequence", "unknown"}:
        lifecycle = next((name for name, pattern in _LIFECYCLE_PATTERNS if pattern.search(combined)), "unknown")
    segment = str(explicit.get("affected_segment") or explicit.get("segment") or "").strip() or None
    if segment is None:
        lowered = combined.lower()
        segment = next((label for label in terms.get("segments") or [] if label.lower() in lowered), None)
    when_happened = None
    for key in ("event_date", "occurred_at", "happened_at"):
        parsed = _as_date(explicit.get(key))
        if parsed:
            when_happened = parsed.isoformat()
            break
    dates = sorted({record["published"].isoformat() for record in records if record.get("published")})
    duration = str(explicit.get("expected_duration") or explicit.get("duration") or "").strip() or None
    if duration is None:
        lowered = combined.lower()
        if "one-off" in lowered or "one time" in lowered or "one-time" in lowered:
            duration = "one_off"
        elif "temporary" in lowered:
            duration = "temporary"
        elif "multi-year" in lowered or "long-term" in lowered or "permanent" in lowered:
            duration = "long_term"
        else:
            duration = "unknown"
    reversibility = str(explicit.get("reversibility") or "").strip() or ("reversible" if duration == "temporary" else "unknown")
    counterevidence = []
    for record in records:
        if record.get("conflict_marker") or _DENIAL_RE.search(record.get("text") or ""):
            counterevidence.append(
                {
                    "evidence_id": record.get("evidence_id") or None,
                    "publisher": record.get("publisher") or None,
                    "url": record.get("url") or None,
                    "reason": "denial_or_conflict_marker_in_supplied_record",
                }
            )
    supplied_counter = explicit.get("counterevidence")
    if isinstance(supplied_counter, list):
        counterevidence.extend(item for item in supplied_counter if isinstance(item, dict))
    if verdict == "verified_event" and relevance == "material":
        materiality = {"level": "high", "basis": "verified event in a material category", "quantified_effect": None}
    elif verdict in {"single_source", "conflicting"} and relevance == "material":
        materiality = {"level": "medium", "basis": f"{verdict} event in a material category", "quantified_effect": None}
    elif relevance == "material":
        materiality = {"level": "unknown", "basis": "material category but event is not verified; magnitude unknown", "quantified_effect": None}
    elif relevance == "contextual" and verdict not in {"irrelevant", "stale"}:
        materiality = {"level": "low", "basis": "no material-event category detected in supplied text", "quantified_effect": None}
    else:
        materiality = {"level": "unknown", "basis": "event is excluded or unverified; materiality not assessed", "quantified_effect": None}
    verdict_weight = {"verified_event": 40, "single_source": 25, "conflicting": 15, "discovery_only": 10, "unknown": 5}.get(verdict, 0)
    rank = verdict_weight + (30 if relevance == "material" else 5 if relevance == "contextual" else 0)
    return {
        "what_happened": (titles[0] if titles else None),
        "when_happened": when_happened,
        "when_became_public": dates[0] if dates else None,
        "affected_company": terms.get("label") or None,
        "affected_segment": segment,
        "category": category,
        "transmission_mechanism": mechanisms,
        "affected_financial_variables": variables,
        "direction": direction,
        "estimated_materiality": materiality,
        "expected_duration": duration,
        "reversibility": reversibility,
        "counterevidence": counterevidence,
        "counterevidence_status": "found_in_supplied_records" if counterevidence else "none_found_in_supplied_records",
        "monitoring_indicators": indicators,
        "lifecycle_stage": lifecycle,
        "accounting_treatment": (
            {
                "classification": "exceptional_or_one_time_candidate",
                "recurring_income": False if category in {"termination_fee", "asset_disposal", "insurance_recovery"} else None,
                "normalization_guidance": (
                    "Treat as a one-time/exceptional item candidate only when the primary disclosure supports that classification; "
                    "verify cash timing, tax treatment, payer/payee direction and whether historical or forecast operating earnings already include it. "
                    "Do not annualize and do not adjust reported results without the primary source disclosure."
                ),
                "requires_primary_source_for_adjustment": True,
            }
            if category in {"termination_fee", "asset_disposal", "insurance_recovery", "litigation_regulatory", "workforce_restructuring", "export_restriction"}
            else None
        ),
        "_rank": 0 if verdict in {"irrelevant", "stale"} else rank,
    }


def _shared_event_key(records: list[dict], *, entity_tokens: set[str], enrichment: dict) -> tuple[str, list[str]]:
    representative = records[0] if records else {}
    tokens = sorted(_title_tokens(representative.get("title") or "", entity_tokens))
    published = representative.get("published")
    payload = f"{published.isoformat() if published else 'undated'}|{' '.join(tokens)}|{enrichment.get('category') or 'unknown'}"
    return "NEWS_EVT_SHARED_" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12], tokens


def _event_from_cluster(cluster: list[dict], *, as_of: date, terms: dict) -> dict:
    freshness = _freshness(cluster, as_of)
    conflicting = _conflicting(cluster)
    sources, independent_count, duplicate_present = _annotate_independence(_source_records(cluster, terms["domains"]))
    verdict = _verdict(issuer_match=True, freshness=freshness, conflicting=conflicting, independent_count=independent_count, sources=sources)
    representative = cluster[0]
    event_key = _event_key(terms["label"] or "unknown", representative["published"], representative["title"])
    relevance = _relevance(cluster)
    raw_enrichment = _enrichment(cluster, verdict=verdict, relevance=relevance, terms=terms)
    materiality_rank = raw_enrichment.pop("_rank", 0) + min(10, independent_count * 5)
    if verdict in {"irrelevant", "stale"}:
        materiality_rank = 0
    entity_tokens = set(terms["tokens"]) | {ticker.lower() for ticker in terms["tickers"]}
    shared_key, subject_tokens = _shared_event_key(cluster, entity_tokens=entity_tokens, enrichment=raw_enrichment)
    return {
        "event_key": event_key,
        "shared_event_key": shared_key,
        "event_identity": {
            "shared_event_key": shared_key,
            "subject_tokens": subject_tokens,
            "date": representative["published"].isoformat() if representative["published"] else None,
            "category": raw_enrichment.get("category"),
        },
        "company_id": terms.get("company_id"),
        "issuer_match": True,
        "relevance": relevance,
        "entity_matched": terms["label"] or None,
        "sources": sources,
        "independent_source_count": independent_count,
        "corroboration": _corroboration(conflicting, independent_count),
        "verdict": verdict,
        "numeric_use_allowed": False,
        "conflict": conflicting,
        "what_when": _what_when(cluster, freshness),
        "evidence_ids": sorted({record["evidence_id"] for record in cluster if record["evidence_id"]}),
        "enrichment": raw_enrichment,
        "materiality": raw_enrichment["estimated_materiality"],
        "materiality_level": raw_enrichment["estimated_materiality"]["level"],
        "materiality_rank": materiality_rank,
        "lifecycle_stage": raw_enrichment["lifecycle_stage"],
        "limitations": _event_limitations(verdict, freshness, duplicate_present),
    }


def _irrelevant_event(record: dict, *, terms: dict, as_of: date, reason: str) -> dict:
    freshness = "stale" if record["published"] and record["published"] > as_of else ("current" if record["published"] else "unknown")
    sources, independent_count, _duplicate = _annotate_independence(_source_records([record], terms["domains"]))
    limitations = _event_limitations("irrelevant", freshness, False, (f"excluded:{reason}",))
    if reason == "issuer_not_matched" and record.get("entity_ambiguous"):
        limitations.append("entity_token_collision_guard_applied")
    raw_enrichment = _enrichment([record], verdict="irrelevant", relevance="irrelevant", terms=terms)
    raw_enrichment.pop("_rank", None)
    entity_tokens = set(terms["tokens"]) | {ticker.lower() for ticker in terms["tickers"]}
    shared_key, subject_tokens = _shared_event_key([record], entity_tokens=entity_tokens, enrichment=raw_enrichment)
    return {
        "event_key": _event_key(terms["label"] or "unknown", record["published"], record["title"], suffix=f"excluded-{record['index']}"),
        "shared_event_key": shared_key,
        "event_identity": {
            "shared_event_key": shared_key,
            "subject_tokens": subject_tokens,
            "date": record["published"].isoformat() if record["published"] else None,
            "category": raw_enrichment.get("category"),
        },
        "company_id": terms.get("company_id"),
        "issuer_match": False,
        "relevance": "irrelevant",
        "entity_matched": None,
        "sources": sources,
        "independent_source_count": independent_count,
        "corroboration": _corroboration(False, independent_count),
        "verdict": "irrelevant",
        "numeric_use_allowed": False,
        "conflict": False,
        "what_when": _what_when([record], freshness),
        "evidence_ids": sorted({record["evidence_id"]} if record["evidence_id"] else []),
        "enrichment": raw_enrichment,
        "materiality": raw_enrichment["estimated_materiality"],
        "materiality_level": raw_enrichment["estimated_materiality"]["level"],
        "materiality_rank": 0,
        "lifecycle_stage": raw_enrichment["lifecycle_stage"],
        "limitations": limitations,
    }


def _rank_for(verdict: str, relevance: str, independent_count: int) -> int:
    if verdict in {"irrelevant", "stale"}:
        return 0
    weight = {"verified_event": 40, "single_source": 25, "conflicting": 15, "discovery_only": 10, "unknown": 5}.get(verdict, 0)
    return weight + (30 if relevance == "material" else 5 if relevance == "contextual" else 0) + min(10, independent_count * 5)


def _refresh_enrichment(event: dict, extra_records: list[dict], *, terms: dict) -> dict:
    """Merge enrichment derived from newly accepted records into an event (unknowns filled, never invented)."""
    old = dict(event.get("enrichment") or {})
    if not extra_records:
        return old
    derived = _enrichment(extra_records, verdict=str(event.get("verdict")), relevance=str(event.get("relevance") or "contextual"), terms=terms)
    derived.pop("_rank", None)
    for key, value in derived.items():
        current = old.get(key)
        if current in (None, "", [], "unknown") and value not in (None, "", [], "unknown"):
            old[key] = value
    if derived.get("when_became_public"):
        current_when = old.get("when_became_public")
        old["when_became_public"] = min(current_when, derived["when_became_public"]) if current_when else derived["when_became_public"]
    # Counterevidence is additive: newly supplied conflicts must not be lost.
    merged_counter = list(old.get("counterevidence") or [])
    seen = {(str(item.get("evidence_id")), str(item.get("url"))) for item in merged_counter if isinstance(item, dict)}
    for item in derived.get("counterevidence") or []:
        if isinstance(item, dict) and (str(item.get("evidence_id")), str(item.get("url"))) not in seen:
            merged_counter.append(item)
    old["counterevidence"] = merged_counter
    old["counterevidence_status"] = "found_in_supplied_records" if merged_counter else old.get("counterevidence_status", "none_found_in_supplied_records")
    return old


def _validate_primary_record(record: dict, event: dict, *, terms: dict, as_of: date) -> tuple[str, str]:
    """Return (acceptance_level, reason). Levels: primary, corroborating, rejected."""
    if is_boilerplate_or_cover(record["text"]):
        return "rejected", "boilerplate_or_cover"
    if not record["accessible"]:
        return "rejected", "inaccessible_or_discovery_only_record"
    if not (record["publisher"] or record["provider"]) and not record["evidence_id"]:
        return "rejected", "missing_source_identity"
    if not record["url"]:
        return "rejected", "missing_source_locator"
    company_match = bool(terms.get("company_id")) and str(record.get("company_id") or "").lower() == str(terms["company_id"]).lower()
    entity_ok = company_match or _match_entity(record["text"], terms)["matched"]
    if not entity_ok:
        return "rejected", "issuer_ownership_not_validated_entity_mismatch"
    if record["published"] is None:
        return "rejected", "missing_publication_date"
    if record["published"] > as_of:
        return "rejected", "published_after_as_of"
    entity_tokens = set(terms["tokens"]) | {ticker.lower() for ticker in terms["tickers"]}
    event_title = str((event.get("what_when") or {}).get("what") or "")
    if event_title and not _same_subject(_title_tokens(record["title"], entity_tokens), _title_tokens(event_title, entity_tokens)):
        # A generic primary-document title (e.g. an earnings exhibit) may not share the
        # headline wording, so body support counts: at least two salient lead tokens must
        # appear in the document text itself. One shared word or a title-only overlap with
        # an unrelated body still fails subject validation.
        lead_tokens = _title_tokens(event_title, entity_tokens)
        record_tokens = set(_norm_text(record["text"]).split())
        if len(lead_tokens & record_tokens) < 2:
            return "rejected", "subject_mismatch"
    event_day = _as_date((event.get("what_when") or {}).get("when"))
    if event_day is not None and abs((record["published"] - event_day).days) > 7:
        return "rejected", "timing_mismatch_beyond_primary_evidence_window"
    tier = _source_tier(record["publisher"], record["url"], terms["domains"])
    if tier == "primary":
        return "primary", "accessible_primary_source_validated"
    return "corroborating", f"accessible_{tier}_source_not_primary"


def _apply_primary_evidence(event: dict, primary_records: list[dict], *, terms: dict, as_of: date) -> tuple[dict, list[dict]]:
    updated = copy.deepcopy(event or {})
    attempts: list[dict] = []
    if str(updated.get("verdict")) in {"irrelevant", "stale"}:
        return updated, attempts
    accepted_records = []
    accepted_primary = False
    event_conflicting = bool(updated.get("conflict"))
    for index, raw in enumerate(primary_records or []):
        if not isinstance(raw, dict):
            continue
        record = _normalize_record(raw, index)
        level, reason = _validate_primary_record(record, updated, terms=terms, as_of=as_of)
        attempt = {
            "event_key": updated.get("event_key"),
            "evidence_id": record["evidence_id"] or None,
            "publisher": record["publisher"] or None,
            "url": record["url"] or None,
            "status": "accepted_primary" if level == "primary" else "accepted_corroborating" if level == "corroborating" else "rejected",
            "reason": reason,
            "source_tier": _source_tier(record["publisher"], record["url"], terms["domains"]),
            "published": record["published"].isoformat() if record["published"] else None,
        }
        attempts.append(attempt)
        if level == "rejected":
            continue
        if record["conflict_marker"] or _DENIAL_RE.search(record["text"]):
            event_conflicting = True
            attempt["status"] = "accepted_corroborating"
            attempt["reason"] = "accepted_but_conflicting_primary_evidence"
        accepted_records.append((record, level))
        accepted_primary = accepted_primary or level == "primary"
    if not accepted_records:
        updated["verification"] = {
            "status": "primary_evidence_rejected" if attempts else "no_primary_evidence_supplied",
            "attempts": attempts,
            "numeric_use_allowed": False,
        }
        if attempts:
            updated["limitations"] = [*list(updated.get("limitations") or []), "primary_evidence_rejected: denied/inaccessible or unvalidated evidence does not upgrade a discovery event"]
        return updated, attempts
    sources = [dict(source) for source in updated.get("sources") or [] if isinstance(source, dict)]
    for record, _level in accepted_records:
        if record["evidence_id"] and record["evidence_id"] in set(updated.get("evidence_ids") or []):
            continue
        sources.append(
            {
                "publisher": record["publisher"] or record["provider"] or "unknown",
                "url": record["url"],
                "published": record["published"].isoformat() if record["published"] else None,
                "source_tier": _source_tier(record["publisher"], record["url"], terms["domains"]),
                "independent": False,
                "accessible": True,
                "text_digest": _text_digest(record["wire_text"]),
                "evidence_id": record["evidence_id"] or None,
            }
        )
    annotated, independent_count, duplicate_present = _annotate_independence(sources)
    freshness = "current"
    verdict = _verdict(issuer_match=bool(updated.get("issuer_match")), freshness=freshness, conflicting=event_conflicting, independent_count=independent_count, sources=annotated)
    if accepted_primary and not event_conflicting:
        verdict = "verified_event"
    updated["sources"] = annotated
    updated["independent_source_count"] = independent_count
    updated["corroboration"] = _corroboration(event_conflicting, independent_count)
    updated["verdict"] = verdict
    updated["numeric_use_allowed"] = False
    updated["conflict"] = event_conflicting
    updated["evidence_ids"] = sorted({*list(updated.get("evidence_ids") or []), *(record["evidence_id"] for record, _level in accepted_records if record["evidence_id"])})
    what_when = dict(updated.get("what_when") or {})
    dates = sorted({source["published"] for source in annotated if source.get("published")})
    what_when["dates"] = dates
    what_when["when"] = dates[0] if dates else what_when.get("when")
    what_when["freshness"] = freshness
    updated["what_when"] = what_when
    _verification_status = (
        "verified_primary" if accepted_primary and verdict == "verified_event" else "corroborated_accessible" if verdict in {"verified_event", "single_source"} else "conflicting_primary_evidence"
    )
    updated["verification"] = {
        "status": _verification_status,
        "attempts": attempts,
        "primary_evidence_ids": sorted(record["evidence_id"] for record, level in accepted_records if level == "primary" and record["evidence_id"]),
        "numeric_use_allowed": False,
    }
    updated["enrichment"] = _refresh_enrichment(updated, [record for record, _level in accepted_records], terms=terms)
    # Re-derive materiality from the upgraded verdict (never a quantified effect).
    relevance = str(updated.get("relevance") or "contextual")
    if verdict == "verified_event" and relevance == "material":
        updated["enrichment"]["estimated_materiality"] = {"level": "high", "basis": "verified by accessible primary evidence in a material category", "quantified_effect": None}
    elif verdict in {"single_source", "conflicting"} and relevance == "material":
        updated["enrichment"]["estimated_materiality"] = {"level": "medium", "basis": f"{verdict} event in a material category", "quantified_effect": None}
    updated["materiality"] = updated["enrichment"]["estimated_materiality"]
    updated["materiality_level"] = updated["materiality"]["level"]
    updated["materiality_rank"] = _rank_for(verdict, relevance, independent_count)
    updated["lifecycle_stage"] = updated["enrichment"].get("lifecycle_stage", "unknown")
    extra = ("verification_upgraded_with_primary_evidence",) if accepted_primary else ("verification_upgraded_with_accessible_source",)
    updated["limitations"] = _event_limitations(verdict, freshness, duplicate_present, extra)
    if verdict == "conflicting":
        updated["limitations"].append("conflicting: primary/accessible evidence materially disagrees with the grouped reporting; unresolved")
    return updated, attempts


def rank_material_events(events: list[dict]) -> list[dict]:
    """Rank non-excluded events by verified/material evidence strength (deterministic)."""
    ranked = [event for event in (events or []) if isinstance(event, dict) and event.get("verdict") not in {"irrelevant", "stale"}]
    return sorted(ranked, key=lambda event: (-int(event.get("materiality_rank") or 0), str(event.get("event_key") or "")))


def filter_material_events(events: list[dict], *, min_level: str | None = None, verified_only: bool = False) -> list[dict]:
    """Filter ranked events by estimated materiality level and/or verified status."""
    order = {"unknown": 0, "low": 1, "medium": 2, "high": 3}
    threshold = order.get(str(min_level or "unknown").lower(), 0)
    kept = []
    for event in rank_material_events(events):
        level = str(event.get("materiality_level") or (event.get("materiality") or {}).get("level") or "unknown").lower()
        if order.get(level, 0) < threshold:
            continue
        if verified_only and event.get("verdict") != "verified_event":
            continue
        kept.append(event)
    return kept


def deduplicate_events(events: list[dict]) -> list[dict]:
    """Collapse shared/industry events by stable shared identity for cross-company reuse."""
    grouped: dict[str, list[dict]] = {}
    for event in events or []:
        if not isinstance(event, dict):
            continue
        key = str(event.get("shared_event_key") or (event.get("event_identity") or {}).get("shared_event_key") or event.get("event_key") or "")
        grouped.setdefault(key, []).append(event)
    results = []
    for key in sorted(grouped):
        members = grouped[key]
        representative = copy.deepcopy(max(members, key=lambda item: (int(item.get("materiality_rank") or 0), str(item.get("verdict") or ""))))
        representative["shared_event_key"] = key
        representative["duplicate_event_keys"] = sorted(str(item.get("event_key")) for item in members if item.get("event_key"))
        representative["company_ids"] = sorted({str(item.get("company_id")) for item in members if item.get("company_id")})
        representative["duplicate_count"] = len(members)
        results.append(representative)
    return sorted(results, key=lambda item: (-int(item.get("materiality_rank") or 0), str(item.get("shared_event_key") or "")))


# ---------------------------------------------------------------------------
# Public API: assessment
# ---------------------------------------------------------------------------


def assess_news_evidence(*, items: list[dict], identity: dict, as_of, primary_evidence: list[dict] | None = None) -> dict:
    """Assess news records and return deterministic evidence-quality verdicts.

    ``items`` accepts RSS/headline/article records with optional ``title``, ``summary``/``snippet``,
    ``url``/``source_url``, ``publisher``/``source``, ``published``, ``provider``, ``kind`` and
    ``evidence_id``. Accessibility is explicit (``accessible``/``fetched``/``content_available`` or an
    article/release ``kind``); discovery snippets are never promoted on their own.

    ``primary_evidence`` (optional) is a list of already-accessible primary documents
    (filings, issuer press releases, regulator releases). Each is validated for source
    tier/identity, publication date at or before ``as_of``, issuer ownership and subject
    match before it can upgrade a discovery event; denied/inaccessible/unvalidated
    evidence leaves the event ``discovery_only``. Headlines are never treated as a
    quantified consequence and ``numeric_use_allowed`` stays ``False`` for every event.
    """
    as_of_day = _as_of_date(as_of)
    terms = _identity_terms(identity)
    terms["company_id"] = (identity or {}).get("company_id")
    records = [_normalize_record(item, index) for index, item in enumerate(items or []) if isinstance(item, dict)]
    matched: list[dict] = []
    events: list[dict] = []
    for record in records:
        record["boilerplate"] = is_boilerplate_or_cover(record["text"])
        issuer_owned_primary = (
            str(record.get("kind") or "") in {"earnings_release_excerpt", "press_release_excerpt"}
            and bool(terms.get("company_id"))
            and str(record.get("company_id") or "").lower() == str(terms.get("company_id") or "").lower()
        )
        if record["boilerplate"]:
            match = {"matched": False, "terms": [], "ambiguous": False}
        elif issuer_owned_primary:
            # An earnings-release/press-release excerpt extracted from the issuer's own SEC filing
            # (company_id matched at acquisition) is issuer-attributable even when the bounded excerpt
            # itself does not repeat the company name.
            match = {"matched": True, "terms": ["company_id"], "ambiguous": False}
        else:
            match = _match_entity(record["text"], terms)
        record["entity_ambiguous"] = bool(match["ambiguous"])
        if record["boilerplate"]:
            events.append(_irrelevant_event(record, terms=terms, as_of=as_of_day, reason="boilerplate_or_cover"))
        elif not match["matched"]:
            events.append(_irrelevant_event(record, terms=terms, as_of=as_of_day, reason="issuer_not_matched"))
        else:
            matched.append(record)
    entity_tokens = set(terms["tokens"]) | {ticker.lower() for ticker in terms["tickers"]}
    events.extend(_event_from_cluster(cluster, as_of=as_of_day, terms=terms) for cluster in _cluster_records(matched, entity_tokens))
    verification_attempts: list[dict] = []
    if primary_evidence is not None:
        upgraded = []
        for event in events:
            updated, attempts = _apply_primary_evidence(event, primary_evidence, terms=terms, as_of=as_of_day)
            verification_attempts.extend(attempts)
            upgraded.append(updated)
        events = upgraded
    events.sort(key=lambda event: (event["what_when"]["when"] or "9999-12-31", event["event_key"]))
    summary = {key: 0 for key in VERDICT_SUMMARY_KEYS.values()}
    for event in events:
        summary[VERDICT_SUMMARY_KEYS[event["verdict"]]] += 1
    ranked = rank_material_events(events)
    materiality_summary: dict[str, int] = {}
    for event in ranked:
        level = str(event.get("materiality_level") or "unknown")
        materiality_summary[level] = materiality_summary.get(level, 0) + 1
    return {
        "events": events,
        "summary": summary,
        "limitations": list(_GLOBAL_LIMITATIONS),
        "material_events_ranked": ranked,
        "materiality_summary": materiality_summary,
        "verification_attempts": verification_attempts,
    }


def assess_events_with_evidence(*, items=None, events=None, identity: dict, as_of, primary_evidence: list[dict] | None = None) -> dict:
    """Verify/upgrade assessed discovery events with accessible primary evidence.

    Either ``items`` (raw RSS/article records, assessed first) or ``events`` (already
    assessed event dicts, or an assessment dict with an ``events`` list) must be given.
    Deterministic and offline: primary evidence is validated for source tier/identity,
    publication date, issuer ownership and subject/timing match; rejected evidence
    leaves each event ``discovery_only`` and ``numeric_use_allowed`` always stays False.
    """
    if events is not None:
        event_list = events.get("events") if isinstance(events, dict) else events
        if not isinstance(event_list, list):
            raise ValidationError("events must be a list of event dicts or an assessment dict with an events list")
        as_of_day = _as_of_date(as_of)
        terms = _identity_terms(identity)
        terms["company_id"] = (identity or {}).get("company_id")
        verification_attempts: list[dict] = []
        upgraded = []
        for event in event_list:
            if not isinstance(event, dict):
                continue
            updated, attempts = _apply_primary_evidence(event, primary_evidence or [], terms=terms, as_of=as_of_day)
            verification_attempts.extend(attempts)
            upgraded.append(updated)
        upgraded.sort(key=lambda event: ((event.get("what_when") or {}).get("when") or "9999-12-31", str(event.get("event_key") or "")))
        summary = {key: 0 for key in VERDICT_SUMMARY_KEYS.values()}
        for event in upgraded:
            verdict = str(event.get("verdict") or "unknown")
            if verdict in VERDICT_SUMMARY_KEYS:
                summary[VERDICT_SUMMARY_KEYS[verdict]] += 1
        ranked = rank_material_events(upgraded)
        return {
            "events": upgraded,
            "summary": summary,
            "limitations": list(_GLOBAL_LIMITATIONS),
            "material_events_ranked": ranked,
            "materiality_summary": {level: sum(1 for e in ranked if e.get("materiality_level") == level) for level in sorted({str(e.get("materiality_level") or "unknown") for e in ranked})},
            "verification_attempts": verification_attempts,
        }
    if items is None:
        raise ValidationError("assess_events_with_evidence requires either items or events")
    return assess_news_evidence(items=items, identity=identity, as_of=as_of, primary_evidence=primary_evidence)


# ---------------------------------------------------------------------------
# Public API: bounded verification acquisition
# ---------------------------------------------------------------------------


def _request_limit(remaining_budget: dict | None, default: int = 1) -> int:
    if not isinstance(remaining_budget, dict):
        return default
    limits = []
    for key in ("remaining_http_requests", "remaining_actions", "remaining_gap_actions"):
        if key in remaining_budget:
            try:
                limits.append(max(0, int(remaining_budget[key])))
            except (TypeError, ValueError):
                limits.append(0)
    return min([default, *limits]) if limits else default


def _query_terms(title: str) -> list[str]:
    terms: list[str] = []
    for token in re.findall(r"[A-Za-z][A-Za-z0-9\-]{3,}", str(title or "")):
        lowered = token.lower()
        if lowered in _STOPWORDS or lowered in terms:
            continue
        terms.append(lowered)
    return terms[:5]


def _catalog_company_id(event: dict, catalog: dict | None) -> str | None:
    company_id = event.get("company_id")
    if company_id:
        return str(company_id)
    label = _norm_text(str(event.get("entity_matched") or ""))
    companies = (catalog or {}).get("companies") or {}
    for candidate_id, row in sorted(companies.items()):
        if not isinstance(row, dict):
            continue
        names = [row.get("name"), *(row.get("tickers") or [])]
        if label and any(_norm_text(str(name)) == label for name in names if name):
            return str(candidate_id)
    return None


def _fetched_records(rows: list[dict], event: dict, as_of: date) -> tuple[list[dict], list[str]]:
    """Convert executor evidence rows into verification records for the same event."""
    event_title = str((event.get("what_when") or {}).get("what") or "")
    event_tokens = _title_tokens(event_title, set())
    entity_text_tokens = set(_norm_text(str(event.get("entity_matched") or "")).split())
    entity_tokens = {token for token in entity_text_tokens if token not in _GENERIC_NAME_TOKENS} or entity_text_tokens
    records: list[dict] = []
    notes: list[str] = []
    for index, row in enumerate(rows):
        record = _normalize_record(row, index, fetched=True)
        if is_boilerplate_or_cover(record["text"]):
            continue
        if record["published"] and record["published"] > as_of:
            notes.append("verification_source_published_after_as_of_excluded")
            continue
        if entity_tokens and not entity_tokens.intersection(_norm_text(record["text"]).split()):
            notes.append("verification_source_entity_mismatch_excluded")
            continue
        if not _same_subject(_title_tokens(record["title"], set()), event_tokens):
            notes.append("verification_source_subject_mismatch_excluded")
            continue
        records.append(record)
    return records, notes


def acquire_news_verification(*, event: dict, executor, catalog: dict, as_of, remaining_budget: dict) -> dict:
    """Best-effort bounded verification fetch for one assessed news event.

    The injected executor (``ResearchExecutor`` in production, a fake in tests) executes at most one
    discovery/verification request within ``remaining_budget``. A denied or unavailable response
    leaves the event verdict unchanged; accessible independent reporting upgrades corroboration.
    """
    updated = copy.deepcopy(event or {})
    sources = [dict(source) for source in updated.get("sources") or [] if isinstance(source, dict)]
    baseline_verdict = str(updated.get("verdict") or "unknown")
    result = {"event": updated, "verdict": baseline_verdict, "sources": sources, "requests": 0, "error": None}
    if baseline_verdict in {"irrelevant", "stale"}:
        return result
    limit = _request_limit(remaining_budget)
    if limit <= 0:
        result["error"] = "budget_exhausted"
        return result
    as_of_day = _as_of_date(as_of)
    company_id = _catalog_company_id(updated, catalog)
    title = str((updated.get("what_when") or {}).get("what") or "")
    candidate_urls = sorted({str(source.get("url")) for source in sources if source.get("url")})[:3]
    requests = [
        {
            "request_id": f"news_verify_{updated.get('event_key') or 'event'}",
            "source_route": "public_news_rss",
            "company_id": company_id,
            "query_terms": _query_terms(title),
            "source_urls": candidate_urls,
            "max_items": 4,
            "reason": "Verify a discovery news event with accessible original/independent reporting.",
            "expected_evidence": "accessible original article confirming or denying the reported event",
        }
    ][:limit]
    result["requests"] = len(requests)
    try:
        response = executor.execute(requests, catalog or {}, as_of=_as_of_datetime(as_of), company_id=company_id)
    except Exception as exc:  # pylint: disable=broad-exception-caught
        result["error"] = f"{type(exc).__name__}: {exc}"
        return result
    if not isinstance(response, dict):
        result["error"] = f"executor_returned_{type(response).__name__}"
        return result
    error = response.get("error")
    if not error:
        for entry in response.get("ledger") or []:
            if isinstance(entry, dict) and entry.get("status") in {"error", "denied", "unavailable"}:
                error = str(entry.get("error") or entry.get("reason") or entry["status"])
                break
    # A denied/unavailable fetch never contributes verification evidence: no bypass via co-returned rows.
    rows = [] if error else [row for row in response.get("evidence") or [] if isinstance(row, dict)]
    records, notes = _fetched_records(rows, updated, as_of_day)
    fetched_sources = _source_records(records, set())
    merged: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for source in [*sources, *fetched_sources]:
        key = (str(source.get("publisher") or "").lower(), _canonical_url(str(source.get("url") or "")))
        if key in seen:
            continue
        seen.add(key)
        merged.append(source)
    annotated, independent_count, duplicate_present = _annotate_independence(merged)
    conflicting = bool(updated.get("conflict")) or any(record["conflict_marker"] for record in records)
    parsed_dates = [_as_date(source.get("published")) for source in annotated if source.get("published")]
    parsed_dates = [value for value in parsed_dates if value is not None]
    if any(value <= as_of_day for value in parsed_dates):
        freshness = "current"
    elif parsed_dates:
        freshness = "stale"
    else:
        freshness = "unknown"
    verdict = _verdict(issuer_match=bool(updated.get("issuer_match")), freshness=freshness, conflicting=conflicting, independent_count=independent_count, sources=annotated)
    if error and len(fetched_sources) == 0:
        notes.append(f"verification_fetch_failed:{error}")
    updated["sources"] = annotated
    updated["independent_source_count"] = independent_count
    updated["corroboration"] = _corroboration(conflicting, independent_count)
    updated["verdict"] = verdict
    updated["numeric_use_allowed"] = False
    updated["conflict"] = conflicting
    what_when = dict(updated.get("what_when") or {})
    dates = sorted({source["published"] for source in annotated if source.get("published")})
    what_when["dates"] = dates
    what_when["when"] = dates[0] if dates else None
    what_when["freshness"] = freshness
    updated["what_when"] = what_when
    evidence_ids = list(updated.get("evidence_ids") or [])
    for record in records:
        if record["evidence_id"] and record["evidence_id"] not in evidence_ids:
            evidence_ids.append(record["evidence_id"])
    updated["evidence_ids"] = sorted(evidence_ids)
    extra = tuple(notes)
    if verdict in {"verified_event", "single_source"} and baseline_verdict in {"discovery_only", "unknown"}:
        extra = (*extra, "verification_upgraded_with_accessible_source")
    updated["limitations"] = _event_limitations(verdict, freshness, duplicate_present, extra)
    # Refresh enrichment/materiality from any newly fetched records (unknowns stay explicit).
    terms = _identity_terms({"name": updated.get("entity_matched"), "company_id": updated.get("company_id")})
    if "enrichment" not in updated and records:
        title_text = str((updated.get("what_when") or {}).get("what") or "")
        pseudo = (
            [
                {
                    "title": title_text,
                    "text": title_text,
                    "published": None,
                    "publisher": "",
                    "url": "",
                    "evidence_id": "",
                    "conflict_marker": False,
                    "explicit": {},
                }
            ]
            if title_text
            else []
        )
        updated["enrichment"] = _enrichment(pseudo, verdict=verdict, relevance=str(updated.get("relevance") or "contextual"), terms=terms) if pseudo else {}
        updated["enrichment"].pop("_rank", None)
    if records:
        updated["enrichment"] = _refresh_enrichment(updated, records, terms=terms)
    relevance_now = str(updated.get("relevance") or "contextual")
    if updated.get("enrichment"):
        if verdict == "verified_event" and relevance_now == "material":
            updated["enrichment"]["estimated_materiality"] = {"level": "high", "basis": "verified event in a material category", "quantified_effect": None}
        elif verdict in {"single_source", "conflicting"} and relevance_now == "material":
            updated["enrichment"]["estimated_materiality"] = {"level": "medium", "basis": f"{verdict} event in a material category", "quantified_effect": None}
        updated["materiality"] = updated["enrichment"].get("estimated_materiality")
        updated["materiality_level"] = (updated["materiality"] or {}).get("level", "unknown")
        updated["lifecycle_stage"] = updated["enrichment"].get("lifecycle_stage", "unknown")
    updated["materiality_rank"] = _rank_for(verdict, relevance_now, independent_count)
    return {"event": updated, "verdict": verdict, "sources": annotated, "requests": len(requests), "error": error}


# ---------------------------------------------------------------------------
# Public API: bounded material-lead follow-up (Milestone 7.5.5 WP1.3)
# ---------------------------------------------------------------------------

FOLLOWUP_OUTCOME_STATUSES = (
    "lead_identified",
    "verification_attempted",
    "primary_evidence_retrieved",
    "independent_corroboration_obtained",
    "material_development_confirmed",
    "claim_contradicted",
    "access_restricted",
    "insufficient_evidence",
)

FOLLOWUP_FAILURE_REASONS = (
    "genuinely_unavailable",
    "accessible_but_not_acquired",
    "publisher_access_limitation",
    "missing_source_routing",
    "entity_or_relevance_classification_failure",
    "insufficient_economic_applicability_evidence",
)

_PRIMARY_SOURCE_IDS = frozenset({"sec_edgar", "issuer_ir", "issuer_press_release", "federal_register", "federal_reserve", "ecb", "eia", "ecb_releases"})
_PRIMARY_SOURCE_PUBLISHERS = {
    "sec_edgar": "SEC EDGAR",
    "issuer_ir": "Official issuer investor relations",
    "issuer_press_release": "Official issuer investor relations",
    "federal_register": "Federal Register",
}


def _lead_view(lead: dict) -> dict:
    lead = lead if isinstance(lead, dict) else {}
    what_when = lead.get("what_when") if isinstance(lead.get("what_when"), dict) else {}
    enrichment = lead.get("enrichment") if isinstance(lead.get("enrichment"), dict) else {}
    materiality = lead.get("materiality") if isinstance(lead.get("materiality"), dict) else {}
    title = str(what_when.get("what") or lead.get("title") or lead.get("headline") or "")
    event_key = str(lead.get("event_key") or lead.get("canonical_event_id") or lead.get("event_id") or lead.get("case_id") or lead.get("item_id") or "")
    return {
        "event_key": event_key,
        "title": title,
        "published": what_when.get("when") or lead.get("published_at") or lead.get("published") or lead.get("announcement_date"),
        "verdict": str(lead.get("verdict") or ""),
        "relevance": str(lead.get("relevance") or ""),
        "materiality_classification": str(lead.get("materiality_classification") or materiality.get("classification") or enrichment.get("materiality_classification") or ""),
        "materiality_level": str(lead.get("materiality_level") or materiality.get("level") or (enrichment.get("estimated_materiality") or {}).get("level") or ""),
        "sources": [dict(source) for source in (lead.get("sources") or []) if isinstance(source, dict)],
    }


def _lead_is_material(view: dict) -> bool:
    if view["relevance"] == "material":
        return True
    if view["materiality_classification"] in {"potential_important_lead", "verified_material_event"}:
        return True
    if view["materiality_level"] in {"high", "medium"}:
        return True
    return bool(_MATERIAL_EVENT_RE.search(view["title"]))


def _prepare_candidate(raw: dict) -> dict:
    candidate = copy.deepcopy(raw) if isinstance(raw, dict) else {}
    source_id = str(candidate.get("source_id") or "")
    if not (candidate.get("publisher") or candidate.get("source")) and source_id in _PRIMARY_SOURCE_PUBLISHERS:
        candidate["publisher"] = _PRIMARY_SOURCE_PUBLISHERS[source_id]
    return candidate


def _candidate_tier(record: dict, source_id: str, domains: set[str]) -> str:
    if source_id in _PRIMARY_SOURCE_IDS:
        return "primary"
    return _source_tier(record.get("publisher") or "", record.get("url") or "", domains)


def _verified_issuer_ir_url(url: str, terms: dict) -> bool:
    """An issuer-IR URL counts as verified only when it demonstrably belongs to the issuer."""
    host = _host(url)
    if not host or host in _DISCOVERY_DOMAINS or any(_host_is(host, domain) for domain in _DISCOVERY_DOMAINS):
        return False
    if terms.get("domains") and any(_host_is(host, domain) for domain in terms["domains"]):
        return True
    if host.startswith(("ir.", "investor.", "investors.")):
        return True
    return any(len(token) >= 4 and token in host for token in terms.get("tokens") or [])


def follow_up_material_lead(
    *,
    lead: dict,
    identity: dict,
    as_of,
    primary_evidence: list[dict] | None = None,
    corroborating_evidence: list[dict] | None = None,
    executor=None,
    http=None,
    cik: str | int | None = None,
    issuer_ir_url: str | None = None,
    catalog: dict | None = None,
    remaining_budget: dict | None = None,
    max_attempts: int = 3,
    offline: bool = False,
) -> dict:
    """Bounded targeted follow-up for one assessed discovery-only material lead (WP1.3).

    Attempts, within ``max_attempts`` routes, to recover substantive primary evidence through
    supplied/cached evidence, the existing SEC/IR acquisition helper (via ``http``), or one
    bounded injected-executor request. A headline is never promoted on its own: only a
    retrieved, accessible, issuer-validated primary document dated at or before ``as_of``
    (entity + subject/body + timing + primary tier) can reach ``material_development_confirmed``.
    An accessible denial from validated evidence yields ``claim_contradicted``. Missing
    evidence stays ``insufficient_evidence``/``access_restricted`` with explicit failure
    reasons; it is never confirmed.

    Offline behaviour: this function performs no network I/O itself and never constructs a
    live client. When ``offline`` is true callers pass cached evidence or a cache-backed
    ``http``/executor; an ``OfflineViolation`` raised by such a client is recorded per route
    as ``offline_cache_miss``/``accessible_but_not_acquired`` instead of being retried live.

    The outcome ladder distinguishes every status in ``FOLLOWUP_OUTCOME_STATUSES``; the result
    is deterministic and idempotent for identical inputs (inputs are never mutated).
    """
    lead_copy = copy.deepcopy(lead) if isinstance(lead, dict) else {}
    view = _lead_view(lead_copy)
    as_of_day = _as_of_date(as_of)
    terms = _identity_terms(identity or {})
    terms["company_id"] = (identity or {}).get("company_id") or lead_copy.get("company_id")
    budget = max(0, min(int(max_attempts or 0), 6))
    attempts: list[dict] = []
    supporting_primary: list[dict] = []
    corroborating: list[dict] = []
    contradicting: list[dict] = []
    rejection_reasons: list[str] = []
    publisher_blocked = False
    offline_miss = False
    operational_primary_search = False
    lead_source_keys = {(str(source.get("publisher") or "").lower(), _canonical_url(str(source.get("url") or ""))) for source in view["sources"]}
    validation_event = lead_copy if isinstance(lead_copy.get("what_when"), dict) else {"what_when": {"what": view["title"], "when": view["published"]}}

    def _record_attempt(route: str, raw: dict, record: dict, level: str, reason: str) -> None:
        attempt = {
            "route": route,
            "status": "accepted_primary" if level == "primary" else "accepted_corroborating" if level == "corroborating" else "rejected",
            "reason": reason,
            "evidence_id": record.get("evidence_id") or raw.get("evidence_id") or raw.get("document_id") or raw.get("item_id") or None,
            "url": record.get("url") or raw.get("url") or raw.get("canonical_url") or None,
            "publisher": record.get("publisher") or raw.get("publisher") or None,
            "source_id": raw.get("source_id") or None,
            "source_tier": _candidate_tier(record, str(raw.get("source_id") or ""), set(terms.get("domains") or [])),
            "published": record["published"].isoformat() if record.get("published") else None,
        }
        key = (attempt["route"], attempt["evidence_id"], attempt["url"], attempt["status"], attempt["reason"])
        if key not in {(row.get("route"), row.get("evidence_id"), row.get("url"), row.get("status"), row.get("reason")) for row in attempts}:
            attempts.append(attempt)

    def _validate_candidates(raw_rows: list[dict], route: str, *, fetched: bool = False) -> None:
        for index, raw in enumerate(raw_rows or []):
            if not isinstance(raw, dict):
                continue
            prepared = _prepare_candidate(raw)
            record = _normalize_record(prepared, index, fetched=fetched)
            # Supplied cached/acquired evidence is accessible only when explicitly marked
            # accessible (or fetched); a bare headline copy never qualifies.
            if route == "supplied_evidence_pool" and str(prepared.get("source_id") or "") not in _PRIMARY_SOURCE_IDS:
                explicit = prepared.get("accessible")
                if explicit is None:
                    record["accessible"] = False
            level, reason = _validate_primary_record(record, validation_event, terms=terms, as_of=as_of_day)
            tier = _candidate_tier(record, str(prepared.get("source_id") or ""), set(terms.get("domains") or []))
            if level in {"primary", "corroborating"} and tier == "primary":
                level = "primary"
            elif level == "primary":
                level = "corroborating"
            _record_attempt(route, prepared, record, level, reason)
            if level == "rejected":
                rejection_reasons.append(reason)
                continue
            summary = {
                "evidence_id": record["evidence_id"] or prepared.get("document_id") or prepared.get("item_id") or None,
                "url": record["url"] or None,
                "publisher": record["publisher"] or record["provider"] or None,
                "published": record["published"].isoformat() if record["published"] else None,
                "source_id": prepared.get("source_id") or None,
                "source_tier": tier,
            }
            is_denial = bool(record["conflict_marker"] or _DENIAL_RE.search(record["text"]))
            if is_denial:
                contradicting.append({**summary, "denial": True})
            elif level == "primary":
                supporting_primary.append(summary)
            else:
                key = (str(summary["publisher"] or "").lower(), _canonical_url(str(summary["url"] or "")))
                if key not in lead_source_keys:
                    corroborating.append(summary)

    def _spend_route() -> bool:
        nonlocal budget
        if budget <= 0:
            return False
        budget -= 1
        return True

    pool_rows = [row for row in (primary_evidence or []) if isinstance(row, dict)]
    corr_rows = [row for row in (corroborating_evidence or []) if isinstance(row, dict)]
    if (pool_rows or corr_rows) and _spend_route():
        _validate_candidates(pool_rows, "supplied_evidence_pool")
        _validate_candidates(corr_rows, "supplied_corroborating_pool")

    primary_routes_configured = bool(http is not None or executor is not None or cik or issuer_ir_url)
    if http is not None and budget > 0:
        budget -= 1
        if budget >= 0:  # bounded SEC/IR acquisition step (one route spend)
            try:
                from .event_sources import acquire_primary_evidence_candidates

                ir_url = issuer_ir_url
                if ir_url and not _verified_issuer_ir_url(ir_url, terms):
                    attempts.append(
                        {
                            "route": "issuer_ir",
                            "status": "rejected",
                            "reason": "issuer_ir_url_not_verified_for_issuer",
                            "url": ir_url,
                            "evidence_id": None,
                            "publisher": None,
                            "source_id": "issuer_ir",
                            "source_tier": "unknown",
                            "published": None,
                        }
                    )
                    rejection_reasons.append("issuer_ir_url_not_verified_for_issuer")
                    ir_url = None
                outcome = acquire_primary_evidence_candidates(http=http, cik=cik, issuer_ir_url=ir_url, as_of=as_of_day.isoformat(), max_filings=10, max_excerpts=3)
                for route_row in outcome.get("routes") or []:
                    status = str(route_row.get("status") or "")
                    if status == "offline_cache_miss":
                        offline_miss = True
                    if status in {"access_restricted", "missing_entitlement", "discontinued_endpoint"}:
                        publisher_blocked = publisher_blocked or status != "discontinued_endpoint"
                    if status in {"operational", "operational_with_limitations", "insufficient_coverage"} and int(route_row.get("http_successes") or 0) > 0:
                        operational_primary_search = True
                    attempts.append(
                        {
                            "route": str(route_row.get("route") or "primary_route"),
                            "status": status or "unknown",
                            "reason": str(route_row.get("error") or status or "primary_route_completed"),
                            "evidence_id": None,
                            "url": route_row.get("url"),
                            "publisher": None,
                            "source_id": route_row.get("source_id"),
                            "source_tier": "primary",
                            "published": None,
                            "http_attempts": route_row.get("http_attempts"),
                            "http_successes": route_row.get("http_successes"),
                            "item_count": route_row.get("item_count"),
                        }
                    )
                _validate_candidates(list(outcome.get("items") or []), "primary_route")
            except OfflineViolation as exc:
                offline_miss = True
                attempts.append(
                    {
                        "route": "primary_route",
                        "status": "offline_cache_miss",
                        "reason": f"OfflineViolation: {str(exc)[:160]}",
                        "evidence_id": None,
                        "url": None,
                        "publisher": None,
                        "source_id": None,
                        "source_tier": "primary",
                        "published": None,
                    }
                )
            except Exception as exc:  # pylint: disable=broad-exception-caught
                attempts.append(
                    {
                        "route": "primary_route",
                        "status": "temporary_provider_failure",
                        "reason": f"{type(exc).__name__}: {str(exc)[:160]}",
                        "evidence_id": None,
                        "url": None,
                        "publisher": None,
                        "source_id": None,
                        "source_tier": "primary",
                        "published": None,
                    }
                )

    if executor is not None and budget > 0:
        budget -= 1
        company_id = _catalog_company_id(lead_copy, catalog) or terms.get("company_id")
        candidate_urls = sorted({str(source.get("url")) for source in view["sources"] if source.get("url")})[:3]
        requests = [
            {
                "request_id": f"news_followup_{view['event_key'] or 'lead'}",
                "source_route": "public_news_rss",
                "company_id": company_id,
                "query_terms": _query_terms(view["title"]),
                "source_urls": candidate_urls,
                "max_items": 4,
                "reason": "Bounded follow-up for a potentially material discovery-only lead: recover accessible primary or independent evidence.",
                "expected_evidence": "accessible primary document or independent reporting confirming or denying the lead",
            }
        ]
        try:
            response = executor.execute(requests, catalog or {}, as_of=_as_of_datetime(as_of), company_id=company_id)
            error = None
            if isinstance(response, dict):
                error = response.get("error")
                if not error:
                    for entry in response.get("ledger") or []:
                        if isinstance(entry, dict) and entry.get("status") in {"error", "denied", "unavailable", "access_restricted", "missing_entitlement"}:
                            error = str(entry.get("error") or entry.get("reason") or entry["status"])
                            publisher_blocked = publisher_blocked or entry["status"] in {"denied", "access_restricted", "missing_entitlement"}
                            break
                rows = [] if error else [row for row in response.get("evidence") or [] if isinstance(row, dict)]
                operational_primary_search = operational_primary_search or not error
                attempts.append(
                    {
                        "route": "executor",
                        "status": "operational" if not error else "access_restricted",
                        "reason": str(error or "executor_completed"),
                        "evidence_id": None,
                        "url": None,
                        "publisher": None,
                        "source_id": None,
                        "source_tier": "unknown",
                        "published": None,
                        "item_count": len(rows),
                    }
                )
                _validate_candidates(rows, "executor", fetched=True)
            else:
                attempts.append(
                    {
                        "route": "executor",
                        "status": "temporary_provider_failure",
                        "reason": f"executor_returned_{type(response).__name__}",
                        "evidence_id": None,
                        "url": None,
                        "publisher": None,
                        "source_id": None,
                        "source_tier": "unknown",
                        "published": None,
                    }
                )
        except OfflineViolation as exc:
            offline_miss = True
            attempts.append(
                {
                    "route": "executor",
                    "status": "offline_cache_miss",
                    "reason": f"OfflineViolation: {str(exc)[:160]}",
                    "evidence_id": None,
                    "url": None,
                    "publisher": None,
                    "source_id": None,
                    "source_tier": "unknown",
                    "published": None,
                }
            )
        except Exception as exc:  # pylint: disable=broad-exception-caught
            attempts.append(
                {
                    "route": "executor",
                    "status": "temporary_provider_failure",
                    "reason": f"{type(exc).__name__}: {str(exc)[:160]}",
                    "evidence_id": None,
                    "url": None,
                    "publisher": None,
                    "source_id": None,
                    "source_tier": "unknown",
                    "published": None,
                }
            )

    # Deduplicate accepted evidence by identity while preserving deterministic order.
    def _dedup(rows: list[dict]) -> list[dict]:
        seen: set[tuple[str, str]] = set()
        out: list[dict] = []
        for row in rows:
            key = (str(row.get("evidence_id") or ""), _canonical_url(str(row.get("url") or "")))
            if key in seen:
                continue
            seen.add(key)
            out.append(row)
        return out

    supporting_primary = _dedup(supporting_primary)
    corroborating = _dedup(corroborating)
    contradicting = _dedup(contradicting)
    material_lead = _lead_is_material(view)
    contradictory_primary = any(row.get("source_tier") == "primary" for row in contradicting)
    if supporting_primary and material_lead:
        outcome_status = "material_development_confirmed"
        failure_reasons: list[str] = []
    elif contradicting and not supporting_primary:
        outcome_status = "claim_contradicted"
        failure_reasons = []
    elif supporting_primary:
        outcome_status = "primary_evidence_retrieved"
        failure_reasons = ["insufficient_economic_applicability_evidence"]
    elif corroborating:
        outcome_status = "independent_corroboration_obtained"
        failure_reasons = ["insufficient_economic_applicability_evidence"]
    elif publisher_blocked or offline_miss:
        outcome_status = "access_restricted"
        failure_reasons = []
    else:
        outcome_status = "insufficient_evidence"
        failure_reasons = []

    if outcome_status in {"access_restricted", "insufficient_evidence"}:
        if publisher_blocked:
            failure_reasons.append("publisher_access_limitation")
        if offline_miss:
            failure_reasons.append("accessible_but_not_acquired")
        if not primary_routes_configured and not supporting_primary:
            failure_reasons.append("missing_source_routing")
            if not any(row.get("source_tier") == "primary" for row in supporting_primary + corroborating) and rejection_reasons:
                failure_reasons.append("accessible_but_not_acquired")
        if operational_primary_search and not supporting_primary and not corroborating and not rejection_reasons:
            failure_reasons.append("genuinely_unavailable")
        if any(reason in rejection_reasons for reason in ("issuer_ownership_not_validated_entity_mismatch", "subject_mismatch", "timing_mismatch_beyond_primary_evidence_window")):
            failure_reasons.append("entity_or_relevance_classification_failure")
        if not failure_reasons:
            failure_reasons.append("accessible_but_not_acquired" if rejection_reasons else "missing_source_routing")
        failure_reasons = [reason for reason in FOLLOWUP_FAILURE_REASONS if reason in failure_reasons]

    access_restricted_attained = outcome_status == "access_restricted" or publisher_blocked or offline_miss
    insufficient_attained = outcome_status in {"insufficient_evidence", "access_restricted"} or (
        outcome_status == "primary_evidence_retrieved" and "insufficient_economic_applicability_evidence" in failure_reasons
    )
    ladder = {
        "lead_identified": bool(view["event_key"] or view["title"]),
        "verification_attempted": bool(attempts),
        "primary_evidence_retrieved": bool(supporting_primary),
        "independent_corroboration_obtained": bool(corroborating),
        "material_development_confirmed": outcome_status == "material_development_confirmed",
        "claim_contradicted": outcome_status == "claim_contradicted",
        "access_restricted": bool(access_restricted_attained),
        "insufficient_evidence": bool(insufficient_attained),
    }
    statuses_attained = [status for status in FOLLOWUP_OUTCOME_STATUSES if ladder[status]]

    upgraded_event = None
    if supporting_primary and isinstance(lead_copy.get("what_when"), dict):
        raw_primary = [row for row in (primary_evidence or []) if isinstance(row, dict)]
        raw_primary.extend(row for row in (corroborating_evidence or []) if isinstance(row, dict))
        primary_urls = {_canonical_url(str(row.get("url") or "")) for row in supporting_primary}
        selected = [row for row in raw_primary if _canonical_url(str(_prepare_candidate(row).get("url") or _prepare_candidate(row).get("source_url") or "")) in primary_urls]
        if selected:
            upgraded_event, _upgrade_attempts = _apply_primary_evidence(lead_copy, selected, terms=terms, as_of=as_of_day)

    evidence_ids = sorted({str(row["evidence_id"]) for row in [*supporting_primary, *corroborating, *contradicting] if row.get("evidence_id")})
    followup_id = "NEWS_FOLLOWUP_" + hashlib.sha256(f"{view['event_key']}|{as_of_day.isoformat()}|{','.join(evidence_ids)}|{outcome_status}".encode()).hexdigest()[:12]
    reasons: list[str] = []
    if supporting_primary:
        reasons.append("validated_accessible_primary_evidence_at_or_before_as_of")
    if contradicting and not supporting_primary:
        reasons.append("validated_accessible_evidence_denies_the_lead")
    if outcome_status == "insufficient_evidence":
        reasons.append("no_validated_primary_evidence_retrieved; headline_not_promoted")
    return {
        "schema": "m7_5_5_material_lead_followup_v1",
        "followup_id": followup_id,
        "lead_event_key": view["event_key"] or None,
        "lead_title": view["title"] or None,
        "lead_verdict": view["verdict"] or None,
        "lead_material": material_lead,
        "as_of": as_of_day.isoformat(),
        "offline": bool(offline),
        "outcome_status": outcome_status,
        "statuses_attained": statuses_attained,
        "ladder": ladder,
        "failure_reasons": failure_reasons,
        "primary_failure_reason": failure_reasons[0] if failure_reasons else None,
        "reasons": reasons,
        "attempts": attempts,
        "evidence_ids": evidence_ids,
        "primary_evidence": supporting_primary,
        "corroborating_evidence": corroborating,
        "contradicting_evidence": contradicting,
        "contradictory_primary_evidence_found": bool(contradictory_primary),
        "upgraded_event": upgraded_event,
        "promoted": bool(upgraded_event and str(upgraded_event.get("verdict") or "") == "verified_event"),
        "numeric_use_allowed": False,
        "limitations": [
            "a discovery headline is never promoted without a validated accessible primary document dated at or before as_of",
            "missing evidence stays insufficient/access-restricted and is never treated as confirmation",
            "repeated reports of the same underlying announcement are not independent corroboration",
        ],
    }


def accessible_evidence_pool_from_cases(cases: list[dict]) -> list[dict]:
    """Return accessible, non-discovery input items from benchmark-style cases (cached pool)."""
    pool: list[dict] = []
    for case in cases or []:
        if not isinstance(case, dict):
            continue
        item = case.get("input_item") if isinstance(case.get("input_item"), dict) else case
        if isinstance(item, dict) and item.get("accessible") and not item.get("discovery_only"):
            pool.append(copy.deepcopy(item))
    return pool


def reevaluate_material_leads(
    *,
    cases: list[dict],
    evidence_pool: list[dict] | None = None,
    identities_by_ticker: dict[str, dict] | None = None,
    as_of,
    offline: bool = True,
) -> dict:
    """Re-evaluate discovery-only material benchmark leads without changing frozen labels.

    Selects cases whose frozen expectation is material but not substantive-supported,
    rebuilds each lead through the deterministic news assessment, then runs the bounded
    follow-up against the supplied cached evidence pool. Inputs are never mutated and
    expected labels are copied verbatim into the result for audit comparison.
    """
    identities_by_ticker = identities_by_ticker or {}
    pool = copy.deepcopy(evidence_pool or [])
    results: list[dict] = []
    for case in cases or []:
        if not isinstance(case, dict):
            continue
        expected = case.get("expected") if isinstance(case.get("expected"), dict) else {}
        is_discovery_material = bool(expected.get("expected_material")) and not bool(expected.get("expected_substantive"))
        if not is_discovery_material:
            continue
        ticker = str(case.get("ticker") or "")
        identity = dict(identities_by_ticker.get(ticker) or {})
        if not identity:
            identity = {"company_id": ticker or None, "ticker": ticker or None, "tickers": [ticker] if ticker else []}
        item = case.get("input_item") if isinstance(case.get("input_item"), dict) else {}
        assessment = assess_news_evidence(items=[copy.deepcopy(item)], identity=identity, as_of=as_of)
        lead_events = [event for event in assessment.get("events") or [] if str(event.get("verdict") or "") != "irrelevant"]
        lead = (
            lead_events[0]
            if lead_events
            else {"event_key": str(case.get("case_id") or ""), "title": str(item.get("title") or ""), "verdict": "discovery_only", "relevance": "material" if is_discovery_material else ""}
        )
        followup = follow_up_material_lead(lead=lead, identity=identity, as_of=as_of, primary_evidence=pool, max_attempts=2, offline=offline)
        results.append(
            {
                "case_id": case.get("case_id"),
                "ticker": ticker or None,
                "duplicate_group": case.get("duplicate_group"),
                "expected_material": bool(expected.get("expected_material")),
                "expected_substantive": bool(expected.get("expected_substantive")),
                "expected_event_kind": expected.get("expected_event_kind"),
                "outcome_status": followup["outcome_status"],
                "statuses_attained": followup["statuses_attained"],
                "failure_reasons": followup["failure_reasons"],
                "primary_failure_reason": followup["primary_failure_reason"],
                "evidence_ids": followup["evidence_ids"],
                "primary_evidence": followup["primary_evidence"],
                "attempt_count": len(followup["attempts"]),
                "followup_id": followup["followup_id"],
            }
        )
    summary: dict[str, int] = {}
    for row in results:
        summary[row["outcome_status"]] = summary.get(row["outcome_status"], 0) + 1
    return {
        "schema": "m7_5_5_material_lead_reevaluation_v1",
        "as_of": _as_of_date(as_of).isoformat(),
        "offline": bool(offline),
        "benchmark_labels_unchanged": True,
        "case_count": len(results),
        "summary_by_outcome": summary,
        "cases": results,
        "limitations": [
            "frozen benchmark labels are copied verbatim and never modified by follow-up",
            "offline reevaluation uses only the supplied cached evidence pool; absence of a cached primary document is reported, not fabricated",
        ],
    }


__all__ = [
    "FOLLOWUP_FAILURE_REASONS",
    "FOLLOWUP_OUTCOME_STATUSES",
    "NEWS_VERDICTS",
    "SOURCE_TIERS",
    "accessible_evidence_pool_from_cases",
    "acquire_news_verification",
    "assess_events_with_evidence",
    "assess_news_evidence",
    "deduplicate_events",
    "filter_material_events",
    "follow_up_material_lead",
    "rank_material_events",
    "reevaluate_material_leads",
]
