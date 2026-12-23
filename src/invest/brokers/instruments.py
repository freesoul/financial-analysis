"""Conservative broker instrument keys for the existing portfolio registry."""

import re


class InstrumentIdentityError(ValueError):
    """The broker did not provide an identity safe for registry insertion."""


def _key(value) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(value or "").lower()).strip("_")


def resolve_instrument(broker: str, record: dict, verified_registry: dict | None = None) -> dict:
    """Resolve explicit broker IDs; never consolidate on ticker, issuer name or unverified ISIN.

    Registry mappings are caller-verified and indexed by ``broker:broker_id``.
    Instrument ownership/classification is part of the key so a CFD is not
    confused with the underlying even when identifiers happen to match.
    """
    namespace = _key(broker)
    broker_id = record.get("conid") if namespace == "ibkr" else record.get("instrument_id") if namespace == "etoro" else None
    text_id = str(broker_id) if broker_id is not None and not isinstance(broker_id, bool) else ""
    if not namespace or not text_id.isascii() or not text_id.isdecimal() or int(text_id) <= 0:
        raise InstrumentIdentityError("Missing supported broker instrument identifier")
    broker_id = str(int(text_id))
    ownership = _key(record.get("ownership_classification") or record.get("ownership") or "unknown") or "unknown"
    if ownership not in {"real_asset", "cfd", "swap", "crypto_margin_trade", "future_contract"}:
        ownership = "unknown"
    source_key = f"{namespace}:{broker_id}"
    mapping = (verified_registry or {}).get(source_key) or {}
    if not isinstance(mapping, dict):
        raise InstrumentIdentityError("Invalid verified registry entry")
    # A verified mapping must specify the ownership it applies to. Unknown or
    # mismatched classifications stay broker-specific rather than being merged.
    mapped_ownership = _key(mapping.get("ownership_classification"))
    verified = bool(mapping.get("verified") is True and mapped_ownership == ownership and ownership != "unknown" and mapping.get("instrument_id"))
    if verified and any(value is not None and (not isinstance(value, str) or not re.fullmatch(r"[a-z0-9_]+", value)) for value in (mapping.get("instrument_id"), mapping.get("issuer_id"))):
        raise InstrumentIdentityError("Verified registry identifiers must already be canonical")
    instrument = mapping.get("instrument_id") if verified else (f"{namespace}_{broker_id}_{ownership}" if ownership != "unknown" else None)
    issuer = mapping.get("issuer_id") if verified else None
    venue = _key(record.get("mic") or record.get("exchange"))
    currency = _key(record.get("currency"))
    # Missing venue/currency must not produce a fabricated shared listing.
    listing = f"{namespace}_{broker_id}_{instrument}_{venue}_{currency}" if instrument and venue and currency else None
    metadata_fields = (
        "conid",
        "instrument_id",
        "position_id",
        "isin",
        "figi",
        "mic",
        "exchange",
        "symbol",
        "local_symbol",
        "currency",
        "security_type",
        "share_class",
        "adr_status",
        "adr_ratio",
        "contract_multiplier",
        "underlying",
        "maturity",
        "coupon",
        "fund_identity",
        "direction",
        "ownership_classification",
        "is_cfd",
        "leverage",
        "settlement_type",
    )
    metadata = {key: record[key] for key in metadata_fields if key in record}
    return {"instrument_id": instrument, "issuer_id": issuer, "listing_id": listing, "identity_verified": verified, "broker": namespace, "broker_instrument_id": str(broker_id), "metadata": metadata}
