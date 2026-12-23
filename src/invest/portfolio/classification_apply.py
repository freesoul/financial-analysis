"""Apply deterministic economic classification to a canonical portfolio.

The classifier writes only *additive* fields onto the existing instrument
records (``classification`` with sector/industry/country/asset class and its
provenance) and an ``economic_classification`` summary. It never overwrites
issuer identity and never invents a sector: unclassified instruments keep
``Unknown`` and are counted by NAV weight. Persisted provider metadata (when
present) is preferred over heuristics, and the result is cached so repeated runs
are deterministic and offline.
"""

from __future__ import annotations

from .classification import ai_classify, classification_coverage, classify_instrument


def _classification_signature(instrument: dict, listing: dict) -> str:
    return "|".join(str(value or "") for value in (instrument.get("symbol"), instrument.get("name"), listing.get("exchange"), instrument.get("currency"), instrument.get("asset_class")))


def provider_metadata_for(instrument: dict, portfolio: dict) -> dict:
    """Return persisted provider metadata for an instrument, if any.

    Only metadata that a prior deterministic run stored is used here; this
    function never performs network calls, so classification stays reproducible.
    """
    cache = (portfolio.get("provider_metadata") or {}).get(instrument.get("instrument_id") or "")
    if not isinstance(cache, dict):
        return {}
    merged = {key: value for key, value in cache.items() if value is not None}
    # Market-data provider names (EODHD symbol lists) travel with the instrument record
    # and are also usable identity evidence.
    inferred = instrument.get("classification_inputs") or {}
    merged.setdefault("name", instrument.get("provider_name") or inferred.get("name"))
    merged.setdefault("provider_name", instrument.get("provider_name") or inferred.get("name"))
    return merged


def classify_portfolio(portfolio: dict, *, persist: bool = True, ai_client=None, ai_budget_state: dict | None = None) -> dict:
    """Classify every instrument in ``portfolio`` and return the summary.

    Classification is deterministic and cached: a previously persisted result is
    reused unless the instrument metadata changed (name/symbol/exchange), so
    routine overviews never re-classify or re-query anything.

    When ``ai_client`` is supplied it is used *only* for instruments the deterministic
    sources leave ``Unknown``; results are budget-guarded, rejected below medium
    confidence, and stored with ``unverified=True`` so an AI guess is never presented as a
    provider-verified sector. Without an ``ai_client`` the flow stays fully offline.
    """
    instruments = portfolio.get("instruments") or {}
    listings = portfolio.get("listings") or {}
    ai_budget_state = ai_budget_state if ai_budget_state is not None else {}
    rows = []
    recomputed = 0
    for instrument_id, instrument in instruments.items():
        # Prefer the listing used by a lot for this instrument (venue and currency).
        listing_id = next((lot.get("listing_id") for lot in portfolio.get("lots", []) if lot.get("instrument_id") == instrument_id and lot.get("listing_id")), None)
        listing = listings.get(listing_id) or {}
        signature = _classification_signature(instrument, listing)
        existing = instrument.get("classification") or {}
        # A cached *Unknown* result is reused only when no AI client is available; with an AI
        # client present we retry so previously-unclassified instruments can be resolved.
        cache_usable = existing.get("source") and existing.get("_signature") == signature
        if cache_usable and ai_client is not None and (existing.get("sector") or "Unknown") == "Unknown" and not ai_budget_state.get("exhausted"):
            cache_usable = False
        if cache_usable:
            classified = existing
        else:
            provider_meta = provider_metadata_for(instrument, portfolio)
            classification = classify_instrument(instrument, listing, provider_meta)
            classified = classification.as_dict()
            if ai_client is not None and (classified.get("sector") or "Unknown") == "Unknown" and not ai_budget_state.get("exhausted"):
                ai_result = ai_classify(ai_client, instrument, listing, budget_state=ai_budget_state)
                if ai_result:
                    classified.update({key: value for key, value in ai_result.items() if key != "sector"})
                    classified["sector"] = ai_result["sector"]
            classified["_signature"] = signature
            recomputed += 1
            if persist:
                instrument["classification"] = classified
        rows.append(classified)
    summary = classification_coverage(rows, (portfolio.get("lots") or []))
    summary["recomputed_count"] = recomputed
    summary["instrument_count"] = len(rows)
    summary["classified_count"] = sum(1 for row in rows if (row.get("sector") or "Unknown") != "Unknown")
    summary["unclassified_instruments"] = [row.get("symbol") for row in rows if (row.get("sector") or "Unknown") == "Unknown"]
    summary["method"] = (
        "deterministic_first: curated table > persisted provider metadata > structural name inference > SEC SIC > instrument type flags; optional budgeted AI assist for remaining unknowns"
    )
    summary["ai_budget_state"] = ai_budget_state or None
    return summary


def apply_classification_to_positions(portfolio: dict, positions: list[dict]) -> list[dict]:
    """Return positions with deterministic sector/country/asset class filled from classification."""
    instruments = portfolio.get("instruments") or {}
    enriched = []
    for position in positions:
        instrument = instruments.get(position.get("instrument_id")) or {}
        classification = instrument.get("classification") or {}
        row = dict(position)
        if classification.get("sector") and classification["sector"] != "Unknown":
            row["sector"] = classification["sector"]
        if classification.get("country") and classification["country"] != "Unknown":
            row["country"] = classification["country"]
        if classification.get("asset_class"):
            row["classification_asset_class"] = classification["asset_class"]
        row["classification_source"] = classification.get("source")
        row["classification_confidence"] = classification.get("confidence")
        enriched.append(row)
    return enriched
