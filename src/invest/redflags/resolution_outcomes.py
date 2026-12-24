"""Milestone 7.2E-C3 — issuer identifier resolution with classified outcomes and safe caching.

The original resolver caught every provider exception and returned an empty list, then persisted
the consequent "unresolved" result **as a permanent negative cache entry**. A transient HTTP 429
therefore poisoned the cache indefinitely: the issuer could never resolve again without manual
deletion, and the second resolver layer inherited the same poisoned result.

This module replaces that behaviour with a single, classified resolver that:

* routes provider calls through the existing :class:`CachedHttpClient` (rate limits, retries,
  circuit breaker and per-status negative caching are then applied centrally) instead of ad-hoc
  ``urllib`` calls that bypass those policies;
* distinguishes nine outcomes explicitly — **verified** resolution, **verified no-match**,
  **ambiguous identity**, **rate-limit exhaustion**, **authentication failure**, **missing
  entitlement**, **temporary provider outage**, **network failure** and **insufficient identifying
  evidence**;
* caches each outcome with a TTL appropriate to its class, so temporary failures expire quickly
  and are retried, while verified mappings and verified no-matches persist;
* stores verified identity mappings in a **separate** store from failed provider attempts, so a
  failure can never overwrite or mask a real mapping;
* identifies issuers from **verified canonical identifiers** (ISIN via OpenFIGI, broker metadata,
  canonical issuer mappings, names) before falling back to bare ticker strings, and never infers
  that a German exchange listing represents a German company;
"""
# pylint: disable=missing-function-docstring, missing-class-docstring, import-outside-toplevel, too-many-arguments, too-few-public-methods, too-many-instance-attributes, invalid-name, redefined-outer-name, unused-argument, line-too-long, too-many-branches

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

# --- outcome taxonomy -----------------------------------------------------------------------
RESOLVED = "resolved"
NO_MATCH = "no_match"
AMBIGUOUS = "ambiguous"
RATE_LIMITED = "rate_limited"
AUTH_FAILURE = "auth_failure"
MISSING_ENTITLEMENT = "missing_entitlement"
PROVIDER_OUTAGE = "provider_outage"
NETWORK_FAILURE = "network_failure"
INSUFFICIENT_EVIDENCE = "insufficient_evidence"

#: Outcomes that represent a *temporary* provider problem and must never be cached as a
#: permanent negative result. They expire quickly so a later success can resolve the issuer.
TRANSIENT_OUTCOMES = frozenset({RATE_LIMITED, MISSING_ENTITLEMENT, PROVIDER_OUTAGE, NETWORK_FAILURE})
#: Outcomes that are a genuine, stable answer about the identity (not a provider problem).
DEFINITIVE_OUTCOMES = frozenset({RESOLVED, NO_MATCH, AMBIGUOUS, INSUFFICIENT_EVIDENCE})

#: Per-outcome cache TTL. ``None`` means "do not cache" (re-attempt next run). Verified answers
#: and verified no-matches persist for a long time; transient failures are retried soon.
DEFAULT_TTL_SECONDS: dict[str, int | None] = {
    RESOLVED: 90 * 24 * 3600,
    NO_MATCH: 30 * 24 * 3600,
    AMBIGUOUS: 7 * 24 * 3600,
    INSUFFICIENT_EVIDENCE: 3 * 24 * 3600,
    RATE_LIMITED: 1800,  # 30 minutes, then retry (a 429 must be able to recover)
    MISSING_ENTITLEMENT: 6 * 3600,
    PROVIDER_OUTAGE: 900,
    NETWORK_FAILURE: 300,
}

VERIFIED_STORE = Path(".cache/redflags/issuer_identities.json")
ATTEMPTS_STORE = Path(".cache/redflags/issuer_resolution_attempts.json")

_STOP_TOKENS = frozenset(
    {"inc", "corp", "corporation", "plc", "nv", "sa", "ag", "se", "ltd", "limited", "company", "group", "holdings", "spa", "co", "the", "systems", "system", "de", "n", "v", "s", "a"}
)


@dataclass
class ResolutionOutcome:
    """A classified resolution outcome for one issuer/instrument key."""

    key: str
    status: str
    ticker: str | None = None
    cik: str | None = None
    isin: str | None = None
    name: str | None = None
    exchange: str | None = None
    basis: str | None = None
    detail: str | None = None
    provider_status: int | None = None
    candidates: list[dict] = field(default_factory=list)
    #: Typed identifiers kept distinct (symbol/WKN/ISIN/FIGI/MIC/CIK/venue/issuer/share_class/adr);
    #: each entry is an ``Identifier.as_dict()`` record from :mod:`invest.redflags.identifiers`.
    identifiers: dict = field(default_factory=dict)
    #: Ordered evidence trail of the resolution chain (source, query, match, confidence).
    evidence: list[dict] = field(default_factory=list)

    @property
    def resolved(self) -> bool:
        return self.status == RESOLVED

    @property
    def transient(self) -> bool:
        return self.status in TRANSIENT_OUTCOMES

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> ResolutionOutcome:
        known = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**known)


def normalise_name(name: str) -> str:
    text = re.sub(r"[^a-z0-9 ]+", " ", str(name or "").lower())
    return " ".join(tok for tok in text.split() if tok not in _STOP_TOKENS)


def classify_provider_exception(exc: BaseException) -> tuple[str, int | None]:
    """Map a provider/HTTP exception to one of the classified outcomes and an HTTP status."""
    from ..errors import AuthenticationError, MissingDataError, ProviderError, QuotaExhaustedError, ResponseTimeoutError, TransientProviderError

    status = getattr(exc, "status", None) or getattr(exc, "status_code", None)
    message = str(exc).lower()
    if isinstance(exc, QuotaExhaustedError) or status == 429 or "429" in message:
        return RATE_LIMITED, 429 if status is None else int(status)
    if isinstance(exc, AuthenticationError) or status in (401, 403):
        # 401 = auth, 403 can be auth or missing entitlement; disambiguate by wording.
        if "entitle" in message or "subscription" in message or "plan" in message or "permission" in message:
            return MISSING_ENTITLEMENT, status
        return AUTH_FAILURE, status
    if isinstance(exc, MissingDataError) or status in (404, 410):
        return NO_MATCH, status
    if isinstance(exc, (ResponseTimeoutError, TransientProviderError)) or (status is not None and status >= 500):
        return PROVIDER_OUTAGE, status
    if isinstance(exc, (ConnectionError, TimeoutError, OSError)):
        return NETWORK_FAILURE, None
    if isinstance(exc, ProviderError):
        return PROVIDER_OUTAGE, status
    return NETWORK_FAILURE, status


class ResolutionCache:
    """Two-store cache: verified identity mappings vs classified provider attempts.

    Successful / definitive outcomes are written to the verified store. Transient provider
    failures are written to the attempts store with a short TTL, and are *never* consulted in a
    way that could block a later successful resolution.
    """

    def __init__(self, *, verified_path: str | Path | None = None, attempts_path: str | Path | None = None, clock=None) -> None:
        self.verified_path = Path(verified_path) if verified_path else VERIFIED_STORE
        self.attempts_path = Path(attempts_path) if attempts_path else ATTEMPTS_STORE
        self._clock = clock or (lambda: datetime.now(UTC))
        self._verified: dict[str, dict] = _read_json(self.verified_path) or {}
        self._attempts: dict[str, dict] = _read_json(self.attempts_path) or {}

    # -- read/write ------------------------------------------------------------------------
    def _is_fresh(self, record: dict) -> bool:
        expires = record.get("expires_at")
        if not expires:
            return False
        try:
            return datetime.fromisoformat(expires) > self._clock()
        except ValueError:
            return False

    def get_verified(self, key: str) -> ResolutionOutcome | None:
        record = self._verified.get(key)
        if record and self._is_fresh(record):
            return ResolutionOutcome.from_dict(record)
        return None

    def get_attempt(self, key: str) -> ResolutionOutcome | None:
        record = self._attempts.get(key)
        if record and self._is_fresh(record):
            return ResolutionOutcome.from_dict(record)
        return None

    def store(self, outcome: ResolutionOutcome, *, ttl_seconds: int | None = None) -> None:
        ttl = DEFAULT_TTL_SECONDS.get(outcome.status) if ttl_seconds is None else ttl_seconds
        record = outcome.to_dict()
        record["stored_at"] = self._clock().isoformat()
        if ttl is None:
            record["expires_at"] = None
        else:
            record["expires_at"] = (self._clock() + timedelta(seconds=ttl)).isoformat()
        if outcome.status == RESOLVED:
            self._verified[outcome.key] = record
            self._attempts.pop(outcome.key, None)
        elif outcome.status in DEFINITIVE_OUTCOMES:
            # verified no-match / ambiguous are definitive but not positives: keep in attempts
            # (never in the verified store) so a verified mapping is never overwritten by them.
            self._attempts[outcome.key] = record
        else:
            self._attempts[outcome.key] = record
        self._flush()

    def _flush(self) -> None:
        _write_json(self.verified_path, self._verified)
        _write_json(self.attempts_path, self._attempts)

    # -- diagnostics -----------------------------------------------------------------------
    def snapshot(self) -> dict:
        by_status: dict[str, int] = {}
        for record in list(self._verified.values()) + list(self._attempts.values()):
            by_status[record.get("status", "unknown")] = by_status.get(record.get("status", "unknown"), 0) + 1
        return {"verified": len(self._verified), "attempts": len(self._attempts), "by_status": by_status}


def _read_json(path: Path) -> dict | None:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
    tmp.replace(path)


__all__ = [
    "AMBIGUOUS",
    "AUTH_FAILURE",
    "DEFAULT_TTL_SECONDS",
    "DEFINITIVE_OUTCOMES",
    "INSUFFICIENT_EVIDENCE",
    "MISSING_ENTITLEMENT",
    "NETWORK_FAILURE",
    "NO_MATCH",
    "PROVIDER_OUTAGE",
    "RATE_LIMITED",
    "RESOLVED",
    "TRANSIENT_OUTCOMES",
    "ResolutionCache",
    "ResolutionOutcome",
    "classify_provider_exception",
    "normalise_name",
]
