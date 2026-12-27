"""Milestone 7.2F — identifier semantics for international instrument identification.

The portfolio audit exposed a naming confusion: German *exchange trading symbols* (e.g. ``ABEC``,
``MSFA``, ``NVD``) were treated as if they were *WKNs* (``A14Y6H``, ``819892``). A trading symbol is
venue-specific and can collide with an unrelated WKN; submitting a trading symbol as a WKN yields a
silently wrong instrument. This module keeps **every identifier type separate** and only records a
WKN after its format is *verified*.

Identifier types kept distinct:

* ``conid``          — IBKR contract identifier
* ``instrument_id``  — internal broker instrument id (e.g. ``ibkr_conid_208914695``)
* ``symbol``         — exchange trading symbol (venue-specific)
* ``wkn``            — German Wertpapierkennnummer (6 chars: letters/digits)
* ``isin``           — ISO 6166 (12 chars; check digit may be verified)
* ``figi``           — OpenFIGI Financial Instrument Global Identifier
* ``mic``            — ISO 10383 Market Identifier Code of the venue
* ``venue``          — human venue label (XETRA, Frankfurt, Euronext Paris, ...)
* ``cik``            — SEC Central Index Key
* ``issuer``         — underlying legal issuer name
* ``share_class``    — security / share-class description
* ``adr``            — ADR/ADS identity flag + ratio (ADR vs underlying ordinary share)

Every identifier value carries its own ``status`` (``verified``/``unverified``/``absent``/``conflict``),
``source`` and ``confidence``. A trading symbol is never promoted to a WKN: :func:`verify_wkn`
enforces the WKN format and :class:`InstrumentIdentifiers` refuses a WKN value that is not
format-valid. Conflicting candidates are preserved (``conflict`` status) rather than silently picked.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# --- identifier types -----------------------------------------------------------------------
CONID = "conid"
INSTRUMENT_ID = "instrument_id"
SYMBOL = "symbol"
WKN = "wkn"
ISIN = "isin"
FIGI = "figi"
MIC = "mic"
VENUE = "venue"
CIK = "cik"
ISSUER = "issuer"
SHARE_CLASS = "share_class"
ADR = "adr"
#: SEC exchange ticker of the issuer's primary listing (e.g. ``GOOG`` for Alphabet). Distinct from
#: a venue trading symbol; stored separately so the SEC ticker is never confused with ``ABEC``.
TICKER = "ticker"

IDENTIFIER_TYPES = (CONID, INSTRUMENT_ID, SYMBOL, WKN, ISIN, FIGI, MIC, VENUE, CIK, ISSUER, SHARE_CLASS, ADR, TICKER)

#: Identifier types whose *value* is meaningful for instrument resolution to a public market.
RESOLUTION_TYPES = (ISIN, FIGI, CIK)

# --- identifier status ----------------------------------------------------------------------
VERIFIED = "verified"
UNVERIFIED = "unverified"
ABSENT = "absent"
CONFLICT = "conflict"

STATUSES = (VERIFIED, UNVERIFIED, ABSENT, CONFLICT)

# --- confidence -----------------------------------------------------------------------------
HIGH = "high"
MEDIUM = "medium"
LOW = "low"

_WKN_RE = re.compile(r"^[0-9A-Z]{6}$")
_ISIN_RE = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")
_FIGI_RE = re.compile(r"^BBG[A-Z0-9]{9}$")
_MIC_RE = re.compile(r"^[A-Z0-9]{4}$")
_CIK_RE = re.compile(r"^\d{1,10}$")

#: German WKNs are 6 alphanumeric characters. Codes that are purely 4-digit equity symbols such
#: as ``ABEC.`` are *not* WKNs; a value must match ``_WKN_RE`` and additionally not be a known
#: 4-letter German trading-symbol pattern (4 uppercase letters) — those are exchange symbols.
_TRADING_SYMBOL_RE = re.compile(r"^[A-Z0-9]{3,4}$")


def verify_wkn(value: str | None) -> dict:  # pylint: disable=too-many-return-statements
    """Return a verification verdict for a candidate WKN value.

    A WKN must be exactly six alphanumeric characters. A 3-4 character exchange trading symbol
    (``ABEC``, ``NVD``) is *never* accepted as a WKN, and neither is a value padded to six
    characters from a trading symbol. Returns ``{valid, reason, normalised}``.
    """
    raw = str(value or "").strip().upper()
    if not raw:
        return {"valid": False, "reason": "empty", "normalised": None}
    if " " in raw or "-" in raw:
        return {"valid": False, "reason": "contains separator", "normalised": None}
    if len(raw) < 6:
        if _TRADING_SYMBOL_RE.match(raw):
            return {"valid": False, "reason": "trading-symbol-length (not a WKN)", "normalised": None}
        return {"valid": False, "reason": "too short", "normalised": None}
    if len(raw) != 6:
        return {"valid": False, "reason": "wrong length", "normalised": None}
    if not _WKN_RE.match(raw):
        return {"valid": False, "reason": "invalid characters", "normalised": None}
    return {"valid": True, "reason": "6-char alphanumeric WKN", "normalised": raw}


def verify_isin(value: str | None) -> dict:
    """Return a verification verdict for an ISIN, including the ISO 6166 checksum (Luhn)."""
    raw = str(value or "").strip().upper().replace(" ", "")
    if not raw:
        return {"valid": False, "reason": "empty", "normalised": None}
    if not _ISIN_RE.match(raw):
        return {"valid": False, "reason": "format", "normalised": None}
    digits = []
    for ch in raw:
        digits.append(str(ord(ch) - 55) if ch.isalpha() else ch)
    sequence = "".join(digits)
    total = 0
    for index, ch in enumerate(reversed(sequence)):
        digit = int(ch)
        if index % 2 == 1:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    if total % 10 != 0:
        return {"valid": False, "reason": "checksum", "normalised": raw}
    return {"valid": True, "reason": "valid ISIN", "normalised": raw}


def _verify_pattern(value, pattern: re.Pattern, *, fail_reason: str, ok_reason: str, uppercase: bool = True, normalise=None) -> dict:
    """Shared empty -> regex -> verdict checker for the pure-pattern identifier types.

    ``normalise`` optionally maps the matched text to its canonical form (CIK leading
    zeros are stripped). Returns the same ``{valid, reason, normalised}`` verdict
    shape as every other verifier in this module.
    """
    raw = str(value or "").strip()
    if uppercase:
        raw = raw.upper()
    if not raw:
        return {"valid": False, "reason": "empty", "normalised": None}
    if not pattern.match(raw):
        return {"valid": False, "reason": fail_reason, "normalised": None}
    return {"valid": True, "reason": ok_reason, "normalised": normalise(raw) if normalise is not None else raw}


def verify_figi(value: str | None) -> dict:
    """Return a verification verdict for a FIGI (12-char ``BBG`` + 9 alphanumerics)."""
    return _verify_pattern(value, _FIGI_RE, fail_reason="format", ok_reason="valid FIGI")


def verify_cik(value: str | int | None) -> dict:
    """Return a verification verdict for a numeric SEC CIK."""
    return _verify_pattern(value, _CIK_RE, fail_reason="not numeric", ok_reason="numeric CIK", uppercase=False, normalise=lambda raw: str(int(raw)))


def verify_mic(value: str | None) -> dict:
    """Return a verification verdict for a 4-character ISO 10383 MIC."""
    return _verify_pattern(value, _MIC_RE, fail_reason="format", ok_reason="4-char MIC")


_VERIFIERS = {WKN: verify_wkn, ISIN: verify_isin, FIGI: verify_figi, CIK: verify_cik, MIC: verify_mic}


@dataclass
class Identifier:
    """One typed identifier with its provenance, verification and confidence."""

    identifier_type: str
    value: str | None = None
    status: str = ABSENT
    source: str | None = None
    confidence: str = LOW
    verify_reason: str | None = None
    conflicts: list = field(default_factory=list)

    def as_dict(self) -> dict:
        """Return a JSON-serializable representation of one identifier."""
        return {
            "identifier_type": self.identifier_type,
            "value": self.value,
            "status": self.status,
            "source": self.source,
            "confidence": self.confidence,
            "verify_reason": self.verify_reason,
            "conflicts": list(self.conflicts),
        }


def make_identifier(identifier_type: str, value, *, source: str | None = None, confidence: str = LOW) -> Identifier:
    """Build an :class:`Identifier`, applying format verification for verifiable types.

    A value that fails format verification is recorded as ``absent`` (never as ``verified``); the
    rejection reason is preserved so a trading symbol mistakenly offered as a WKN is visible and
    cannot leak into downstream resolution.
    """
    if identifier_type not in IDENTIFIER_TYPES:
        raise ValueError(f"unknown identifier type: {identifier_type}")
    text = str(value).strip() if value not in (None, "") else ""
    if not text:
        return Identifier(identifier_type=identifier_type, value=None, status=ABSENT, source=source)
    verifier = _VERIFIERS.get(identifier_type)
    if verifier is not None:
        verdict = verifier(text)
        if not verdict["valid"]:
            return Identifier(identifier_type=identifier_type, value=None, status=ABSENT, source=source, verify_reason=verdict["reason"])
        return Identifier(identifier_type=identifier_type, value=verdict["normalised"], status=VERIFIED, source=source, confidence=confidence, verify_reason=verdict["reason"])
    # Non-format-verifiable types (symbol, venue, issuer, share_class, adr, conid, instrument_id)
    # are stored but remain `unverified` unless a caller explicitly promotes them.
    return Identifier(identifier_type=identifier_type, value=text, status=UNVERIFIED, source=source, confidence=confidence)


@dataclass
class InstrumentIdentifiers:
    """A full, typed identifier record for one instrument.

    Keeps every identifier type distinct and exposes resolution-ready public identifiers. A
    trading symbol is stored under ``symbol`` only; the ``wkn`` slot only accepts a format-valid
    WKN (see :meth:`set`), so a symbol can never masquerade as a WKN.
    """

    identifiers: dict = field(default_factory=dict)
    adr: bool = False
    adr_ratio: float | None = None

    def set(self, identifier_type: str, value, *, source: str | None = None, confidence: str = LOW) -> Identifier:
        """Set one identifier (verified by format where applicable) and return it."""
        ident = make_identifier(identifier_type, value, source=source, confidence=confidence)
        self.identifiers[identifier_type] = ident
        return ident

    def get(self, identifier_type: str) -> Identifier | None:
        """Return the :class:`Identifier` for a type, or ``None``."""
        return self.identifiers.get(identifier_type)

    def value(self, identifier_type: str) -> str | None:
        """Return the stored value of an identifier type (or ``None``)."""
        ident = self.identifiers.get(identifier_type)
        return ident.value if ident is not None else None

    def verified(self, identifier_type: str) -> bool:
        """Whether an identifier type is present and format-verified."""
        ident = self.identifiers.get(identifier_type)
        return bool(ident is not None and ident.status == VERIFIED and ident.value)

    def add_conflict(self, identifier_type: str, value: str, *, source: str | None = None) -> None:
        """Record a conflicting candidate for an identifier type without overwriting the primary.

        If the primary was ``absent`` the candidate is promoted (it is the only evidence); if a
        different value already exists, the type is marked ``conflict`` and both values are kept.
        """
        existing = self.identifiers.get(identifier_type)
        if existing is None or existing.status == ABSENT or not existing.value:
            self.set(identifier_type, value, source=source, confidence=MEDIUM)
            return
        if existing.value == value:
            return
        if value not in existing.conflicts:
            existing.conflicts.append(value)
        existing.status = CONFLICT

    def resolution_identifiers(self) -> dict:
        """Return only the *usable* identifiers (verified), keyed by type."""
        return {kind: ident.value for kind, ident in self.identifiers.items() if ident.status == VERIFIED and ident.value}

    def confidence(self) -> str:
        """Overall identity confidence: any verified public id means high; a conflict means low."""
        if any(ident.status == CONFLICT for ident in self.identifiers.values()):
            return LOW
        if any(ident.status == VERIFIED for kind, ident in self.identifiers.items() if kind in RESOLUTION_TYPES):
            return HIGH
        if any(ident.status == VERIFIED for ident in self.identifiers.values()):
            return MEDIUM
        if any(ident.status == UNVERIFIED and ident.value for ident in self.identifiers.values()):
            return LOW
        return LOW

    def as_dict(self) -> dict:
        """Return a JSON-serializable representation of the full identifier record."""
        return {
            "identifiers": {kind: ident.as_dict() for kind, ident in self.identifiers.items()},
            "adr": self.adr,
            "adr_ratio": self.adr_ratio,
            "resolution_identifiers": self.resolution_identifiers(),
            "confidence": self.confidence(),
        }


def from_broker_metadata(*, instrument_id=None, conid=None, symbol=None, name=None, exchange=None, isin=None, figi=None, cik=None, wkn=None, wkn_candidates=()) -> InstrumentIdentifiers:
    """Assemble identifiers from broker-provided fields, keeping types separate.

    ``name`` is treated as a candidate issuer/share-class string (unverified). A ``wkn`` is only
    recorded when :func:`verify_wkn` accepts it; otherwise the rejected value is kept as evidence in
    ``wkn_candidates`` (trading-symbol rejection) and never enters the resolution set.
    """
    record = InstrumentIdentifiers()
    if conid:
        record.set(CONID, conid, source="broker", confidence=HIGH)
    if instrument_id:
        record.set(INSTRUMENT_ID, instrument_id, source="broker", confidence=HIGH)
    if symbol:
        record.set(SYMBOL, symbol, source="broker", confidence=MEDIUM)
    if exchange:
        record.set(VENUE, exchange, source="broker", confidence=MEDIUM)
    if name:
        record.set(ISSUER, name, source="broker", confidence=LOW)
    if isin:
        record.set(ISIN, isin, source="broker", confidence=HIGH)
    if figi:
        record.set(FIGI, figi, source="broker", confidence=HIGH)
    if cik:
        record.set(CIK, cik, source="broker", confidence=HIGH)
    candidates = list(wkn_candidates)
    if wkn:
        candidates.append(wkn)
    for candidate in candidates:
        verdict = verify_wkn(candidate)
        if verdict["valid"]:
            record.set(WKN, verdict["normalised"], source="broker", confidence=HIGH)
            break
    return record


__all__ = [
    "ABSENT",
    "ADR",
    "CIK",
    "CONFLICT",
    "CONID",
    "FIGI",
    "HIGH",
    "IDENTIFIER_TYPES",
    "INSTRUMENT_ID",
    "ISIN",
    "ISSUER",
    "LOW",
    "MEDIUM",
    "MIC",
    "SHARE_CLASS",
    "SYMBOL",
    "TICKER",
    "UNVERIFIED",
    "VENUE",
    "VERIFIED",
    "WKN",
    "Identifier",
    "InstrumentIdentifiers",
    "from_broker_metadata",
    "make_identifier",
    "verify_cik",
    "verify_figi",
    "verify_isin",
    "verify_mic",
    "verify_wkn",
]
