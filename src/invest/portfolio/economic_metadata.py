# pylint: disable=line-too-long
"""Provider-metadata persistence for economic classification.

Provider profiles (FMP sector/industry when entitled, Finnhub profile, EODHD
search) are acquired once per instrument and persisted in the portfolio
document under ``provider_metadata``. The deterministic classifier then reads
only this persisted record, so classification stays offline, reproducible and
cached; a provider that refuses (e.g. an FMP plan without profile access) is
recorded as ``unavailable`` and never re-queried in a tight loop.

Nothing here invents a sector: a provider response without a sector/industry
leaves the instrument unclassified, and the classifier falls back to
deterministic name/venue/SIC inference.
"""

from __future__ import annotations

import re

PROVIDER_FIELDS = ("sector", "industry", "country", "asset_class", "instrument_type", "name", "isin", "symbol", "exchange")


def eodhd_search_symbol(symbol: str | None, exchange: str | None) -> str | None:
    """Map a portfolio symbol to an EODHD search query (the base ticker)."""
    if not symbol:
        return None
    text = str(symbol).strip()
    base = re.split(r"[.]", text)[0]
    return base.upper() or None


def _normalise_provider_row(provider: str, payload: dict, *, verified: bool) -> dict:
    row = {field: payload.get(field) for field in PROVIDER_FIELDS if payload.get(field) is not None}
    row["provider"] = provider
    row["verified"] = bool(verified)
    return row


def acquire_instrument_metadata(
    instruments: list[dict],
    *,
    fmp=None,
    finnhub=None,
    eodhd=None,
    existing: dict | None = None,
    allow_fmp: bool = False,
) -> dict[str, dict]:
    """Acquire and normalize provider metadata for each instrument.

    ``instruments`` are canonical instrument records with at least ``symbol``.
    Existing persisted metadata is reused unless ``refresh`` semantics are
    implied by an empty cache. FMP is only queried when ``allow_fmp`` is true
    (its profile route may be entitled on a paid plan); a 4xx/5xx is recorded as
    ``unavailable`` rather than retried.
    """
    existing = existing or {}
    out: dict[str, dict] = {}
    for instrument in instruments:
        instrument_id = str(instrument.get("instrument_id") or "")
        symbol = instrument.get("symbol")
        if not instrument_id or not symbol:
            continue
        cached = existing.get(instrument_id)
        if cached and cached.get("provider") not in (None, "unavailable"):
            out[instrument_id] = cached
            continue
        base = eodhd_search_symbol(symbol, instrument.get("exchange"))
        resolved = None
        if allow_fmp and fmp is not None and base:
            try:
                profile = fmp.profile(base)
                if profile.get("sector"):
                    resolved = _normalise_provider_row("FMP", profile, verified=True)
            except Exception:  # pylint: disable=broad-exception-caught
                resolved = None
        if resolved is None and finnhub is not None and str(instrument.get("currency") or "").upper() == "USD" and base:
            try:
                profile = finnhub.profile2(base)
                if profile.get("industry") or profile.get("finnhubIndustry"):
                    payload = {
                        "sector": profile.get("sector"),
                        "industry": profile.get("finnhubIndustry") or profile.get("industry"),
                        "country": profile.get("country"),
                        "name": profile.get("name"),
                        "isin": profile.get("isin"),
                        "symbol": profile.get("ticker"),
                        "exchange": profile.get("exchange"),
                    }
                    resolved = _normalise_provider_row("Finnhub", payload, verified=True)
            except Exception:  # pylint: disable=broad-exception-caught
                resolved = None
        if resolved is None and eodhd is not None and base:
            # EODHD has no sector endpoint; its search confirms the instrument name and
            # venue (identity evidence) but not a sector. Record only what it proves.
            try:
                search = eodhd.search(base, limit=5)
                items = search.get("items") or []
                venue = str(instrument.get("exchange") or "").upper()
                match = next((item for item in items if str(item.get("exchange") or "").upper() in {venue, "US"}), None)
                if match:
                    resolved = _normalise_provider_row("EODHD", {"name": match.get("name"), "isin": match.get("isin"), "symbol": match.get("code")}, verified=False)
            except Exception:  # pylint: disable=broad-exception-caught
                resolved = None
        out[instrument_id] = resolved or {"provider": "unavailable", "verified": False, "reason": "no_provider_metadata"}
    return out


def merge_provider_metadata(portfolio: dict, metadata: dict[str, dict]) -> None:
    """Persist provider metadata additively without overwriting verified rows."""
    store = portfolio.setdefault("provider_metadata", {})
    for instrument_id, row in metadata.items():
        if not row:
            continue
        current = store.get(instrument_id) or {}
        if current.get("verified") and not row.get("verified"):
            continue
        store[instrument_id] = row
