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
        "kind": kind,
        "accessible": accessible,
        "conflict_marker": bool(conflict_marker) if conflict_marker is not None else stance in _CONFLICT_STANCES,
        "stance": stance,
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
    return {"names": names, "phrases": phrases, "tokens": sorted(name_tokens), "tickers": tickers, "domains": domains, "label": label}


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


def _event_from_cluster(cluster: list[dict], *, as_of: date, terms: dict) -> dict:
    freshness = _freshness(cluster, as_of)
    conflicting = _conflicting(cluster)
    sources, independent_count, duplicate_present = _annotate_independence(_source_records(cluster, terms["domains"]))
    verdict = _verdict(issuer_match=True, freshness=freshness, conflicting=conflicting, independent_count=independent_count, sources=sources)
    representative = cluster[0]
    event_key = _event_key(terms["label"] or "unknown", representative["published"], representative["title"])
    return {
        "event_key": event_key,
        "company_id": terms.get("company_id"),
        "issuer_match": True,
        "relevance": _relevance(cluster),
        "entity_matched": terms["label"] or None,
        "sources": sources,
        "independent_source_count": independent_count,
        "corroboration": _corroboration(conflicting, independent_count),
        "verdict": verdict,
        "numeric_use_allowed": False,
        "conflict": conflicting,
        "what_when": _what_when(cluster, freshness),
        "evidence_ids": sorted({record["evidence_id"] for record in cluster if record["evidence_id"]}),
        "limitations": _event_limitations(verdict, freshness, duplicate_present),
    }


def _irrelevant_event(record: dict, *, terms: dict, as_of: date, reason: str) -> dict:
    freshness = "stale" if record["published"] and record["published"] > as_of else ("current" if record["published"] else "unknown")
    sources, independent_count, _duplicate = _annotate_independence(_source_records([record], terms["domains"]))
    limitations = _event_limitations("irrelevant", freshness, False, (f"excluded:{reason}",))
    if reason == "issuer_not_matched" and record.get("entity_ambiguous"):
        limitations.append("entity_token_collision_guard_applied")
    return {
        "event_key": _event_key(terms["label"] or "unknown", record["published"], record["title"], suffix=f"excluded-{record['index']}"),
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
        "limitations": limitations,
    }


# ---------------------------------------------------------------------------
# Public API: assessment
# ---------------------------------------------------------------------------


def assess_news_evidence(*, items: list[dict], identity: dict, as_of) -> dict:
    """Assess news records and return deterministic evidence-quality verdicts.

    ``items`` accepts RSS/headline/article records with optional ``title``, ``summary``/``snippet``,
    ``url``/``source_url``, ``publisher``/``source``, ``published``, ``provider``, ``kind`` and
    ``evidence_id``. Accessibility is explicit (``accessible``/``fetched``/``content_available`` or an
    article/release ``kind``); discovery snippets are never promoted on their own.
    """
    as_of_day = _as_of_date(as_of)
    terms = _identity_terms(identity)
    terms["company_id"] = (identity or {}).get("company_id")
    records = [_normalize_record(item, index) for index, item in enumerate(items or []) if isinstance(item, dict)]
    matched: list[dict] = []
    events: list[dict] = []
    for record in records:
        record["boilerplate"] = is_boilerplate_or_cover(record["text"])
        match = {"matched": False, "terms": [], "ambiguous": False} if record["boilerplate"] else _match_entity(record["text"], terms)
        record["entity_ambiguous"] = bool(match["ambiguous"])
        if record["boilerplate"]:
            events.append(_irrelevant_event(record, terms=terms, as_of=as_of_day, reason="boilerplate_or_cover"))
        elif not match["matched"]:
            events.append(_irrelevant_event(record, terms=terms, as_of=as_of_day, reason="issuer_not_matched"))
        else:
            matched.append(record)
    entity_tokens = set(terms["tokens"]) | {ticker.lower() for ticker in terms["tickers"]}
    events.extend(_event_from_cluster(cluster, as_of=as_of_day, terms=terms) for cluster in _cluster_records(matched, entity_tokens))
    events.sort(key=lambda event: (event["what_when"]["when"] or "9999-12-31", event["event_key"]))
    summary = {key: 0 for key in VERDICT_SUMMARY_KEYS.values()}
    for event in events:
        summary[VERDICT_SUMMARY_KEYS[event["verdict"]]] += 1
    return {"events": events, "summary": summary, "limitations": list(_GLOBAL_LIMITATIONS)}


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
    return {"event": updated, "verdict": verdict, "sources": annotated, "requests": len(requests), "error": error}


__all__ = ["NEWS_VERDICTS", "SOURCE_TIERS", "acquire_news_verification", "assess_news_evidence"]
