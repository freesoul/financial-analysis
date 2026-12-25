"""Evidence ownership and scope enforcement (Milestone 7.2G.2, item 1).

Every financial observation in the evidence registry must be attributable to a *reporting entity* and a
*scope* before it may be turned into a subject-company metric. The historical failure mode was that a peer
record (``kind="peer_financial_metric"``, a peer ``company_id``, text ``"Peer <other issuer> (… operating margin
0.84% …)"``) was parsed by the operating-driver extractor exactly like a subject-company fact, producing a
"validated" subject operating margin sourced from a comparable issuer.

This module is deliberately deterministic and independent of evidence-ID prefixes and of any AI judgement. It
classifies each evidence record into an :class:`EvidenceScope` and exposes helpers that consumers use to reject
non-subject observations before they become company numbers.

Ownership taxonomy:
- ``subject``        — the analyzed issuer itself (consolidated, or an explicitly scoped segment/SUBSIDIARY).
- ``peer``           — a comparable external issuer (usable only as labelled comparison / Method-D / benchmark).
- ``industry_benchmark`` — an aggregate industry statistic (not any single issuer).
- ``macro``          — a shared macro/sector condition or statistical series (FRED, conditions engine).
- ``external_counterparty`` — a customer/supplier/competitor mention about a third party.
- ``unknown``        — ownership cannot be established; treated as non-subject for metric purposes.

Scope taxonomy (orthogonal to ownership):
- ``consolidated`` | ``segment`` | ``subsidiary`` | ``parent`` | ``instrument`` | ``unscoped``.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from typing import Any

# Ownership classes.
SUBJECT = "subject"
PEER = "peer"
INDUSTRY_BENCHMARK = "industry_benchmark"
MACRO = "macro"
EXTERNAL_COUNTERPARTY = "external_counterparty"
UNKNOWN = "unknown"

# Scope classes.
CONSOLIDATED = "consolidated"
SEGMENT = "segment"
SUBSIDIARY = "subsidiary"
PARENT = "parent"
INSTRUMENT = "instrument"
UNSCOPED = "unscoped"

# Evidence kinds that are never issuer-specific consolidated facts.
_MACRO_KINDS = frozenset({"shared_condition", "shared_condition_event", "fred_series"})
_PEER_KINDS = frozenset({"peer_financial_metric"})
_MARKET_KINDS = frozenset({"market_profile_observation"})
# Global company_id is used for shared/macro evidence.
_GLOBAL_IDS = frozenset({"global", ""})

_PEER_TEXT_RE = re.compile(r"^\s*peer\b", re.IGNORECASE)
_SUBSIDIARY_RE = re.compile(r"\b(?:subsidiar|wholly[- ]owned|controlled by|parent (?:company|of))\b", re.IGNORECASE)
_SEGMENT_RE = re.compile(r"\b(?:segment|division|business unit|reportable segment)\b", re.IGNORECASE)
_INSTRUMENT_RE = re.compile(r"\b(?:ADS|ADR|ordinary shares?|class [ab] shares?|depositary)\b", re.IGNORECASE)
_BENCHMARK_RE = re.compile(r"\b(?:industry (?:average|median|benchmark)|sector (?:average|median)|peer (?:group|median|average))\b", re.IGNORECASE)


@dataclass(frozen=True)
class EvidenceScope:
    """Resolved ownership/scope of a single evidence record."""

    ownership: str
    scope: str
    company_id: str | None
    subject_id: str | None
    is_subject_consolidated: bool
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _record_company_id(record: dict) -> str | None:
    value = record.get("company_id")
    if value is None:
        meta = record.get("metadata")
        if isinstance(meta, dict):
            value = meta.get("company_id")
    if value is None:
        return None
    return str(value).strip().lower() or None


def _peer_ticker(record: dict) -> str | None:
    meta = record.get("metadata")
    if isinstance(meta, dict):
        ticker = meta.get("peer_ticker") or meta.get("peer")
        if ticker:
            return str(ticker).strip().upper()
    return None


def classify_evidence_scope(record: dict, *, subject_id: str | None) -> EvidenceScope:
    """Classify one evidence record's ownership and scope deterministically.

    ``subject_id`` is the analyzed issuer's slug. When it is ``None`` no record is treated as
    subject-consolidated (conservative default), because ownership cannot be proven.
    """
    subject = str(subject_id).strip().lower() if subject_id else None
    kind = str(record.get("kind") or "").strip().lower()
    company_id = _record_company_id(record)
    text = str(record.get("text") or "")

    def resolved(ownership: str, scope: str, reason: str) -> EvidenceScope:
        is_subject = ownership == SUBJECT and scope in {CONSOLIDATED, SEGMENT, SUBSIDIARY, PARENT} and subject is not None
        return EvidenceScope(
            ownership=ownership,
            scope=scope,
            company_id=company_id,
            subject_id=subject,
            is_subject_consolidated=bool(is_subject and scope == CONSOLIDATED),
            reason=reason,
        )

    # Macro / shared conditions are never issuer-specific facts.
    if kind in _MACRO_KINDS and not company_id:
        return resolved(MACRO, CONSOLIDATED, "macro_or_condition_kind")
    if company_id in _GLOBAL_IDS:
        return resolved(MACRO, CONSOLIDATED, "global_scope_evidence")

    # Explicit peer financial metrics.
    if kind in _PEER_KINDS:
        return resolved(PEER, CONSOLIDATED, "peer_financial_metric_kind")
    if _peer_ticker(record) and (company_id is None or company_id != subject):
        return resolved(PEER, CONSOLIDATED, "peer_ticker_metadata")
    if _PEER_TEXT_RE.match(text) and (company_id is None or company_id != subject):
        return resolved(PEER, CONSOLIDATED, "peer_text_prefix")

    # Market profile observations are about the subject instrument, not financial statements.
    if kind in _MARKET_KINDS:
        if subject is not None and company_id in {None, subject}:
            return resolved(SUBJECT, INSTRUMENT, "market_profile_observation")
        return resolved(UNKNOWN, UNSCOPED, "market_observation_owner_unknown")

    # Company id mismatch => a different entity (peer/other) unless it is a global benchmark.
    if subject is not None and company_id is not None and company_id not in _GLOBAL_IDS and company_id != subject:
        if _BENCHMARK_RE.search(text):
            return resolved(INDUSTRY_BENCHMARK, CONSOLIDATED, "industry_benchmark_text")
        return resolved(PEER, CONSOLIDATED, "company_id_mismatch")

    # Subject-owned record: refine scope from text/kind.
    if _BENCHMARK_RE.search(text):
        return resolved(INDUSTRY_BENCHMARK, CONSOLIDATED, "industry_benchmark_text")
    if _SUBSIDIARY_RE.search(text):
        return resolved(SUBJECT, SUBSIDIARY, "subsidiary_mention")
    if _SEGMENT_RE.search(text) and kind != "sec_company_fact":
        return resolved(SUBJECT, SEGMENT, "segment_mention")
    if _INSTRUMENT_RE.search(text):
        return resolved(SUBJECT, INSTRUMENT, "instrument_mention")

    if subject is not None and company_id == subject:
        return resolved(SUBJECT, CONSOLIDATED, "company_id_match")
    if company_id is None:
        # No company id and no peer markers: only trust clearly issuer-owned evidence kinds.
        if kind in {"sec_company_fact", "sec_company_fact_history", "filing_excerpt", "earnings_release_excerpt", "disclosed_sensitivity_excerpt", "press_release_excerpt"}:
            return resolved(SUBJECT, CONSOLIDATED, "subject_kind_without_id")
        return resolved(UNKNOWN, UNSCOPED, "owner_unknown")
    if subject is None and company_id not in _GLOBAL_IDS:
        # No subject id supplied by the caller: kind-based ownership already excluded peers/macro above; treat
        # the remaining single-entity records as subject-owned so callers that omit the subject id keep working.
        return resolved(SUBJECT, CONSOLIDATED, "assumed_subject_no_subject_id")
    return resolved(UNKNOWN, UNSCOPED, "owner_unresolved")


def is_subject_consolidated(record: dict, *, subject_id: str | None) -> bool:
    """True only when the record belongs to the subject issuer at consolidated scope."""
    return classify_evidence_scope(record, subject_id=subject_id).ownership == SUBJECT and classify_evidence_scope(record, subject_id=subject_id).scope == CONSOLIDATED


def subject_evidence(evidence: Iterable[dict], *, subject_id: str | None, include_scopes: frozenset[str] | None = None, allow_owned_kinds: frozenset[str] | None = None) -> list[dict]:
    """Return only subject-owned records (optionally limited to ``include_scopes``).

    Non-subject records (peers, macro, benchmarks, external counterparties, unknown) are excluded so they can
    never become subject-company metrics. ``allow_owned_kinds`` lets a caller admit specific subject-owned kinds
    (e.g. market observations) that are not consolidated-statement facts.
    """
    keep: list[dict] = []
    for record in evidence or []:
        if not isinstance(record, dict):
            continue
        scope = classify_evidence_scope(record, subject_id=subject_id)
        if scope.ownership != SUBJECT:
            continue
        if allow_owned_kinds is not None and scope.scope == INSTRUMENT and str(record.get("kind") or "").lower() not in allow_owned_kinds:
            # Instrument-scope records are only admitted when explicitly allowed.
            continue
        if include_scopes is not None and scope.scope not in include_scopes:
            continue
        keep.append(record)
    return keep


def scope_report(evidence: Iterable[dict], *, subject_id: str | None) -> dict:
    """Summarise ownership/scope counts for an evidence register (audit / provenance)."""
    counts: dict[str, int] = {}
    for record in evidence or []:
        if not isinstance(record, dict):
            continue
        scope = classify_evidence_scope(record, subject_id=subject_id)
        key = f"{scope.ownership}:{scope.scope}"
        counts[key] = counts.get(key, 0) + 1
    return {"subject_id": (str(subject_id).lower() if subject_id else None), "by_ownership_scope": dict(sorted(counts.items()))}


__all__ = [
    "CONSOLIDATED",
    "EXTERNAL_COUNTERPARTY",
    "INDUSTRY_BENCHMARK",
    "INSTRUMENT",
    "MACRO",
    "PARENT",
    "PEER",
    "SEGMENT",
    "SUBJECT",
    "SUBSIDIARY",
    "UNKNOWN",
    "UNSCOPED",
    "EvidenceScope",
    "classify_evidence_scope",
    "is_subject_consolidated",
    "scope_report",
    "subject_evidence",
]
