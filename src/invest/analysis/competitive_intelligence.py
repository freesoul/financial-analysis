"""Evidence-grounded competitive intelligence and structural-disruption mapping.

Pure and offline: names, market facts, moat mechanisms and disruption evidence
come only from supplied evidence text, verified peer rows, structured research
claims and longitudinal operating series. Absence is reported explicitly;
generic risk-factor language is never upgraded to an observed threat, and no
company-specific knowledge is baked into the logic (disruption vocabulary
lives in ``data/analysis/competitive_disruption.json``).
"""

from __future__ import annotations

import math
import re
from typing import Any

from ..resources import data_json

SCHEMA = "competitive_intelligence_v1"
_DATA = data_json("analysis/competitive_disruption.json")
_DIMENSIONS: tuple[str, ...] = tuple(_DATA.get("dimensions") or ())
_TOPICS: list[dict[str, Any]] = list(_DATA.get("topics") or [])
_GENERIC_DIMENSION_TERMS: dict[str, str] = dict(_DATA.get("generic_dimension_terms") or {})
_MARKET_TERMS: dict[str, str] = dict(_DATA.get("market_structure_terms") or {})
_MOAT_MECHANISMS: dict[str, str] = dict(_DATA.get("moat_mechanisms") or {})
_DETERIORATION_TERMS: dict[str, dict[str, str]] = dict(_DATA.get("deterioration_terms") or {})
_GENERIC_RISK_TERMS: tuple[str, ...] = tuple(_DATA.get("generic_risk_terms") or ())

_EXCERPT_LIMIT = 240
_I = re.IGNORECASE
_MONEY_RE = re.compile(
    r"(?P<bound>(?:over|more than|at least|exceeding|exceeded|above|nearly|almost|approximately|around)\s+)?"
    r"(?P<currency>\$|€|£|USD|EUR|GBP|CHF|JPY|SEK|DKK|NOK|AUD|CAD|dollars?|euros?|pounds?)\s*"
    r"(?P<value>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)\s*"
    r"(?P<scale>trillions?|billions?|millions?|thousands?|tn|bn|mn|t|b|m|k)?\b",
    _I,
)
_PERCENT_RE = re.compile(r"(?P<value>\d{1,3}(?:\.\d+)?)\s*(?:%|percent\b)", _I)
_CURRENCY_CODES = {
    "$": "USD",
    "usd": "USD",
    "dollar": "USD",
    "dollars": "USD",
    "€": "EUR",
    "eur": "EUR",
    "euro": "EUR",
    "euros": "EUR",
    "£": "GBP",
    "gbp": "GBP",
    "pound": "GBP",
    "pounds": "GBP",
    "chf": "CHF",
    "jpy": "JPY",
    "sek": "SEK",
    "dkk": "DKK",
    "nok": "NOK",
    "aud": "AUD",
    "cad": "CAD",
}
_SCALE_CODES = {"tn": "trillion", "t": "trillion", "bn": "billion", "b": "billion", "mn": "million", "m": "million", "k": "thousand"}
_GENERIC_NAME_WORDS = {
    "company",
    "companies",
    "business",
    "businesses",
    "products",
    "product",
    "services",
    "service",
    "customers",
    "customer",
    "market",
    "markets",
    "industry",
    "industries",
    "competitor",
    "competitors",
    "competition",
    "substitute",
    "substitutes",
    "alternative",
    "alternatives",
    "technology",
    "technologies",
    "solutions",
    "solution",
    "providers",
    "provider",
    "suppliers",
    "supplier",
    "manufacturers",
    "manufacturer",
    "open",
    "source",
    "internally",
    "developed",
    "emerging",
    "new",
    "entrants",
    "entrant",
    "rivals",
    "rival",
    "others",
    "other",
    "such",
    "as",
    "including",
    "our",
    "the",
    "this",
    "that",
}


def _clean(text: Any, limit: int | None = _EXCERPT_LIMIT) -> str:
    """Collapse whitespace/markup and truncate to a compact excerpt."""
    cleaned = re.sub(r"(?s)<[^>]+>", " ", str(text or ""))
    cleaned = cleaned.replace("\xa0", " ").replace("\u0001", ".")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if limit is not None and len(cleaned) > limit:
        cleaned = cleaned[: limit - 3].rstrip() + "..."
    return cleaned


def _excerpt(text: str, start: int, end: int) -> str:
    lo = max(0, start - 40)
    if lo > 0:
        space = text.find(" ", lo)
        if space != -1 and space < start:
            lo = space + 1
    return _clean(text[lo:end], _EXCERPT_LIMIT)


def _sentence_spans(text: str) -> list[tuple[int, int, str]]:
    protected = re.sub(r"(\d)\.(\d)", lambda m: f"{m.group(1)}\u0001{m.group(2)}", text)
    spans: list[tuple[int, int, str]] = []
    for match in re.finditer(r"[^.!?;]+(?:[.!?;]+|\Z)", protected):
        sentence = match.group(0).replace("\u0001", ".")
        if sentence.strip():
            spans.append((match.start(), match.end(), sentence))
    return spans


def _sentence_context(text: str, index: int, *, before: int = 0, after: int = 0, fallback_before: int = 120, fallback_after: int = 160, clean: bool = False) -> str:
    """Sentence containing ``index`` plus ``before``/``after`` neighbouring sentences."""
    spans = _sentence_spans(text)
    for pos, (start, end, _sentence) in enumerate(spans):
        if start <= index < end:
            joined = " ".join(spans[p][2] for p in range(max(0, pos - before), min(len(spans), pos + after + 1)))
            return _clean(joined, None) if clean else joined
    fallback = text[max(0, index - fallback_before) : index + fallback_after]
    return _clean(fallback, None) if clean else fallback


def _sentence_at(text: str, index: int) -> str:
    return _sentence_context(text, index)


def _sentence_and_next(text: str, index: int) -> str:
    """Sentence containing ``index`` plus only the following sentence."""
    return _sentence_context(text, index, after=1, fallback_after=400, clean=True)


def _adjacent_text(text: str, index: int) -> str:
    """Sentence containing ``index`` plus neighbouring sentences (incremental context)."""
    return _sentence_context(text, index, before=1, after=1, fallback_before=200, fallback_after=400, clean=True)


def _norm_key(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value or "").lower()).strip()


def _evidence_citation(record: dict[str, Any]) -> str | None:
    for key in ("evidence_id", "source_url"):
        value = record.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _source_type(record: dict[str, Any]) -> str:
    kind = str(record.get("kind") or "").lower()
    provider = str(record.get("provider") or record.get("publisher") or "").lower()
    if "peer" in kind:
        return "peer_data"
    if "risk" in kind:
        return "management_assertion"
    if kind in {"filing_excerpt", "sec_filing_excerpt", "annual_report", "10-k", "20-f"} or "filing" in kind or "sec edgar" in provider:
        return "filing_excerpt"
    if any(token in kind for token in ("earnings", "press_release", "company_release")):
        return "management_assertion"
    return "other"


def _is_independent(record: dict[str, Any]) -> bool:
    metadata = record.get("metadata") if isinstance(record.get("metadata"), dict) else {}
    if metadata.get("independent") is True or record.get("independent") is True:
        return True
    kind = str(record.get("kind") or "").lower()
    provider = str(record.get("provider") or record.get("publisher") or "").lower()
    if any(token in kind for token in ("news", "analyst", "third_party", "external")):
        return True
    return any(token in provider for token in ("reuters", "bloomberg", "associated press", "analyst", "independent", "third party", "third-party"))


def _has_specific_fact(text: str) -> bool:
    return bool(re.search(r"\d|[$€£]|%\b", text))


def _is_hypothetical(text: str) -> bool:
    lowered = text.lower()
    if any(term in lowered for term in _GENERIC_RISK_TERMS):
        return True
    return bool(re.search(r"\b(could|may|might|would)\b[^.;]{0,60}\b(decline|pressure|intensify|erode|damage|fail|unable|adversely|materially)\b", lowered))


def _money_normalised(match: re.Match) -> dict[str, Any]:
    currency_raw = str(match.group("currency") or "").strip()
    scale_raw = str(match.group("scale") or "").strip().lower()
    scale = _SCALE_CODES.get(scale_raw, scale_raw)
    if scale.endswith("s") and scale not in {"tn", "bn", "mn"}:
        scale = scale[:-1]
    return {
        "value": float(str(match.group("value")).replace(",", "")),
        "currency": _CURRENCY_CODES.get(currency_raw.lower(), currency_raw.upper()),
        "currency_symbol": currency_raw if currency_raw in {"$", "€", "£"} else None,
        "scale": scale or None,
        "qualifier": _clean(match.group("bound") or "").lower().strip() or None,
    }


_PERIOD_PATTERNS = tuple(
    re.compile(pattern, _I)
    for pattern in (
        r"fiscal year ended[^.;]{0,50}",
        r"year ended[^.;]{0,40}",
        r"(?:fiscal\s+(?:year\s+)?|fy\s*)20\d{2}",
        r"q[1-4]\s*(?:of\s*)?(?:19|20)\d{2}",
        r"(?:19|20)\d{2}\s*q[1-4]",
        r"(?:first|second) half(?: of)?\s*(?:19|20)\d{2}",
        r"(?:in|during|for)\s+(?:19|20)\d{2}",
        r"\b(?:19|20)\d{2}\b",
    )
)


def _period_in(text: str) -> str | None:
    for pattern in _PERIOD_PATTERNS:
        match = pattern.search(text)
        if match:
            return _clean(match.group(0), 80) or None
    return None


def _record_period_text(record: dict[str, Any]) -> str:
    metadata = record.get("metadata") if isinstance(record.get("metadata"), dict) else {}
    for source in (record, metadata):
        for key in ("period_end", "fiscal_period_end", "period", "available_at", "published_at"):
            value = source.get(key)
            if value:
                found = _period_in(str(value)) or re.search(r"(?:19|20)\d{2}", str(value))
                if found:
                    return found.group(0) if hasattr(found, "group") else str(found)
    return ""


def _alias_pattern(alias: str) -> re.Pattern:
    escaped = re.escape(str(alias).strip().lower())
    escaped = escaped.replace(r"\ ", r"[\s\-]+").replace(r"\-", r"[\s\-]+")
    return re.compile(r"(?<![a-z0-9])" + escaped + r"(?![a-z0-9])", _I)


_TOPIC_PATTERNS: dict[str, tuple[re.Pattern, dict[str, re.Pattern], list[tuple[str, re.Pattern]]]] = {}
for _topic in _TOPICS:
    _aliases_sorted = sorted((str(a) for a in _topic.get("aliases") or [] if str(a).strip()), key=len, reverse=True)
    _alias_alt = "|".join(re.escape(a.lower()).replace(r"\ ", r"[\s\-]+").replace(r"\-", r"[\s\-]+") for a in _aliases_sorted)
    _alias_re = re.compile(r"(?<![a-z0-9])(?:" + _alias_alt + r")(?![a-z0-9])", _I) if _alias_alt else re.compile(r"(?!)", _I)
    _dim_patterns: dict[str, re.Pattern] = {}
    for _dim in _DIMENSIONS:
        _terms = ((_topic.get("dimension_terms") or {}).get(_dim) or _GENERIC_DIMENSION_TERMS.get(_dim) or "")
        _dim_patterns[_dim] = re.compile(str(_terms), _I) if _terms else re.compile(r"(?!)", _I)
    _per_alias = [(alias, _alias_pattern(alias)) for alias in _aliases_sorted]
    _TOPIC_PATTERNS[str(_topic.get("id"))] = (_alias_re, _dim_patterns, _per_alias)


def _compile_terms(raw: Any) -> re.Pattern:
    return re.compile(str(raw or r"(?!)"), _I)


_MOAT_PATTERNS = {name: _compile_terms(pattern) for name, pattern in _MOAT_MECHANISMS.items()}
_DETERIORATION_PATTERNS = {
    name: (_compile_terms(spec.get("terms")), _compile_terms(spec.get("decline_terms")))
    for name, spec in _DETERIORATION_TERMS.items()
    if isinstance(spec, dict)
}
_MARKET_PATTERNS = {name: _compile_terms(pattern) for name, pattern in _MARKET_TERMS.items()}


# --- corpus -----------------------------------------------------------------


def _corpus(evidence: Any) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if isinstance(evidence, (list, tuple)):
        records = [item for item in evidence if isinstance(item, dict)]
    elif isinstance(evidence, dict):
        records = [evidence]
    else:
        records = []
    for record in records:
        text = _clean(record.get("text") or record.get("statement") or record.get("excerpt") or "", None)
        if not text:
            continue
        rows.append(
            {
                "evidence_id": _evidence_citation(record),
                "text": text,
                "kind": str(record.get("kind") or ""),
                "provider": str(record.get("provider") or record.get("publisher") or ""),
                "source_type": _source_type(record),
                "independent": _is_independent(record),
                "record": record,
            }
        )
    rows.sort(key=lambda row: (str(row.get("evidence_id") or ""), str(row.get("text") or "")))
    return rows


def _research_items(research: Any) -> list[dict[str, Any]]:
    """Collect claim-like texts from structured research payloads, with citations."""
    items: list[dict[str, Any]] = []

    def add_from(node: Any, depth: int = 0) -> None:
        if depth > 5:
            return
        if isinstance(node, str):
            text = _clean(node, None)
            if len(text) >= 20:
                items.append({"text": text, "evidence_ids": []})
            return
        if isinstance(node, (list, tuple)):
            for child in node:
                add_from(child, depth + 1)
            return
        if not isinstance(node, dict):
            return
        ids: list[str] = []
        for key in ("evidence_ids", "evidence_id", "source_evidence_ids", "citations"):
            raw = node.get(key)
            if isinstance(raw, str) and raw.strip():
                ids.append(raw.strip())
            elif isinstance(raw, (list, tuple)):
                ids.extend(str(v).strip() for v in raw if str(v).strip())
        text_value = node.get("statement") or node.get("text") or node.get("summary") or node.get("description")
        if isinstance(text_value, str) and _clean(text_value, None):
            items.append({"text": _clean(text_value, None), "evidence_ids": sorted(set(ids))})
        for key in ("claims", "segments_and_moat_claims", "segments", "moat", "advantages", "strengths"):
            if key in node:
                add_from(node.get(key), depth + 1)

    if isinstance(research, dict):
        for key in ("segments_and_moat", "business_model"):
            if key in research:
                add_from(research.get(key))
    deduped: dict[tuple[str, tuple[str, ...]], dict[str, Any]] = {}
    for item in items:
        deduped.setdefault((item["text"], tuple(item["evidence_ids"])), item)
    return sorted(deduped.values(), key=lambda item: (item["text"], item["evidence_ids"]))


# --- peer rows ----------------------------------------------------------------


def _basket_category(basket: Any) -> str | None:
    name = re.sub(r"[^a-z0-9]+", "_", str(basket or "").lower()).strip("_")
    aliases = {
        "a": "direct_competitors",
        "direct_competitors": "direct_competitors",
        "direct_operating_competitors": "direct_competitors",
        "direct_competitor": "direct_competitors",
        "c": "direct_competitors",
        "segment_peers": "direct_competitors",
        "segment_specific": "direct_competitors",
        "g": "substitutes",
        "adjacent_substitute_businesses": "substitutes",
        "substitutes": "substitutes",
        "substitute_businesses": "substitutes",
        "b": "economic_comparables",
        "economic_comparables": "economic_comparables",
        "economic_analogues": "economic_comparables",
        "valuation_comparables": "economic_comparables",
        "relative_valuation_comparables": "economic_comparables",
        "cost_of_capital_comparables": "economic_comparables",
        "cost_of_capital_peers": "economic_comparables",
        "operating_benchmark_peers": "economic_comparables",
        "business_similarity": "economic_comparables",
        "size_matched": "economic_comparables",
        "growth_similarity": "economic_comparables",
        "capital_intensity_similarity": "economic_comparables",
    }
    return aliases.get(name)


def _peer_ticker(row: Any, fallback: str | None = None) -> str | None:
    if isinstance(row, dict):
        for key in ("ticker", "symbol", "canonical_ticker"):
            value = row.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip().upper()
        listing = row.get("listing")
        if isinstance(listing, dict) and isinstance(listing.get("ticker"), str) and listing["ticker"].strip():
            return listing["ticker"].strip().upper()
    if isinstance(fallback, str) and fallback.strip():
        return fallback.strip().upper()
    return None


def _peer_name(row: Any, ticker: str | None) -> str | None:
    if isinstance(row, dict):
        for key in ("name", "legal_name", "company_name", "canonical_name"):
            value = row.get(key)
            if isinstance(value, str) and value.strip():
                return _clean(value, 120)
    return ticker


def _peer_verified(row: Any, *, from_metrics: bool, explicit_basket: bool) -> bool:
    if not isinstance(row, dict):
        return explicit_basket
    similarity = row.get("economic_similarity") if isinstance(row.get("economic_similarity"), dict) else {}
    if str(similarity.get("verdict") or "") == "fail":
        return False
    if row.get("included") is False:
        return False
    if row.get("hypothesis_only") is True and not (row.get("cik") or row.get("isin") or row.get("lei")):
        return False
    # Structured baskets/metrics may still verify business identity upstream.
    if (
        str(row.get("identity_status") or "") == "unverified_candidate"
        and not (row.get("cik") or row.get("isin") or row.get("lei"))
        and not (from_metrics or explicit_basket)
    ):
        return False
    if row.get("identity_verified") is True or str(row.get("identity_status") or "") == "verified":
        return True
    if row.get("cik") or row.get("isin") or row.get("lei"):
        return True
    if row.get("included") is True or row.get("peer_multiple_eligible") is True or row.get("beta_eligible") is True:
        return True
    if from_metrics:
        return True
    if any(key in row for key in ("revenue_m", "operating_margin", "revenue_cagr", "metrics", "flat_metrics")):
        return True
    return explicit_basket


def _basket_entry_rows(basket_value: Any) -> list[Any]:
    if isinstance(basket_value, (list, tuple)):
        return list(basket_value)
    if isinstance(basket_value, dict):
        rows: list[Any] = []
        for key in ("members", "included", "peers", "companies", "tickers", "eligible", "contributors", "entries"):
            value = basket_value.get(key)
            if isinstance(value, (list, tuple)):
                rows.extend(value)
        if not rows and (basket_value.get("ticker") or basket_value.get("name") or basket_value.get("symbol")):
            rows.append(basket_value)
        return rows
    return []


def _collect_peer_rows(*sources: Any) -> list[dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}

    def add(row: Any, *, basket: str | None, from_metrics: bool) -> None:
        if isinstance(row, str):
            ticker = row.strip().upper() or None
            name = ticker
            row_dict: dict[str, Any] = {}
            if not ticker:
                return
        elif isinstance(row, dict):
            ticker = _peer_ticker(row)
            name = _peer_name(row, ticker)
            row_dict = row
        else:
            return
        if not name and not ticker:
            return
        if not ticker and not name:
            return
        verified = _peer_verified(row_dict, from_metrics=from_metrics, explicit_basket=basket is not None)
        if isinstance(row, str):
            verified = basket is not None or from_metrics
        key = (ticker or _norm_key(name))
        entry = merged.setdefault(key, {"name": _clean(name or ticker or "", 120), "ticker": ticker, "baskets": set(), "verified": False, "row": row_dict, "from_metrics": False})
        if ticker and (not entry.get("ticker")):
            entry["ticker"] = ticker
        if name and _norm_key(name) != _norm_key(entry.get("name")) and len(str(name)) > len(str(entry.get("name") or "")):
            entry["name"] = _clean(name, 120)
        if basket:
            entry["baskets"].add(str(basket))
        for own_basket in row_dict.get("baskets") or []:
            entry["baskets"].add(str(own_basket))
        entry["verified"] = bool(entry["verified"] or verified)
        entry["from_metrics"] = bool(entry.get("from_metrics") or from_metrics)
        if row_dict.get("name") or row_dict.get("legal_name"):
            entry["name"] = _clean(_peer_name(row_dict, ticker) or entry["name"], 120)

    def walk(node: Any, depth: int = 0) -> None:
        if depth > 6:
            return
        if isinstance(node, dict):
            metrics = node.get("peer_metrics")
            if isinstance(metrics, dict):
                for ticker_key, row in metrics.items():
                    if isinstance(row, dict):
                        add({**row, "ticker": row.get("ticker") or ticker_key}, basket=None, from_metrics=True)
            elif isinstance(metrics, (list, tuple)):
                for row in metrics:
                    add(row, basket=None, from_metrics=True)
            candidates = node.get("peer_candidates") or node.get("candidates")
            if isinstance(candidates, (list, tuple)):
                for row in candidates:
                    if isinstance(row, dict):
                        add(row, basket=None, from_metrics=False)
            baskets = node.get("baskets")
            if isinstance(baskets, dict):
                for basket_name, basket_value in baskets.items():
                    for entry in _basket_entry_rows(basket_value):
                        add(entry, basket=str(basket_name), from_metrics=False)
            universes = node.get("eligible_universes")
            if isinstance(universes, dict):
                for basket_name, basket_value in universes.items():
                    for entry in _basket_entry_rows(basket_value):
                        add(entry, basket=str(basket_name), from_metrics=False)
            for key in ("similarity_and_baskets", "peer_economic_intelligence", "peers"):
                if key in node:
                    walk(node.get(key), depth + 1)
        elif isinstance(node, (list, tuple)):
            for child in node:
                walk(child, depth + 1)

    for source in sources:
        if isinstance(source, dict):
            walk(source)
        elif isinstance(source, (list, tuple)):
            for row in source:
                add(row, basket=None, from_metrics=False)
    return sorted(merged.values(), key=lambda item: (_norm_key(item.get("name")), str(item.get("ticker") or "")))


# --- competitor extraction ----------------------------------------------------

_ANNOTATED_RE = re.compile(
    r"(?P<name>[A-Za-z][A-Za-z0-9&.\-']*(?:\s+(?:[A-Z][A-Za-z0-9&.\-']*|of|the|and|&)){0,7}?)\s*"
    r"\((?:[A-Z]{2,20}\s*[:\-]\s*)?(?P<ticker>[A-Z][A-Z0-9.\-]{0,11})\)"
)
_COMPETITOR_TRIGGERS: list[tuple[str, re.Pattern]] = [
    ("emerging_competitors", re.compile(r"\b(?:emerging|new)\s+competitors?\s+(?:include|including|such as|are)\s*[:\-]?\s*", _I)),
    ("emerging_competitors", re.compile(r"\b(?:emerging|new)\s+entrants?\s+(?:include|including|such as|are)\s*[:\-]?\s*", _I)),
    ("open_source_internal_alternatives", re.compile(r"\bopen[\s\-]+source\s+(?:alternatives?|substitutes?|competitors?|products?|software)\s+(?:include|including|such as|from)\s*[:\-]?\s*", _I)),
    ("open_source_internal_alternatives", re.compile(r"\bopen[\s\-]+source\b[^.;]{0,50}?\b(?:such as|including)\s*", _I)),
    (
        "open_source_internal_alternatives",
        re.compile(r"\b(?:internally developed|in[\s\-]+house|internal)\s+(?:alternatives?|substitutes?|tools?|solutions?)\s*(?:include|including|such as|from)?\s*[:\-]?\s*", _I),
    ),
    ("substitutes", re.compile(r"\bsubstitutes?\s+(?:include|including|such as|are)\s*[:\-]?\s*", _I)),
    ("substitutes", re.compile(r"\bsubstitutes?\s+for\b[^.;]{0,60}?\b(?:include|including|such as)\s*", _I)),
    (
        "substitutes",
        re.compile(r"\b(?:substitute|alternative)\s+(?:products?|services?|offerings?|solutions?)\s+(?:include|including|such as|from)\s*", _I),
    ),
    ("substitutes", re.compile(r"\balternatives?\s+to\b[^.;]{0,70}?\b(?:include|including|such as)\s*", _I)),
    ("substitutes", re.compile(r"\bcustomers?\s+(?:could|can|may|might)\s+use\s+", _I)),
    (
        "direct_competitors",
        re.compile(r"\b(?:principal\s+|major\s+)?competitors?\s+(?:include|includes|included|are|were|consist\s+of|including|such as)\s*[:\-]?\s*", _I),
    ),
    ("direct_competitors", re.compile(r"\bcompeting\s+(?:companies|firms|businesses)\s+(?:include|including|such as)\s*", _I)),
    ("direct_competitors", re.compile(r"\bcompetes?\s+(?:primarily\s+)?with\s+", _I)),
    ("direct_competitors", re.compile(r"\bcompetition\s+(?:from|among|includes?)\s+", _I)),
    ("direct_competitors", re.compile(r"\brivals?\s+(?:include|including)\s+", _I)),
    ("direct_competitors", re.compile(r"\bcompetitive\s+landscape\s+(?:includes?|with)\s+", _I)),
]
_NAME_FIRST_RE = re.compile(
    r"(?P<name>[A-Z][A-Za-z0-9&.\-']+(?:\s+(?:[A-Z][A-Za-z0-9&.\-']+|of|the|and|&)){0,6}?)\s+"
    r"(?:is|are)\s+(?:an?\s+|our\s+)?(?P<kind>emerging\s+competitor|new\s+entrant|competitor|substitute|open[\s\-]+source\s+alternative)\b",
    _I,
)


def _valid_name(raw: str) -> str | None:
    name = _clean(re.sub(r"\([^)]*\)", " ", raw), 120).strip(" .,:;\"'")
    # Strip generic substitute/alternative prefixes, e.g. "substitute spreadsheets from Gamma Tools".
    prefix_match = re.match(r"(?:substitute|alternative|competing|rival)\b\s*", name, flags=_I)
    if prefix_match:
        remainder = name[prefix_match.end() :]
        from_match = re.search(r"\bfrom\s+(?=[A-Z])", remainder)
        name = remainder[from_match.end() :] if from_match else remainder
    elif name and name[:1].islower() and " from " in name.lower():
        _, _, after_from = name.partition(" from ")
        if after_from[:1].isupper():
            name = after_from
    name = re.sub(
        r"\s+(?:instead|in|which|that|including|with|for|from|has|have|are|were|is|was|entering|continues|remains)\b.*$",
        "",
        name,
        flags=_I,
    ).strip(" .,:;\"'")
    name = re.sub(r"^(?:such as|including|and|or|the company|our)\s+", "", name, flags=_I).strip(" .,:;\"'")
    if not name or len(name) < 2 or len(name) > 80:
        return None
    words = name.split()
    if len(words) > 8:
        return None
    if words[0].lower() in {"the", "our", "we", "it", "this", "that", "customers", "customer", "competition", "competitors"}:
        # A leading article alone is acceptable only for real multi-word names.
        if words[0].lower() in {"the", "our"} and len(words) < 3:
            return None
        if words[0].lower() not in {"the", "our"}:
            return None
    lowered = {_norm_key(word) for word in words}
    if lowered <= _GENERIC_NAME_WORDS:
        return None
    if _norm_key(name) in {"competition", "competitors", "substitutes", "alternatives", "open source", "our products", "the market"}:
        return None
    for word in words:
        token = word.strip(".,:;\"'()")
        if not token:
            return None
        if token.lower() in {"of", "the", "and", "de", "van", "der", "&"}:
            continue
        if not (token[:1].isupper() or token.isupper() or any(ch.isdigit() for ch in token)):
            return None
    if any(word.lower() in {"could", "would", "instead", "build", "develop", "using", "use"} for word in words):
        return None
    return name


def _split_clause_names(clause: str, *, split_or: bool) -> list[tuple[str, str | None]]:
    annotated: list[tuple[str, str | None]] = []
    masked = clause
    for match in list(_ANNOTATED_RE.finditer(clause)):
        name = _valid_name(match.group("name"))
        if name:
            annotated.append((name, match.group("ticker").upper()))
        masked = masked[: match.start()] + " §name§ " + masked[match.end() :]
    parts: list[tuple[str, str | None]] = list(annotated)
    pattern = r"[,;]|\band\b" + (r"|\bor\b" if split_or else "")
    for part in re.split(pattern, masked, flags=_I):
        if "§name§" in part:
            continue
        ticker = None
        ticker_match = re.search(r"\(([A-Z][A-Z0-9.\-]{0,11})\)", part)
        if ticker_match:
            ticker = ticker_match.group(1).upper()
        name = _valid_name(part)
        if name:
            parts.append((name, ticker))
    return parts[:14]


def _landscape_entry(name: str, ticker: str | None, *, basis: str, source_type: str, evidence_id: str | None, verified: bool) -> dict[str, Any]:
    return {
        "name": name,
        "ticker": ticker,
        "basis": basis,
        "source_type": source_type,
        "evidence_ids": sorted({evidence_id} - {None}) if evidence_id else [],
        "verification_status": "verified" if verified else "unverified",
    }


def _add_landscape(lists: dict[str, list[dict[str, Any]]], category: str, new: dict[str, Any]) -> None:
    bucket = lists.setdefault(category, [])
    key_name = _norm_key(new.get("name")) or _norm_key(new.get("ticker"))
    key_ticker = str(new.get("ticker") or "")
    for existing in bucket:
        existing_key = _norm_key(existing.get("name")) or _norm_key(existing.get("ticker"))
        if existing_key == key_name or (key_ticker and str(existing.get("ticker") or "") == key_ticker):
            existing["evidence_ids"] = sorted(set(existing.get("evidence_ids") or []) | set(new.get("evidence_ids") or []))
            if new.get("ticker") and not existing.get("ticker"):
                existing["ticker"] = new["ticker"]
            rank = {"peer_data": 0, "filing_excerpt": 1, "management_assertion": 2, "other": 3}
            if rank.get(str(new.get("source_type")), 9) < rank.get(str(existing.get("source_type")), 9):
                existing["source_type"] = new["source_type"]
                existing["basis"] = new["basis"]
            if new.get("verification_status") == "verified":
                existing["verification_status"] = "verified"
            return
    bucket.append(new)


def _is_subject(name: str, ticker: str | None, subject_ticker: str | None, subject_name: str | None) -> bool:
    if subject_ticker and ticker and ticker.upper() == subject_ticker.upper():
        return True
    return bool(subject_name and _norm_key(name) == _norm_key(subject_name))


# --- longitudinal series ------------------------------------------------------


def _series_bucket(kind: str) -> str | None:
    key = _norm_key(kind)
    compact = key.replace(" ", "_")
    if "retention" in compact or compact in {"nrr", "grr", "net_retention_rate", "gross_retention_rate"}:
        return "retention"
    if "churn" in compact:
        return "churn"
    if "operating_margin" in compact or "ebit_margin" in compact:
        return "operating_margin"
    if "gross_margin" in compact:
        return "gross_margin"
    if "customer_acquisition_cost" in compact or compact == "cac" or "acquisition_cost" in compact:
        return "customer_acquisition_cost"
    return None


def _period_key(raw: Any) -> str:
    text = str(raw or "")
    quarter = re.search(r"[Qq]([1-4])\D*(20\d{2})", text)
    if quarter:
        return f"{quarter.group(2)}-Q{quarter.group(1)}"
    year = re.search(r"(20\d{2})", text)
    if year:
        return year.group(1)
    return _clean(text, 40)


def _collect_series(operating_drivers: Any, operating_history: Any, corpus: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    series: dict[str, dict[str, Any]] = {}

    def add_point(bucket: str, *, group: str, period_raw: Any, value: Any, evidence_ids: list[str], source_kind: str) -> None:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            return
        period = _period_key(period_raw)
        if not period:
            return
        key = f"{bucket}|{group}"
        bucket_series = series.setdefault(key, {"bucket": bucket, "group": group, "points": {}, "source_kind": source_kind})
        point = bucket_series["points"].setdefault(period, {"period": period, "values": [], "evidence_ids": set()})
        point["values"].append(float(value))
        point["evidence_ids"].update(evidence_ids)

    def walk_drivers(node: Any, depth: int = 0) -> None:
        if depth > 6:
            return
        if isinstance(node, dict):
            kind = node.get("kind") or node.get("metric") or node.get("canonical_metric") or node.get("name")
            bucket = _series_bucket(str(kind or ""))
            if bucket:
                value = node.get("value", node.get("normalized_value"))
                ids = [str(v) for v in (node.get("evidence_ids") or []) if str(v).strip()]
                if node.get("evidence_id"):
                    ids.append(str(node["evidence_id"]))
                group = "|".join(str(node.get(k) or "") for k in ("unit", "accounting_basis", "currency_basis", "basis"))
                add_point(bucket, group=group, period_raw=node.get("period_end") or node.get("period") or node.get("year"), value=value, evidence_ids=ids, source_kind="structured_series")
            for child in node.values():
                walk_drivers(child, depth + 1)
        elif isinstance(node, (list, tuple)):
            for child in node:
                walk_drivers(child, depth + 1)

    walk_drivers(operating_drivers)
    walk_drivers(operating_history)

    # Series containers: {"metric": ..., "points"/"values": [{"period_end":..., "value":...}]}
    def walk_series_containers(node: Any, depth: int = 0) -> None:
        if depth > 6:
            return
        if isinstance(node, dict):
            kind = node.get("metric") or node.get("kind") or node.get("canonical_metric")
            bucket = _series_bucket(str(kind or ""))
            points = node.get("points") or node.get("values") or node.get("observations")
            if bucket and isinstance(points, (list, tuple)):
                group = "|".join(str(node.get(k) or "") for k in ("unit", "accounting_basis", "currency_basis"))
                for point in points:
                    if isinstance(point, dict):
                        ids = [str(v) for v in (point.get("evidence_ids") or []) if str(v).strip()]
                        if point.get("evidence_id"):
                            ids.append(str(point["evidence_id"]))
                        add_point(
                            bucket,
                            group=group,
                            period_raw=point.get("period_end") or point.get("period") or point.get("date"),
                            value=point.get("value"),
                            evidence_ids=ids,
                            source_kind="structured_series",
                        )
            for child in node.values():
                walk_series_containers(child, depth + 1)
        elif isinstance(node, (list, tuple)):
            for child in node:
                walk_series_containers(child, depth + 1)

    walk_series_containers(operating_history)
    walk_series_containers(operating_drivers)

    # Text-derived longitudinal points (two dated evidence records).
    metric_patterns = {
        "retention": re.compile(r"\b(?:net\s+retention|gross\s+retention|retention rate|retention)\b[^.;]{0,70}?(\d{1,3}(?:\.\d+)?)\s*(%|percent)?", _I),
        "churn": re.compile(r"\bchurn(?: rate)?\b[^.;]{0,70}?(\d{1,3}(?:\.\d+)?)\s*(%|percent)?", _I),
        "operating_margin": re.compile(r"\b(?:operating margin|ebit margin)\b[^.;]{0,70}?(\d{1,3}(?:\.\d+)?)\s*(%|percent)?", _I),
        "gross_margin": re.compile(r"\bgross margin\b[^.;]{0,70}?(\d{1,3}(?:\.\d+)?)\s*(%|percent)?", _I),
    }
    for row in corpus:
        text = str(row.get("text") or "")
        record_period = _record_period_text(row.get("record") or {})
        for bucket, pattern in metric_patterns.items():
            for match in pattern.finditer(text):
                sentence = _sentence_at(text, match.start())
                period_text = _period_in(sentence) or record_period
                if not period_text:
                    continue
                try:
                    value = float(match.group(1))
                except ValueError:
                    continue
                unit = "pct" if match.group(2) else "unit_unknown"
                add_point(bucket, group=unit, period_raw=period_text, value=value, evidence_ids=[row["evidence_id"]] if row.get("evidence_id") else [], source_kind="evidence_text_longitudinal")

    normalised: dict[str, dict[str, Any]] = {}
    for key in sorted(series):
        item = series[key]
        points = []
        for period in sorted(item["points"]):
            point = item["points"][period]
            values = sorted(point["values"])
            median_value = values[len(values) // 2] if len(values) % 2 else (values[len(values) // 2 - 1] + values[len(values) // 2]) / 2.0
            points.append({"period": period, "value": median_value, "evidence_ids": sorted(point["evidence_ids"])})
        if points:
            normalised[key] = {"bucket": item["bucket"], "group": item["group"], "source_kind": item["source_kind"], "points": points}
    return normalised


def _longitudinal_assessment(series: dict[str, dict[str, Any]], buckets: tuple[str, ...]) -> tuple[str, list[dict[str, Any]], list[str], str]:
    """Return (observed|not_observed|insufficient, points, evidence_ids, basis)."""
    stable_points: list[dict[str, Any]] = []
    stable_ids: list[str] = []
    for key in sorted(series):
        item = series[key]
        if item["bucket"] not in buckets:
            continue
        points = item["points"]
        if len(points) < 2:
            continue
        first, last = points[0], points[-1]
        delta = float(last["value"]) - float(first["value"])
        bucket = item["bucket"]
        scale_large = max(abs(float(first["value"])), abs(float(last["value"]))) > 2.0
        threshold = 1.0 if scale_large else 0.01
        adverse = False
        if bucket in {"retention", "operating_margin", "gross_margin"}:
            adverse = delta <= -threshold
        elif bucket == "churn":
            adverse = delta >= threshold
        elif bucket == "customer_acquisition_cost":
            adverse = float(first["value"]) != 0 and (float(last["value"]) / float(first["value"]) - 1.0) >= 0.05
        if adverse:
            ids = sorted({eid for point in points for eid in point["evidence_ids"]})
            return "observed", points, ids, f"longitudinal_{item.get('source_kind') or 'series'}_trend"
        stable_points = points
        stable_ids = sorted({eid for point in points for eid in point["evidence_ids"]})
    if stable_points:
        return "not_observed", stable_points, stable_ids, "longitudinal_series_without_adverse_trend"
    return "insufficient_evidence", [], [], "insufficient_longitudinal_evidence"


# --- main builder -------------------------------------------------------------


def build_competitive_intelligence(  # pylint: disable=too-many-branches,too-many-statements,too-many-locals
    evidence,
    *,
    ticker=None,
    name=None,
    peers=None,
    peer_economic_intelligence=None,
    operating_drivers=None,
    research=None,
    operating_history=None,
    as_of=None,
) -> dict:
    """Build a deterministic, evidence-traced competitive intelligence payload.

    See the module docstring for the no-fabrication rules. The result is a
    JSON-serialisable dict with ``schema``/``available`` and the sections
    ``competitive_landscape``, ``market_structure``, ``moat``, ``disruptions``,
    ``assumption_links`` and ``evidence_summary``. No valuation is changed.
    """
    subject_ticker = str(ticker).strip().upper() if ticker else None
    subject_name = str(name).strip() if name else None
    corpus = _corpus(evidence)
    research_items = _research_items(research)
    peer_rows = _collect_peer_rows(peers, peer_economic_intelligence)

    # ---- competitive landscape -------------------------------------------
    landscape_lists: dict[str, list[dict[str, Any]]] = {
        "direct_competitors": [],
        "emerging_competitors": [],
        "substitutes": [],
        "open_source_internal_alternatives": [],
        "economic_comparables": [],
    }
    verified_peer_keys: set[tuple[str, str]] = set()
    for row in peer_rows:
        if not row.get("verified"):
            continue
        peer_name = str(row.get("name") or "")
        peer_ticker = row.get("ticker")
        if _is_subject(peer_name, peer_ticker, subject_ticker, subject_name):
            continue
        verified_peer_keys.add((_norm_key(peer_name), str(peer_ticker or "")))
        categories: set[str] = set()
        for basket in row.get("baskets") or set():
            category = _basket_category(basket)
            if category:
                categories.add(category)
        if not categories and row.get("from_metrics"):
            categories.add("direct_competitors")
        basis_baskets = ", ".join(sorted(str(b) for b in (row.get("baskets") or []))) or "peer_metrics"
        for category in sorted(categories):
            _add_landscape(
                landscape_lists,
                category,
                _landscape_entry(peer_name, peer_ticker, basis=f"verified peer row; basket(s): {basis_baskets}", source_type="peer_data", evidence_id=None, verified=True),
            )

    def peer_verified_for(candidate_name: str, candidate_ticker: str | None) -> bool:
        return (_norm_key(candidate_name), str(candidate_ticker or "")) in verified_peer_keys or any(
            _norm_key(candidate_name) == key_name or (candidate_ticker and candidate_ticker == key_ticker)
            for key_name, key_ticker in verified_peer_keys
        )

    for row in corpus:
        text = str(row.get("text") or "")
        eid = row.get("evidence_id")
        source_type = str(row.get("source_type") or "other")
        # Verified peer-fact records name the peer explicitly.
        for match in re.finditer(r"\bPeer\s+([A-Z][A-Z0-9.\-]{0,11})\s*\(([^)]{2,80})\)", text):
            candidate_ticker = match.group(1).upper()
            candidate_name = _valid_name(match.group(2))
            if candidate_name and not _is_subject(candidate_name, candidate_ticker, subject_ticker, subject_name):
                _add_landscape(
                    landscape_lists,
                    "direct_competitors",
                    _landscape_entry(candidate_name, candidate_ticker, basis=_excerpt(text, match.start(), match.end()), source_type="peer_data", evidence_id=eid, verified=True),
                )
        for category, pattern in _COMPETITOR_TRIGGERS:
            for match in pattern.finditer(text):
                clause_end = len(text)
                for delimiter in (".", ";"):
                    pos = text.find(delimiter, match.end())
                    if pos != -1:
                        clause_end = min(clause_end, pos)
                clause = text[match.end() : clause_end]
                resolved_category = category
                if category == "direct_competitors" and re.search(r"\b(emerging|new entrants?|startups?)\b", clause, _I):
                    resolved_category = "emerging_competitors"
                excerpt = _excerpt(text, match.start(), min(clause_end, match.end() + 240))
                for candidate_name, candidate_ticker in _split_clause_names(clause, split_or=category in {"substitutes", "open_source_internal_alternatives"}):
                    if _is_subject(candidate_name, candidate_ticker, subject_ticker, subject_name):
                        continue
                    _add_landscape(
                        landscape_lists,
                        resolved_category,
                        _landscape_entry(
                            candidate_name,
                            candidate_ticker,
                            basis=excerpt,
                            source_type=source_type,
                            evidence_id=eid,
                            verified=peer_verified_for(candidate_name, candidate_ticker),
                        ),
                    )
        for match in _NAME_FIRST_RE.finditer(text):
            candidate_name = _valid_name(match.group("name"))
            if not candidate_name or _is_subject(candidate_name, None, subject_ticker, subject_name):
                continue
            kind_text = _norm_key(match.group("kind"))
            if "emerging" in kind_text or "entrant" in kind_text:
                category = "emerging_competitors"
            elif "substitute" in kind_text:
                category = "substitutes"
            elif "open" in kind_text:
                category = "open_source_internal_alternatives"
            else:
                category = "direct_competitors"
            _add_landscape(
                landscape_lists,
                category,
                _landscape_entry(candidate_name, None, basis=_excerpt(text, match.start(), match.end()), source_type=source_type, evidence_id=eid, verified=peer_verified_for(candidate_name, None)),
            )

    for category in landscape_lists:
        landscape_lists[category].sort(key=lambda e: (_norm_key(e.get("name")), str(e.get("ticker") or "")))
    landscape_gaps = [
        f"{category}: no names evidenced in supplied evidence or verified peer rows"
        for category in ("direct_competitors", "emerging_competitors", "substitutes", "open_source_internal_alternatives")
        if not landscape_lists.get(category)
    ]
    competitive_landscape = {**landscape_lists, "gaps": landscape_gaps}

    # ---- market structure --------------------------------------------------
    market_findings: list[dict[str, Any]] = []
    market_order = ("addressable_market_size", "market_growth", "concentration", "barriers_to_entry")
    for topic in market_order:
        pattern = _MARKET_PATTERNS.get(topic)
        finding: dict[str, Any] | None = None
        candidates: list[tuple[str, str, str]] = []  # evidence_id, excerpt, sentence
        if pattern is not None:
            for row in corpus:
                text = str(row.get("text") or "")
                for match in pattern.finditer(text):
                    sentence = _sentence_at(text, match.start())
                    candidates.append((str(row.get("evidence_id") or ""), _clean(sentence), sentence))
        candidates.sort()
        for evidence_id, excerpt, sentence in candidates:
            if topic == "barriers_to_entry" and _is_hypothetical(sentence):
                continue
            money = _MONEY_RE.search(sentence)
            percent = _PERCENT_RE.search(sentence)
            entry = {
                "topic": topic,
                "status": "evidenced",
                "value": None,
                "currency": None,
                "scale": None,
                "percent": None,
                "excerpt": excerpt,
                "evidence_ids": sorted({evidence_id} - {""}),
            }
            if topic == "addressable_market_size" and money:
                normalised = _money_normalised(money)
                entry.update({"value": normalised["value"], "currency": normalised["currency"], "scale": normalised["scale"]})
            elif topic in {"market_growth", "concentration"} and percent:
                entry["percent"] = float(percent.group("value"))
                entry["value"] = float(percent.group("value"))
            elif topic == "concentration" and money:
                normalised = _money_normalised(money)
                entry.update({"value": normalised["value"], "currency": normalised["currency"], "scale": normalised["scale"]})
            if topic == "concentration" and re.search(r"\b(we|the company|it)\b[^.;]{0,40}\bmarket share\b|\bmarket share of\b", sentence, _I):
                entry["subject_market_share"] = True
            finding = entry
            break
        if finding is None:
            finding = {"topic": topic, "status": "unavailable", "value": None, "currency": None, "scale": None, "percent": None, "excerpt": None, "evidence_ids": []}
        market_findings.append(finding)
    market_structure: dict[str, Any] = {
        "available": any(f["status"] == "evidenced" for f in market_findings),
        "findings": market_findings,
        "gaps": [f"{f['topic']}: unavailable in supplied evidence" for f in market_findings if f["status"] != "evidenced"],
    }
    for finding in market_findings:
        market_structure[finding["topic"]] = finding

    # ---- longitudinal series + deterioration -------------------------------
    series = _collect_series(operating_drivers, operating_history, corpus)
    deterioration_specs: tuple[tuple[str, tuple[str, ...]], ...] = (
        ("retention_churn_decline", ("retention", "churn")),
        ("pricing_pressure", ()),
        ("commoditization", ()),
        ("competitor_growth", ()),
        ("margin_compression", ("operating_margin", "gross_margin")),
        ("rising_acquisition_retention_costs", ("customer_acquisition_cost",)),
    )

    def text_deterioration(indicator: str) -> tuple[str, list[str], str | None, list[str]]:
        spec = _DETERIORATION_PATTERNS.get(indicator)
        observed: list[tuple[str, str]] = []
        stable: list[tuple[str, str]] = []
        generic: list[tuple[str, str]] = []
        relevant: list[tuple[str, str]] = []
        competitor_names = {_norm_key(e.get("name")) for bucket in landscape_lists.values() for e in bucket if e.get("name")}
        competitor_tickers = {str(e.get("ticker")) for bucket in landscape_lists.values() for e in bucket if e.get("ticker")}
        for row in corpus:
            text = str(row.get("text") or "")
            eid = str(row.get("evidence_id") or "")
            for _start, _end, sentence in _sentence_spans(text):
                lowered = sentence.lower()
                hit = False
                if spec is not None:
                    terms_re, decline_re = spec
                    hit = bool(terms_re.search(sentence) and decline_re.search(sentence))
                if indicator == "competitor_growth" and not hit:
                    has_competitor = any(name in _norm_key(sentence) for name in competitor_names if name) or any(
                        re.search(rf"\b{re.escape(ticker)}\b", sentence) for ticker in competitor_tickers if ticker
                    )
                    hit = bool(has_competitor and re.search(r"\b(grew|gained|market share gains?|revenue growth)\b", lowered) and _has_specific_fact(sentence))
                if not hit:
                    continue
                relevant.append((eid, _clean(sentence)))
                if re.search(r"\b(no|not|without)\b[^.;]{0,30}\b(decline|pressure|compression|erosion|deterioration)\b|remained stable|remained flat|expanded|improved\b", lowered):
                    stable.append((eid, _clean(sentence)))
                elif _is_hypothetical(sentence) and not re.search(r"\b(declined|fell|compressed|contracted|increased|rose|grew|was|were|reported)\b[^.;]{0,40}\d", lowered):
                    generic.append((eid, _clean(sentence)))
                elif re.search(r"\b(declin\w*|fell|fall\w*|compress\w*|contract\w*|intensifi\w*|increas\w*|rising|rose|grew|gained|deteriorat\w*)\b", lowered):
                    observed.append((eid, _clean(sentence)))
        for bucket_list, status in ((observed, "observed"), (stable, "not_observed"), (generic, "insufficient_evidence")):
            if bucket_list:
                bucket_list.sort()
                ids = sorted({eid for eid, _exc in bucket_list if eid})
                excerpt = bucket_list[0][1]
                basis = {"observed": "evidence_text_explicit_direction", "not_observed": "evidence_text_no_adverse_direction", "insufficient_evidence": "generic_risk_language_only"}[status]
                return status, ids, excerpt, basis
        ids = sorted({eid for eid, _exc in relevant if eid})
        excerpt = min(relevant)[1] if relevant else None
        return "insufficient_evidence", ids, excerpt, "relevant_mention_without_direction" if relevant else "no_relevant_evidence"

    deterioration: list[dict[str, Any]] = []
    for indicator, buckets in deterioration_specs:
        long_status, points, long_ids, long_basis = ("insufficient_evidence", [], [], "no_longitudinal_series")
        if buckets:
            long_status, points, long_ids, long_basis = _longitudinal_assessment(series, buckets)
        text_status, text_ids, text_excerpt, text_basis = text_deterioration(indicator)
        if long_status == "observed":
            status, evidence_ids, excerpt, basis = "observed", long_ids, text_excerpt, long_basis
            if not excerpt and points:
                excerpt = _clean(f"{indicator} longitudinal values: " + ", ".join(f"{p['period']}={p['value']}" for p in points), _EXCERPT_LIMIT)
        elif text_status == "observed":
            status, evidence_ids, excerpt, basis = "observed", text_ids, text_excerpt, text_basis
        elif long_status == "not_observed":
            status, evidence_ids, excerpt, basis = "not_observed", long_ids, text_excerpt, long_basis
            if not excerpt and points:
                excerpt = _clean(f"{indicator} longitudinal values: " + ", ".join(f"{p['period']}={p['value']}" for p in points), _EXCERPT_LIMIT)
        elif text_status == "not_observed":
            status, evidence_ids, excerpt, basis = "not_observed", text_ids, text_excerpt, text_basis
        else:
            status = "insufficient_evidence"
            evidence_ids = sorted(set(text_ids) | set(long_ids))
            excerpt = text_excerpt
            basis = text_basis if text_basis != "no_relevant_evidence" else long_basis
        deterioration.append(
            {
                "indicator": indicator,
                "status": status,
                "evidence_ids": evidence_ids,
                "excerpt": excerpt,
                "basis": basis,
                "values": points or [],
                "limitations": [] if status != "insufficient_evidence" else ["insufficient evidence to determine whether this deterioration indicator is present"],
            }
        )
    deterioration_by_indicator = {row["indicator"]: row for row in deterioration}
    observed_indicators = [row["indicator"] for row in deterioration if row["status"] == "observed"]

    # ---- moat ----------------------------------------------------------------
    counter_by_mechanism: dict[str, set[str]] = {name: set() for name in _MOAT_MECHANISMS}
    counter_map = {
        "network_effects": ("competitor_growth",),
        "switching_costs": ("retention_churn_decline", "competitor_growth"),
        "brand_and_pricing_power": ("pricing_pressure", "commoditization", "margin_compression"),
        "scale_economies": ("margin_compression",),
        "proprietary_technology_and_ip": ("commoditization",),
        "data_advantages": ("commoditization",),
        "distribution_and_installed_base": ("competitor_growth",),
        "recurring_contracts_and_lock_in": ("retention_churn_decline",),
    }
    for mechanism, indicators in counter_map.items():
        for indicator in indicators:
            counter_by_mechanism[mechanism].update(deterioration_by_indicator[indicator]["evidence_ids"])

    moat_groups: dict[tuple[str, str], dict[str, Any]] = {}

    def record_moat(mechanism: str, *, excerpt: str, evidence_ids: list[str], independent: bool, sentence: str) -> None:
        negated = False
        lowered = sentence.lower()
        # Negation immediately around the mechanism term in this sentence.
        term_match = _MOAT_PATTERNS[mechanism].search(sentence)
        if term_match:
            window_before = lowered[max(0, term_match.start() - 60) : term_match.start()]
            negated = bool(re.search(r"\b(no|not|low|weak|limited|minimal|little)\b[^.;]*$", window_before)) or bool(
                re.search(r"\b(easily|readily)\b[^.;]{0,30}\b(switch|switched|replaced)\b", lowered)
            )
        if negated:
            counter_by_mechanism[mechanism].update(evidence_ids)
            return
        specific = _has_specific_fact(sentence)
        hypothetical = _is_hypothetical(sentence)
        status = "evidenced" if (independent or specific) and not hypothetical else "management_assertion"
        key = (mechanism, status)
        group = moat_groups.setdefault(
            key,
            {
                "mechanism": mechanism,
                "status": status,
                "description": _clean(excerpt),
                "excerpt": _clean(excerpt),
                "basis": "independent_or_specific_factual_disclosure" if status == "evidenced" else "company_narrative_or_generic_risk_language",
                "evidence_ids": [],
                "counter_evidence_ids": [],
            },
        )
        group["evidence_ids"] = sorted(set(group["evidence_ids"]) | set(evidence_ids))
        if _clean(excerpt) < str(group.get("description") or ""):
            group["description"] = _clean(excerpt)
            group["excerpt"] = _clean(excerpt)

    for row in corpus:
        text = str(row.get("text") or "")
        eid = row.get("evidence_id")
        for mechanism, pattern in _MOAT_PATTERNS.items():
            for match in pattern.finditer(text):
                sentence = _sentence_at(text, match.start())
                record_moat(mechanism, excerpt=sentence, evidence_ids=[eid] if eid else [], independent=bool(row.get("independent")), sentence=sentence)
    for item in research_items:
        text = str(item.get("text") or "")
        for mechanism, pattern in _MOAT_PATTERNS.items():
            for match in pattern.finditer(text):
                sentence = _sentence_at(text, match.start())
                record_moat(mechanism, excerpt=sentence, evidence_ids=list(item.get("evidence_ids") or []), independent=False, sentence=sentence)

    moat_advantages: list[dict[str, Any]] = []
    for key in sorted(moat_groups):
        group = moat_groups[key]
        group["counter_evidence_ids"] = sorted(counter_by_mechanism.get(group["mechanism"], set()) - set(group["evidence_ids"]))
        moat_advantages.append(group)
    evidenced_moat = [row for row in moat_advantages if row["status"] == "evidenced"]
    assertion_moat = [row for row in moat_advantages if row["status"] == "management_assertion"]
    if observed_indicators and evidenced_moat:
        overall_status = "evidenced_advantages_with_observed_deterioration"
        overall_assessment = (
            "Evidenced moat advantages are present, but deterioration was observed for: " + ", ".join(observed_indicators) + ". "
            "Treat the moat as contested rather than durable on this evidence alone."
        )
    elif observed_indicators:
        overall_status = "deterioration_observed_without_evidenced_moat"
        overall_assessment = "Deterioration was observed for: " + ", ".join(observed_indicators) + ", and no evidenced moat advantage was found in the supplied evidence."
    elif evidenced_moat:
        overall_status = "evidenced_moat_present"
        mechanisms = ", ".join(sorted({r["mechanism"] for r in evidenced_moat}))
        overall_assessment = (
            f"Evidenced moat advantages are present ({mechanisms}) and no deterioration "
            "indicator was observed in the supplied evidence."
        )
    elif assertion_moat:
        overall_status = "management_assertion_only"
        overall_assessment = "Moat advantages are present only as management assertions in the supplied evidence; no independent or specifically factual evidence was found, so durability is unproven."
    else:
        overall_status = "insufficient_evidence"
        overall_assessment = "Insufficient evidence: no moat advantage (evidenced or asserted) was found in the supplied evidence."
    moat_section = {
        "advantages": moat_advantages,
        "deterioration_indicators": deterioration,
        "overall_assessment": overall_assessment,
        "overall_status": overall_status,
        "gaps": (["no evidenced moat advantage in supplied evidence"] if not evidenced_moat else [])
        + [f"{row['indicator']}: insufficient_evidence" for row in deterioration if row["status"] == "insufficient_evidence"],
    }

    # ---- disruptions ---------------------------------------------------------
    disruptions: list[dict[str, Any]] = []
    measurable_total = 0
    marketing_total = 0
    for topic in _TOPICS:
        topic_id = str(topic.get("id") or "")
        alias_re, dimension_patterns, per_alias = _TOPIC_PATTERNS.get(topic_id, (re.compile(r"(?!)", _I), {}, []))
        detected_rows = [row for row in corpus if alias_re.search(str(row.get("text") or ""))]
        if not detected_rows:
            continue
        matched_aliases = sorted({alias for alias, pattern in per_alias if any(pattern.search(str(r.get("text") or "")) for r in detected_rows)})
        dimensions: dict[str, Any] = {}
        for dimension in _DIMENSIONS:
            pattern = dimension_patterns.get(dimension)
            notes: list[tuple[str, str]] = []
            note_ids: set[str] = set()
            if pattern is not None:
                for row in detected_rows:
                    text = str(row.get("text") or "")
                    for match in pattern.finditer(text):
                        alias_match = alias_re.search(text)
                        if alias_match is None:
                            break
                        sentence = _sentence_at(text, match.start())
                        if alias_re.search(sentence):
                            notes.append((str(row.get("evidence_id") or ""), _clean(sentence)))
                            if row.get("evidence_id"):
                                note_ids.add(str(row["evidence_id"]))
                        else:
                            window = text[max(0, match.start() - 260) : match.end() + 260]
                            if alias_re.search(window):
                                notes.append((str(row.get("evidence_id") or ""), _excerpt(text, match.start(), match.end() + 200)))
                                if row.get("evidence_id"):
                                    note_ids.add(str(row["evidence_id"]))
            notes_sorted = sorted(set(notes))
            dimensions[dimension] = {
                "status": "evidenced" if notes_sorted else "insufficient_evidence",
                "notes": [excerpt for _eid, excerpt in notes_sorted[:3]],
                "evidence_ids": sorted(note_ids),
            }

        measurable: list[dict[str, Any]] = []
        measurable_sentence_keys: set[tuple[str, str]] = set()
        for row in detected_rows:
            text = str(row.get("text") or "")
            eid = str(row.get("evidence_id") or "")
            spans = _sentence_spans(text)
            for start, _end, sentence in spans:
                if not alias_re.search(sentence) or not re.search(r"\brevenue\b", sentence, _I):
                    continue
                money_matches = list(_MONEY_RE.finditer(sentence))
                if not money_matches:
                    continue
                revenue_positions = [m.start() for m in re.finditer(r"\brevenue\b", sentence, _I)]
                alias_positions = [m.start() for m in alias_re.finditer(sentence)]
                anchors = revenue_positions + alias_positions

                def money_key(money_match: re.Match, _anchors=anchors, _revenue_positions=revenue_positions) -> tuple[int, int]:
                    distance = min((abs(money_match.start() - anchor) for anchor in _anchors), default=9999)
                    after_revenue = 0 if any(money_match.start() >= rpos for rpos in _revenue_positions) else 1
                    return (distance, after_revenue)

                money = min(money_matches, key=money_key)
                normalised = _money_normalised(money)
                combined = _adjacent_text(text, start)
                definition_text = _sentence_and_next(text, start)
                definition_match = re.search(
                    r"\b(includes?|including|consists? of|defined as|represents|comprises?|primarily|bundled)\b",
                    definition_text,
                    _I,
                )
                definition_scope = None
                if definition_match:
                    scope_start = max(0, definition_match.start() - 40)
                    if scope_start > 0:
                        space = definition_text.find(" ", scope_start)
                        if space != -1 and space < definition_match.start():
                            scope_start = space + 1
                    definition_scope = _clean(definition_text[scope_start : definition_match.start() + 240], _EXCERPT_LIMIT)
                lowered_combined = combined.lower()
                if re.search(r"\b(did not|does not|do not|not|no)\b[^.;]{0,50}\b(disclos\w*|stated|specified)\b", lowered_combined) and re.search(
                    r"\b(cannibal\w*|incremental|incrementally)\b", lowered_combined
                ):
                    incremental_status = "not_disclosed"
                elif re.search(r"\bnot cannibal\w*\b|did not cannibal\w*\b|does not cannibal\w*\b", lowered_combined):
                    incremental_status = "incremental"
                elif re.search(r"\bcannibal\w*\b|displac\w* existing revenue|offset by decline", lowered_combined) and re.search(
                    r"\bincremental\b|net new\b", lowered_combined
                ):
                    incremental_status = "mixed"
                elif re.search(r"\bcannibal\w*\b|displac\w* existing revenue|offset by decline", lowered_combined):
                    incremental_status = "cannibalized"
                elif re.search(r"\bincremental\b|net new\b|additional revenue\b", lowered_combined):
                    incremental_status = "incremental"
                else:
                    incremental_status = "not_disclosed"
                caveats: list[str] = []
                if definition_scope and re.search(r"\bbundled\b|includes?\b[^.;]{0,80}\b(other|existing|cloud|licen[cs]e)", definition_scope, _I):
                    caveats.append("definition includes bundled or existing items; measurable revenue may not be stand-alone incremental topic revenue")
                if not definition_scope:
                    caveats.append("definition scope not disclosed in the revenue statement; do not interpret as stand-alone or incremental revenue")
                if incremental_status == "not_disclosed":
                    caveats.append("incremental versus cannibalized split not disclosed")
                measurable_sentence_keys.add((eid, _clean(sentence)))
                measurable.append(
                    {
                        "value": normalised["value"],
                        "currency": normalised["currency"],
                        "currency_symbol": normalised["currency_symbol"],
                        "scale": normalised["scale"],
                        "period": _period_in(sentence),
                        "qualifier": normalised["qualifier"],
                        "evidence_id": eid or None,
                        "excerpt": _clean(sentence),
                        "definition_scope": definition_scope,
                        "incremental_vs_cannibalized": incremental_status,
                        "definition_caveat": "; ".join(caveats),
                        "limitations": caveats,
                    }
                )
        measurable.sort(key=lambda r: (str(r.get("evidence_id") or ""), float(r.get("value") or 0), str(r.get("excerpt") or "")))
        # Deduplicate identical rows.
        seen_rows: set[tuple[Any, ...]] = set()
        deduped_measurable: list[dict[str, Any]] = []
        for item in measurable:
            key = (item.get("evidence_id"), item.get("value"), item.get("currency"), item.get("scale"), item.get("period"), item.get("excerpt"))
            if key not in seen_rows:
                seen_rows.add(key)
                deduped_measurable.append(item)
        measurable = deduped_measurable
        measurable_total += len(measurable)

        marketing: list[dict[str, Any]] = []
        marketing_terms = re.compile(
            r"\b(leading|revolutionary|transformative|world[\s\-]+class|exciting|cutting[\s\-]+edge|game[\s\-]+chang\w*|"
            r"positioned to|tremendous opportunity|huge opportunity)\b",
            _I,
        )
        for row in detected_rows:
            text = str(row.get("text") or "")
            eid = str(row.get("evidence_id") or "")
            for _start, _end, sentence in _sentence_spans(text):
                if alias_re.search(sentence) and marketing_terms.search(sentence) and (eid, _clean(sentence)) not in measurable_sentence_keys:
                    marketing.append({"evidence_id": eid or None, "excerpt": _clean(sentence), "classification": "marketing_assertion"})
        marketing = sorted(
            {(str(m.get("evidence_id") or ""), str(m.get("excerpt") or "")): m for m in marketing}.values(),
            key=lambda m: (str(m.get("evidence_id") or ""), str(m.get("excerpt") or "")),
        )
        marketing_total += len(marketing)

        infrastructure_terms = [_compile_terms(term) for term in (topic.get("infrastructure_terms") or [])] + [_compile_terms(r"\binfrastructure\b")]
        expensed_re = _compile_terms("|".join(re.escape(str(t)) for t in (topic.get("expensed_terms") or [])))
        capitalised_re = _compile_terms("|".join(re.escape(str(t)) for t in (topic.get("capitalised_terms") or [])))
        cost_rows: list[dict[str, Any]] = []
        for row in detected_rows:
            text = str(row.get("text") or "")
            eid = str(row.get("evidence_id") or "")
            for _start, _end, sentence in _sentence_spans(text):
                if not alias_re.search(sentence):
                    continue
                if not any(pattern.search(sentence) for pattern in infrastructure_terms):
                    continue
                has_expensed = bool(expensed_re.search(sentence))
                has_capitalised = bool(capitalised_re.search(sentence))
                treatment = "mixed" if has_expensed and has_capitalised else "expensed" if has_expensed else "capitalised" if has_capitalised else "unknown"
                money = _MONEY_RE.search(sentence)
                normalised = _money_normalised(money) if money else {"value": None, "currency": None, "currency_symbol": None, "scale": None, "qualifier": None}
                cost_rows.append(
                    {
                        "value": normalised["value"],
                        "currency": normalised["currency"],
                        "currency_symbol": normalised["currency_symbol"],
                        "scale": normalised["scale"],
                        "period": _period_in(sentence),
                        "qualifier": normalised["qualifier"],
                        "treatment": treatment,
                        "evidence_id": eid or None,
                        "excerpt": _clean(sentence),
                    }
                )
        cost_rows.sort(key=lambda r: (str(r.get("evidence_id") or ""), str(r.get("excerpt") or "")))
        cost_rows = list({(str(r.get("evidence_id") or ""), str(r.get("excerpt") or "")): r for r in cost_rows}.values())
        treatments = {str(r.get("treatment")) for r in cost_rows if r.get("treatment") != "unknown"}
        if not cost_rows:
            infrastructure_costs: dict[str, Any] = {"available": False, "treatment": "unknown", "status": "insufficient_evidence", "evidence_ids": [], "costs": []}
        else:
            infrastructure_costs = {
                "available": True,
                "treatment": "mixed" if len(treatments) > 1 or "mixed" in treatments else (next(iter(treatments)) if treatments else "unknown"),
                "status": "evidenced",
                "evidence_ids": sorted({str(r.get("evidence_id")) for r in cost_rows if r.get("evidence_id")}),
                "costs": cost_rows,
            }
        disruptions.append(
            {
                "topic": topic_id,
                "label": str(topic.get("label") or topic_id),
                "detected": True,
                "aliases_matched": matched_aliases,
                "evidence_ids": sorted({str(r.get("evidence_id")) for r in detected_rows if r.get("evidence_id")}),
                "dimensions": dimensions,
                "measurable_revenue": measurable,
                "marketing_assertions": marketing,
                "infrastructure_costs": infrastructure_costs,
            }
        )
    disruptions.sort(key=lambda item: str(item.get("topic") or ""))

    # ---- assumption links ----------------------------------------------------
    links: list[dict[str, Any]] = []
    seen_links: set[tuple[Any, ...]] = set()

    def add_link(assumption: str, direction: str, mechanism: str, evidence_ids: list[str], status: str, source_finding: str) -> None:
        ids = sorted({str(v) for v in evidence_ids if str(v).strip()})
        if not ids:
            return
        key = (assumption, direction, mechanism, tuple(ids), status)
        if key in seen_links:
            return
        seen_links.add(key)
        links.append({"assumption": assumption, "direction": direction, "mechanism": mechanism, "evidence_ids": ids, "status": status, "source_finding": source_finding})

    mechanism_assumptions = {
        "network_effects": ("revenue_growth", "terminal_growth"),
        "switching_costs": ("revenue_growth", "ebit_margin"),
        "brand_and_pricing_power": ("ebit_margin", "terminal_roi"),
        "scale_economies": ("ebit_margin", "capex_pct_revenue"),
        "proprietary_technology_and_ip": ("terminal_roi", "ebit_margin"),
        "data_advantages": ("revenue_growth", "terminal_roi"),
        "distribution_and_installed_base": ("revenue_growth", "ebit_margin"),
        "recurring_contracts_and_lock_in": ("revenue_growth", "terminal_growth"),
    }
    for advantage in moat_advantages:
        assumptions = mechanism_assumptions.get(str(advantage.get("mechanism")), ("revenue_growth",))
        status = "evidenced" if advantage.get("status") == "evidenced" else "stress_assumption"
        direction = "support" if advantage.get("status") == "evidenced" else "ambiguous"
        for assumption in assumptions:
            mechanism_text = (
                f"{advantage.get('mechanism')} supports durability of this assumption"
                if status == "evidenced"
                else f"{advantage.get('mechanism')} is asserted but unverified; treat only as a stress-case support"
            )
            add_link(
                assumption,
                direction,
                mechanism_text,
                list(advantage.get("evidence_ids") or []),
                status,
                f"moat:{advantage.get('mechanism')}",
            )
    deterioration_links = {
        "retention_churn_decline": [
            ("revenue_growth", "retention or churn decline reduces recurring revenue durability"),
            ("terminal_growth", "sustained retention decline weakens long-run growth durability"),
        ],
        "pricing_pressure": [("ebit_margin", "pricing pressure compresses realised margin")],
        "commoditization": [
            ("ebit_margin", "commoditization reduces pricing power and margin"),
            ("terminal_roi", "commoditization lowers durable returns on invested capital"),
        ],
        "competitor_growth": [
            ("revenue_growth", "evidenced competitor growth challenges subject revenue growth"),
            ("terminal_growth", "sustained competitor growth challenges terminal growth durability"),
        ],
        "margin_compression": [("ebit_margin", "observed margin compression directly pressures ebit margin")],
        "rising_acquisition_retention_costs": [("ebit_margin", "rising customer acquisition or retention costs pressure ebit margin")],
    }
    for indicator_row in deterioration:
        if indicator_row["status"] != "observed":
            continue
        for assumption, mechanism in deterioration_links.get(str(indicator_row["indicator"]), []):
            add_link(
                assumption,
                "risk",
                mechanism,
                list(indicator_row.get("evidence_ids") or []),
                "evidenced",
                f"deterioration:{indicator_row['indicator']}",
            )
    if landscape_lists.get("direct_competitors") and "competitor_growth" not in observed_indicators:
        ids = sorted({eid for entry in landscape_lists["direct_competitors"] for eid in entry.get("evidence_ids") or []})
        if ids:
            add_link(
                "revenue_growth",
                "ambiguous",
                "named direct competition is evidenced but its growth impact is not quantified in the supplied evidence",
                ids,
                "stress_assumption",
                "competitive_landscape:direct_competitors",
            )
    for finding in market_findings:
        if finding["status"] != "evidenced":
            continue
        if finding["topic"] == "barriers_to_entry":
            add_link(
                "terminal_roi",
                "support",
                "evidenced barriers to entry support durable returns",
                list(finding.get("evidence_ids") or []),
                "evidenced",
                "market_structure:barriers_to_entry",
            )
        elif finding["topic"] == "concentration":
            add_link(
                "terminal_growth",
                "ambiguous",
                "evidenced market concentration may affect long-run growth durability",
                list(finding.get("evidence_ids") or []),
                "stress_assumption",
                "market_structure:concentration",
            )
    for disruption in disruptions:
        topic_id = str(disruption.get("topic") or "")
        for revenue_row in disruption.get("measurable_revenue") or []:
            eid = revenue_row.get("evidence_id")
            if not eid:
                continue
            if revenue_row.get("incremental_vs_cannibalized") == "incremental":
                add_link(
                    "revenue_growth",
                    "support",
                    f"measurable {topic_id} revenue is disclosed as incremental",
                    [str(eid)],
                    "evidenced",
                    f"disruption:{topic_id}:measurable_revenue",
                )
            elif revenue_row.get("incremental_vs_cannibalized") == "cannibalized":
                add_link(
                    "revenue_growth",
                    "risk",
                    f"measurable {topic_id} revenue cannibalizes existing revenue",
                    [str(eid)],
                    "evidenced",
                    f"disruption:{topic_id}:measurable_revenue",
                )
            elif revenue_row.get("incremental_vs_cannibalized") == "mixed":
                add_link(
                    "revenue_growth",
                    "ambiguous",
                    f"measurable {topic_id} revenue is partly incremental and partly cannibalized",
                    [str(eid)],
                    "evidenced",
                    f"disruption:{topic_id}:measurable_revenue",
                )
            else:
                add_link(
                    "revenue_growth",
                    "support",
                    f"measurable {topic_id} revenue is disclosed; incremental versus cannibalized split is not disclosed, so growth support is unverified",
                    [str(eid)],
                    "stress_assumption",
                    f"disruption:{topic_id}:measurable_revenue",
                )
        infra = disruption.get("infrastructure_costs") or {}
        for cost_row in infra.get("costs") or []:
            eid = cost_row.get("evidence_id")
            if not eid:
                continue
            if cost_row.get("treatment") == "capitalised":
                add_link(
                    "capex_pct_revenue",
                    "risk",
                    f"{topic_id} infrastructure investment is capitalised, raising capital intensity",
                    [str(eid)],
                    "evidenced",
                    f"disruption:{topic_id}:infrastructure_cost",
                )
            elif cost_row.get("treatment") == "expensed":
                add_link(
                    "ebit_margin",
                    "risk",
                    f"{topic_id} infrastructure costs are expensed, pressuring current ebit margin",
                    [str(eid)],
                    "evidenced",
                    f"disruption:{topic_id}:infrastructure_cost",
                )
            elif cost_row.get("treatment") == "mixed":
                mixed_mechanism = f"{topic_id} infrastructure costs are partly expensed and partly capitalised"
                add_link("capex_pct_revenue", "risk", mixed_mechanism, [str(eid)], "evidenced", f"disruption:{topic_id}:infrastructure_cost")
                add_link("ebit_margin", "risk", mixed_mechanism, [str(eid)], "evidenced", f"disruption:{topic_id}:infrastructure_cost")
            else:
                add_link(
                    "capex_pct_revenue",
                    "ambiguous",
                    f"{topic_id} infrastructure cost treatment (expensed versus capitalised) is not disclosed",
                    [str(eid)],
                    "stress_assumption",
                    f"disruption:{topic_id}:infrastructure_cost",
                )
        dims = disruption.get("dimensions") or {}
        for dimension, assumption, direction, mechanism in (
            ("competition", "terminal_roi", "risk", f"{topic_id} competitive pressure may erode durable returns"),
            ("regulation", "revenue_growth", "risk", f"{topic_id} regulation may constrain revenue growth"),
            ("productivity", "ebit_margin", "support", f"{topic_id} productivity gains may support ebit margin"),
            ("product_differentiation", "terminal_roi", "risk", f"{topic_id} weakening product differentiation may erode durable returns"),
        ):
            dim = dims.get(dimension) or {}
            if dim.get("status") == "evidenced" and dim.get("evidence_ids"):
                add_link(assumption, direction, mechanism, list(dim["evidence_ids"]), "stress_assumption", f"disruption:{topic_id}:{dimension}")
    links.sort(key=lambda link: (str(link.get("assumption")), str(link.get("direction")), str(link.get("mechanism")), str(link.get("status")), link.get("evidence_ids") or []))

    # ---- summary -------------------------------------------------------------
    topics_detected = sorted(str(d.get("topic")) for d in disruptions)
    limitations: list[str] = []
    if not corpus:
        limitations.append("no usable evidence records were supplied; all findings are explicit gaps, not neutral assumptions")
    missing_id_count = sum(1 for row in corpus if not row.get("evidence_id"))
    if missing_id_count:
        limitations.append(f"{missing_id_count} evidence record(s) had no evidence_id or source_url and therefore contribute excerpts without a citable evidence_id")
    if any(row["status"] == "insufficient_evidence" and row.get("basis") == "generic_risk_language_only" for row in deterioration):
        limitations.append("generic risk-factor language was found for some deterioration indicators and was not treated as a current material threat")
    if measurable_total and any(
        row.get("incremental_vs_cannibalized") == "not_disclosed" for d in disruptions for row in d.get("measurable_revenue") or []
    ):
        limitations.append("some measurable topic revenue rows do not disclose the incremental versus cannibalized split or a complete definition scope")
    if marketing_total:
        limitations.append("marketing assertions about disruption topics were recorded separately from measurable revenue")
    limitations.append("assumption_links are traceability mappings only and do not change any valuation assumption")
    limitations.append("names are taken only from supplied evidence text or verified peer rows; absence of a name is a gap, not evidence of no competition")
    kind_counts: dict[str, int] = {}
    for row in corpus:
        key = str(row.get("kind") or "unspecified")
        kind_counts[key] = kind_counts.get(key, 0) + 1
    evidence_summary = {
        "evidence_count": len(corpus),
        "counts": {
            "evidence_records": len(corpus),
            "direct_competitors": len(landscape_lists.get("direct_competitors") or []),
            "emerging_competitors": len(landscape_lists.get("emerging_competitors") or []),
            "substitutes": len(landscape_lists.get("substitutes") or []),
            "open_source_internal_alternatives": len(landscape_lists.get("open_source_internal_alternatives") or []),
            "economic_comparables": len(landscape_lists.get("economic_comparables") or []),
            "moat_advantages": len(moat_advantages),
            "moat_evidenced": len(evidenced_moat),
            "moat_management_assertion": len(assertion_moat),
            "deterioration_observed": len(observed_indicators),
            "topics_detected": len(topics_detected),
            "measurable_revenue_rows": measurable_total,
            "marketing_assertions": marketing_total,
            "assumption_links": len(links),
        },
        "by_kind": {key: kind_counts[key] for key in sorted(kind_counts)},
        "topics_detected": topics_detected,
        "undetected_topics": sorted(str(t.get("id")) for t in _TOPICS if str(t.get("id")) not in topics_detected),
        "limitations": limitations,
    }
    available = bool(
        any(landscape_lists.get(category) for category in landscape_lists)
        or market_structure.get("available")
        or moat_advantages
        or disruptions
        or links
    )
    return {
        "schema": SCHEMA,
        "available": available,
        "subject": {"ticker": subject_ticker, "name": subject_name, "as_of": str(as_of) if as_of is not None else None},
        "competitive_landscape": competitive_landscape,
        "market_structure": market_structure,
        "moat": moat_section,
        "disruptions": disruptions,
        "assumption_links": links,
        "evidence_summary": evidence_summary,
    }
