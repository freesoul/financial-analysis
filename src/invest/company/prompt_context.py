"""Compact, provenance-preserving prompt context for company research roles (Milestone 7.3.5 B2/B3).

The pre-7.3.5 prompt serialized the full verbose context JSON and truncated it at 14,000 characters. Because
evidence appeared first, the facts/metrics/guidance/conditions sections were silently cut off and only a
first-N slice of evidence reached the seven research roles. This module builds a compact representation that:

- keeps the structured facts (current + a columnar benchmark-history table) FIRST, then metrics, conditions,
  guidance/segments and peer candidates, then the selected evidence;
- deduplicates identical excerpts; deduplicates repeated metadata (one ``sources`` table for repeated
  document/URL strings instead of a full URL/locator on every item);
- replaces long canonical evidence ids in the prompt with short request-scoped references (``E1``, ``E2`` …);
  the deterministic, reversible mapping is kept server-side and resolved back to canonical ids before citation
  validation (the model never reconstructs original identifiers);
- selects evidence deterministically by kind/relevance with document diversity (never a plain first-N cut),
  then adds a small role-specific tail of remaining relevant evidence;
- preserves units, currency, fiscal periods, period metadata, missing-vs-zero (``null``) semantics, indicator
  values/previous values/change/percentile/uncertainty/freshness, market-risk returns (USD/EUR) and a compact
  source table; verbose free-text indicator titles, retrieval notes and per-symbol source metadata are reduced
  to the compact provenance kept here (the full conditions report remains available to Python-side analysis),
  and the prompt states how many evidence items were selected vs total.

The shared context is identical for all seven roles so provider prompt caching still applies to the prefix.
"""

from __future__ import annotations

import json
import re
from typing import Any

from ..artifacts import sha256_text
from ..resources import data_json

# Pure-data role/generic keyword tables live in data/company/role_keywords.json.
_ROLE_KEYWORDS_DATA = data_json("company/role_keywords.json")

DEFAULT_SHARED_BUDGET_CHARS = 22_000
DEFAULT_TAIL_BUDGET_CHARS = 2_800

GENERIC_KEYWORDS = tuple(_ROLE_KEYWORDS_DATA["generic_keywords"])

ROLE_KEYWORDS: dict[str, tuple[str, ...]] = {role: tuple(keywords) for role, keywords in _ROLE_KEYWORDS_DATA["role_keywords"].items()}

_CHARS_RE = re.compile(r"\s*chars\s+(\d+)-(\d+)")


def _norm(value: Any) -> str:
    return str(value or "").lower()


def _parse_doc(record: dict) -> tuple[str, str]:
    """Split a locator into (document title, char range); e.g. '10-K filed ... chars 1-2 matched [...]'."""
    locator = str(record.get("locator") or "")
    locator = locator.split(" matched ", 1)[0].strip()
    match = _CHARS_RE.search(locator)
    if match:
        return locator[: match.start()].strip(), f"{match.group(1)}-{match.group(2)}"
    return locator, ""


def _normalized_evidence_text(text: str) -> str:
    """Whitespace/case-normalized text used only for duplicate detection (originals are kept verbatim)."""
    return " ".join(str(text or "").lower().split())


def _provenance_signature(record: dict) -> tuple[str, ...]:
    """Like-provenance signature: owner, kind, status, period/availability, source and locator.

    Records differing in any of these (independent sources, statuses, periods, owners) are never
    treated as duplicates of one another.
    """
    metadata = record.get("metadata") if isinstance(record.get("metadata"), dict) else {}

    def field(*names: str) -> str:
        for name in names:
            value = record.get(name)
            if value in (None, ""):
                value = metadata.get(name)
            if value not in (None, ""):
                return str(value)
        return ""

    return (
        str(record.get("company_id") or ""),
        str(record.get("kind") or ""),
        field("status"),
        field("period", "period_end", "period_key", "as_of", "available_at"),
        field("publisher", "source_url", "source", "owner", "subject_id"),
        str(record.get("locator") or ""),
    )


def dedupe_evidence(evidence: list[dict]) -> list[dict]:
    """Drop exact normalized-text duplicates within like provenance, preserving first occurrence.

    Deliberately conservative: no containment or fuzzy near-duplicate collapsing across records,
    so independent sources, different statuses/periods/owners, distinct figures and contrary or
    near-identical phrasings are always preserved. Only whitespace/case variants of the *same*
    text under the *same* provenance signature collapse. Records with empty text are always kept
    (their ids/citations may still be distinct).
    """
    seen: set[tuple[tuple[str, ...], str]] = set()
    unique: list[dict] = []
    for record in evidence or []:
        text = str(record.get("text") or record.get("excerpt") or "")
        normalized = _normalized_evidence_text(text)
        if not normalized:
            unique.append(record)
            continue
        key = (_provenance_signature(record), sha256_text(normalized))
        if key in seen:
            continue
        seen.add(key)
        unique.append(record)
    return unique


def compact_facts(facts: dict | None) -> dict:
    """Compact the facts block: current scalars + columnar benchmark history + period metadata."""
    facts = facts or {}
    out: dict[str, Any] = {}
    periods = facts.get("_metric_periods")
    if periods:
        out["periods"] = periods
    scalars = {k: v for k, v in facts.items() if k not in {"benchmark_history", "_metric_periods", "_evidence_ids"}}
    out["current"] = scalars
    history = facts.get("benchmark_history") or []
    if history:
        columns: list[str] = []
        for row in history:
            for metric in row.get("metrics") or {}:
                if metric not in columns:
                    columns.append(metric)
        out["history"] = {
            "columns": ["period_end", *columns],
            "rows": [[row.get("period_end")] + [(row.get("metrics") or {}).get(m) for m in columns] for row in history],
        }
    return out


_MACRO_INDICATOR_FIELDS = tuple(_ROLE_KEYWORDS_DATA["macro_indicator_fields"])


def _compact_indicator(indicator: dict) -> dict:
    """Keep the indicator's numeric/uncertainty/freshness facts, dropping verbose metadata and notes."""
    compact = {field: indicator[field] for field in _MACRO_INDICATOR_FIELDS if field in indicator}
    freshness = indicator.get("freshness")
    if isinstance(freshness, dict):
        compact["freshness"] = {key: freshness[key] for key in ("period_end", "age_days", "stale") if key in freshness}
    uncertainty = indicator.get("uncertainty")
    if isinstance(uncertainty, dict):
        compact["uncertainty"] = {key: uncertainty[key] for key in ("low", "high", "median", "basis") if key in uncertainty}
    return compact


def compact_conditions(conditions: dict | None) -> dict:
    """Compact the conditions block: keep numeric/percentile/band facts, drop verbose indicator metadata."""
    conditions = conditions or {}
    out: dict[str, Any] = {}
    for key in (
        "as_of",
        "region",
        "risk_bands",
        "condition_ids",
        "sector_resolution",
        "sector_requested",
        "conditions_status",
        "conditions_unavailable_reason",
        "conditions_stale_series",
        "conditions_source",
        "event_duration",
    ):
        if conditions.get(key) not in (None, [], {}):
            out[key] = conditions[key]
    macro = conditions.get("macro_summary") or {}
    compact_macro: dict[str, Any] = {}
    for key, value in macro.items():
        if isinstance(value, dict) and value and all(isinstance(item, dict) for item in value.values()):
            compact_macro[key] = {name: _compact_indicator(indicator) for name, indicator in value.items()}
        else:
            compact_macro[key] = value
    if compact_macro:
        out["macro_summary"] = compact_macro
    market_risk = conditions.get("market_risk") or {}
    if market_risk:
        proxies: dict[str, Any] = {}
        for name, proxy in (market_risk.get("proxies") or {}).items():
            if isinstance(proxy, dict):
                proxies[name] = {
                    field: proxy[field]
                    for field in (
                        "status",
                        "observation_date",
                        "sessions",
                        "returns_usd_proxy",
                        "returns_eur",
                        "drawdown_from_peak",
                        "realized_volatility_20d_pct",
                        "latest_fx_usd_per_eur",
                        "history_sufficient_for_3y_percentile",
                    )
                    if field in proxy
                }
            else:
                proxies[name] = proxy
        compact_risk = {
            key: market_risk[key]
            for key in (
                "region",
                "proxy_count",
                "valid_proxy_count",
                "basket_equal_weight_6m_usd_proxy_return",
                "basket_average_20d_realized_vol_pct",
                "basket_average_drawdown",
                "sample_quality",
            )
            if key in market_risk
        }
        compact_risk["proxies"] = proxies
        sources = market_risk.get("sources")
        if isinstance(sources, dict):
            compact_risk["sources"] = {
                "provider": sources.get("provider"),
                "retrieved_at": sources.get("retrieved_at"),
                "symbols": sorted(symbol for symbol, info in (sources.get("sources") or {}).items() if isinstance(info, dict) and info.get("source_url")),
            }
        out["market_risk"] = compact_risk
    sector = conditions.get("sector")
    if isinstance(sector, dict) and sector:
        out["sector"] = {key: value for key, value in sector.items() if key != "uncertainty_legacy"}
    return out


def _score(record: dict, keywords: tuple[str, ...]) -> int:
    text = _norm(record.get("text"))
    return sum(text.count(keyword) for keyword in keywords)


def _source_tables(evidence: list[dict]) -> tuple[list[tuple[int, dict, str, str]], dict[str, dict], dict[tuple[str, str], str]]:
    """Build a deduplicated source table and per-item (doc_id, char-range) metadata."""
    docs: dict[str, dict] = {}
    doc_of: dict[tuple[str, str], str] = {}
    prepared: list[tuple[int, dict, str, str]] = []
    for index, record in enumerate(evidence):
        title, chars = _parse_doc(record)
        url = str(record.get("source_url") or record.get("url") or "")
        key = (title, url)
        doc_id = doc_of.get(key)
        if doc_id is None:
            doc_id = f"d{len(docs) + 1}"
            doc_of[key] = doc_id
            docs[doc_id] = {"title": title or str(record.get("kind") or "source")}
            if url:
                docs[doc_id]["url"] = url
        prepared.append((index, record, doc_id, chars))
    return prepared, docs, doc_of


def _item(record: dict, doc_id: str, chars: str, ref: str) -> dict:
    item: dict[str, Any] = {"ref": ref, "source": doc_id, "kind": record.get("kind")}
    if chars:
        item["chars"] = chars
    item["text"] = record.get("text")
    return item


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def build_shared_context(
    company: dict,
    evidence: list[dict],
    facts: dict,
    metrics: dict,
    conditions: dict,
    *,
    budget_chars: int = DEFAULT_SHARED_BUDGET_CHARS,
) -> dict:
    """Build the role-independent compact context shared by every company-research role.

    Returns the context object, its compact JSON, the ref→canonical evidence-id map, selected ids, remaining
    evidence (for role-specific tails) and the source/doc tables needed to render tails consistently.
    """
    unique = dedupe_evidence(evidence)
    prepared, docs, doc_of = _source_tables(unique)
    history_counts = {}
    for _, record, *_ in prepared:
        history_counts[record.get("evidence_id")] = history_counts.get(record.get("evidence_id"), 0) + 1
    base: dict[str, Any] = {
        "company": {
            "id": company.get("company_id"),
            "name": company.get("name"),
            "region": company.get("region"),
            "sector_id": company.get("sector_id"),
        },
        "facts": compact_facts(facts),
        "metrics": metrics or {},
        "guidance": company.get("guidance", []),
        "segments": company.get("segments", []),
        "conditions": compact_conditions(conditions),
        "peer_discovery_candidates": company.get("_peer_candidate_context", []),
        "sources": docs,
    }

    def priority(entry: tuple[int, dict, str, str]):
        index, record, _doc_id, _chars = entry
        kind_bonus = 10 if record.get("kind") == "earnings_release_excerpt" else 0
        return (-(kind_bonus + 2 * _score(record, GENERIC_KEYWORDS)), index)

    ranked = sorted(prepared, key=priority)
    # Diversity: take the best-ranked item from each document first, then fill by relevance.
    first_per_doc: list[tuple[int, dict, str, str]] = []
    rest: list[tuple[int, dict, str, str]] = []
    seen_docs: set[str] = set()
    for entry in ranked:
        if entry[2] not in seen_docs:
            seen_docs.add(entry[2])
            first_per_doc.append(entry)
        else:
            rest.append(entry)

    selected: list[dict] = []
    selected_ids: set[str] = set()
    ref_to_id: dict[str, str] = {}
    for _index, record, doc_id, chars in first_per_doc + rest:
        ref = f"E{len(selected) + 1}"
        candidate_items = [*selected, _item(record, doc_id, chars, ref)]
        candidate = {
            **base,
            "evidence": candidate_items,
            "evidence_selection": {"included": len(candidate_items), "total": len(unique)},
        }
        if selected and len(_dumps(candidate)) > budget_chars:
            continue
        selected = candidate_items
        evidence_id = record.get("evidence_id")
        if evidence_id:
            ref_to_id[ref] = str(evidence_id)
            selected_ids.add(str(evidence_id))

    context = {
        **base,
        "evidence": selected,
        "evidence_selection": {
            "included": len(selected),
            "total": len(unique),
            "note": "deterministically selected for relevance/document-diversity; per-role evidence may follow",
        },
    }
    while len(selected) > 1 and len(_dumps(context)) > budget_chars:
        # Base structured facts alone can exceed the budget; trim the last-selected evidence items and
        # keep the ref map / selected ids consistent with what is actually in the prompt.
        dropped = selected.pop()
        dropped_ref = dropped.get("ref")
        dropped_eid = ref_to_id.pop(dropped_ref, None)
        if dropped_eid is not None:
            selected_ids.discard(dropped_eid)
        context["evidence"] = selected
        context["evidence_selection"]["included"] = len(selected)

    remaining = [record for _, record, *_ in prepared if str(record.get("evidence_id")) not in selected_ids]
    return {
        "context": context,
        "json": _dumps(context),
        "ref_to_id": ref_to_id,
        "selected_ids": selected_ids,
        "remaining": remaining,
        "docs": docs,
        "doc_of": doc_of,
        "total_evidence": len(unique),
    }


def build_role_tail(
    role: str,
    remaining: list[dict],
    *,
    start_index: int,
    doc_of: dict[tuple[str, str], str] | None = None,
    budget_chars: int = DEFAULT_TAIL_BUDGET_CHARS,
) -> tuple[str | None, dict[str, str], int]:
    """Build the role-specific supplementary evidence block (refs continue after the shared prefix)."""
    keywords = ROLE_KEYWORDS.get(role)
    if not keywords or not remaining:
        return None, {}, start_index
    scored: list[tuple[int, int, dict]] = []
    for index, record in enumerate(remaining):
        hits = _score(record, keywords)
        if hits > 0:
            scored.append((-hits, index, record))
    if not scored:
        return None, {}, start_index
    scored.sort()
    # Resolve the document id for tail items from the shared table (or a fresh fallback id).
    doc_of = doc_of or {}
    tail_items: list[dict] = []
    ref_map: dict[str, str] = {}
    next_index = start_index
    for _, index, record in scored:
        title, chars = _parse_doc(record)
        url = str(record.get("source_url") or record.get("url") or "")
        doc_id = doc_of.get((title, url))
        if doc_id is None:
            # A document not present in the shared context (e.g. truncated) gets a stable new id.
            doc_id = f"d{len(doc_of) + 1 + index}"
        ref = f"E{next_index}"
        candidate = {"role_evidence": [*tail_items, _item(record, doc_id, chars, ref)]}
        if tail_items and len(_dumps(candidate)) > budget_chars:
            continue
        tail_items.append(_item(record, doc_id, chars, ref))
        evidence_id = record.get("evidence_id")
        if evidence_id:
            ref_map[ref] = str(evidence_id)
        next_index += 1
    if not tail_items:
        return None, {}, start_index
    return _dumps({"role_evidence": tail_items}), ref_map, next_index


def resolve_evidence_refs(value: Any, ref_to_id: dict[str, str], *, already_canonical: set[str] | None = None) -> Any:
    """Translate short evidence references back to canonical evidence ids in-place before validation.

    ``already_canonical`` guards the (rare) case where a canonical id is itself shaped like a short ref
    (e.g. a test fixture id ``E1``): a citation that is already a valid canonical id is never remapped.
    """
    canonical = already_canonical or set()

    def _resolve(entry: Any) -> Any:
        if not isinstance(entry, str) or entry in canonical:
            return entry
        return ref_to_id.get(entry, entry)

    if isinstance(value, dict):
        for key, item in list(value.items()):
            if key.endswith("evidence_ids") and isinstance(item, list):
                value[key] = [_resolve(entry) for entry in item]
            else:
                resolve_evidence_refs(item, ref_to_id, already_canonical=canonical)
    elif isinstance(value, list):
        for entry in value:
            resolve_evidence_refs(entry, ref_to_id, already_canonical=canonical)
    return value


__all__ = [
    "DEFAULT_SHARED_BUDGET_CHARS",
    "DEFAULT_TAIL_BUDGET_CHARS",
    "GENERIC_KEYWORDS",
    "ROLE_KEYWORDS",
    "build_role_tail",
    "build_shared_context",
    "compact_conditions",
    "compact_facts",
    "dedupe_evidence",
    "resolve_evidence_refs",
]
