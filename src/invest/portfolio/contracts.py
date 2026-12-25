# pylint: disable=line-too-long,too-many-locals,too-many-branches,too-many-statements,too-many-return-statements,too-many-arguments
"""Milestone 7.4 WP2 — unified research-to-portfolio analytical contracts (pure, deterministic).

Two contracts live here:

* :func:`build_portfolio_identity_contract` — normalises broker positions/lots into a
  portfolio identity contract that *preserves* the distinctions the integrated system must
  never merge: issuer identity vs instrument identity vs listing identity, share class,
  ADR/ADS ratio, broker-specific identifiers, reporting currency vs trading currency vs
  portfolio base currency vs economic currency exposure, domicile vs operating geography
  vs listing venue.  Issuer research may be reused across listings of the same issuer;
  prices, tradability, currency conversion, broker restrictions and tax lots stay
  listing/instrument-specific.  A price located on one listing is never transferred to
  another listing without a verified economic/currency conversion.

* :func:`validate_analysis_contract` / :func:`analyze_cache_compatibility` — explicit
  compatibility handling for company-analysis documents: missing fields, legacy cached
  research (including flat/unwrapped legacy documents), incompatible schema versions,
  superseded evidence, differing ``as_of`` timestamps, incomplete classifications and
  conditional calculations.  A legacy or incompatible document is never silently
  classified as a current fully validated analysis.

Neither function performs I/O, network access or mutation of its inputs.
"""

from __future__ import annotations

import re
from datetime import date, datetime

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

#: Core blocks of the known full (current) company-analysis schema produced by
#: ``invest.analysis.orchestrator``.
CORE_ANALYSIS_BLOCKS = ("identity", "market", "financial_package", "profile")

#: Additional blocks expected in a complete current analysis (not fatal on their own
#: when absent individually, but reported).
EXPECTED_ANALYSIS_BLOCKS = ("valuation", "eligibility", "confidence", "research")

#: Schema identifiers treated as the current unified analysis schema.
CURRENT_ANALYSIS_SCHEMAS = frozenset(
    {
        "1",
        "1.0",
        "2",
        "2.0",
        "7.3",
        "7.3.0",
        "7.3.1",
        "7.3.5",
        "7.3.6",
        "7.3.6.1",
        "7.4",
        "current",
        "unified_generic_analysis",
        "generic_research_integration",
    }
)

#: Schema identifiers recognised as legacy (usable only as explicitly-legacy evidence).
LEGACY_ANALYSIS_SCHEMAS = frozenset(
    {
        "0",
        "0.9",
        "7.0",
        "7.1",
        "7.2",
        "7.2e",
        "legacy",
    }
)

_WRAPPER_KEYS = ("analysis", "document", "result", "payload", "data")
_SCHEMA_KEYS = ("schema_version", "analysis_schema_version", "schema", "_schema_version")
_AS_OF_KEYS = ("as_of", "timestamp", "generated_at", "analysis_as_of", "date")
_NUMERIC_VERSION_RE = re.compile(r"^v?(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:\.(\d+))?$")
_ADR_RE = re.compile(r"\b(adr|ads|gdr)\b", re.IGNORECASE)


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _text(value) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _num(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _first(mapping: dict, keys, default=None):
    for key in keys:
        if isinstance(mapping, dict) and mapping.get(key) is not None and mapping.get(key) != "":
            return mapping.get(key)
    return default


def _nested_first(position: dict, keys, default=None):
    """First non-empty value for any of ``keys`` in position or its nested blocks."""
    if not isinstance(position, dict):
        return default
    value = _first(position, keys, None)
    if value is not None:
        return value
    for block_name in ("issuer", "instrument", "listing", "identity", "market", "profile", "security"):
        block = position.get(block_name)
        if isinstance(block, dict):
            value = _first(block, keys, None)
            if value is not None:
                return value
    return default


def _as_date(value):
    """Best-effort date (date part) for strings/dates/datetimes; None when unparseable."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = _text(value)
    if not text:
        return None
    # ISO date or datetime; take the date component when parseable.
    try:
        return datetime.fromisoformat(text[:19]).date()
    except ValueError:
        pass
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _issue(code: str, severity: str, detail: str, **extra) -> dict:
    issue = {"code": code, "severity": severity, "detail": detail}
    issue.update(extra)
    return issue


# ---------------------------------------------------------------------------
# WP2 — portfolio identity contract
# ---------------------------------------------------------------------------


def _extract_positions(positions) -> list[dict]:
    if positions is None:
        return []
    if isinstance(positions, dict):
        for key in ("positions", "lots", "holdings", "items", "rows"):
            rows = positions.get(key)
            if isinstance(rows, list):
                return [row for row in rows if isinstance(row, dict)]
        return [positions] if positions else []
    if isinstance(positions, (list, tuple)):
        return [row for row in positions if isinstance(row, dict)]
    return []


def _position_value_base(position: dict):
    return _num(
        _first(
            position,
            ("market_value_base", "value_base", "market_value_base_currency", "nav_base", "value_in_base_currency"),
        )
    )


def _position_value_local(position: dict):
    return _num(_first(position, ("market_value_local", "market_value", "value_local", "value")))


def _identity_record(position: dict, index: int, base_currency: str) -> dict:
    issuer_block = position.get("issuer") if isinstance(position.get("issuer"), dict) else {}
    instrument_block = position.get("instrument") if isinstance(position.get("instrument"), dict) else {}
    listing_block = position.get("listing") if isinstance(position.get("listing"), dict) else {}

    issuer_id = _nested_first(position, ("issuer_id", "issuerId"))
    issuer_name = _nested_first(position, ("issuer_name", "name", "company_name"))
    instrument_id = _nested_first(position, ("instrument_id", "instrumentId", "security_id"))
    listing_id = _nested_first(position, ("listing_id", "listingId"))
    symbol = _nested_first(position, ("symbol", "ticker", "listing_symbol"))
    isin = _nested_first(position, ("isin", "ISIN"))
    exchange = _nested_first(position, ("exchange", "listing_venue", "venue", "market"))
    trading_currency = _nested_first(position, ("trading_currency", "price_currency", "currency", "trade_currency"))
    reporting_currency = _nested_first(
        position,
        ("reporting_currency", "financial_reporting_currency", "issuer_reporting_currency", "functional_currency"),
    )
    economic_currency = _nested_first(
        position,
        ("economic_currency_exposure", "economic_currency", "exposure_currency", "currency_exposure", "economic_exposure_currency"),
    )
    domicile = _nested_first(position, ("domicile", "country_of_domicile", "domicile_country", "incorporation_country"))
    operating_geography = _nested_first(
        position,
        ("operating_geography", "operating_country", "primary_geography", "geography", "operating_region"),
    )
    # A bare ``country``/``region`` field is ambiguous (domicile vs geography); preserve it
    # as the operating-geography fallback only when no explicit operating geography exists,
    # and never invent a domicile from it.
    country_field = _nested_first(position, ("country", "region_country"))
    if operating_geography is None and country_field is not None:
        operating_geography = country_field
    share_class = _nested_first(position, ("share_class", "shareClass", "class", "series", "stock_class"))
    adr_ratio_raw = _nested_first(position, ("adr_ratio", "ads_ratio", "adr_ads_ratio", "adrRatio"))
    adr_ratio = _num(adr_ratio_raw)
    instrument_type = _nested_first(position, ("instrument_type", "asset_type", "type"))
    asset_class = _nested_first(position, ("asset_class", "classification_asset_class"))
    if not asset_class and isinstance(instrument_block, dict):
        asset_class = instrument_block.get("asset_class")

    research_reference = _nested_first(
        position,
        ("research_reference", "research_ref", "analysis_id", "analysis_ref", "report_id", "research_cache_key", "cached_analysis_key", "issuer_research_id"),
    )
    # Nested issuer research reference (issuer block) is the canonical issuer-level reuse key.
    if research_reference is None and isinstance(issuer_block, dict):
        research_reference = _first(
            issuer_block,
            ("research_reference", "research_ref", "analysis_id", "analysis_key", "cache_key"),
        )

    broker = _nested_first(position, ("broker", "broker_name"))
    account_id = _nested_first(position, ("account_id", "account"))
    broker_identifiers = {}
    for key in ("broker", "broker_name"):
        if position.get(key):
            broker_identifiers["broker"] = position.get(key)
            break
    for source_key, target_key in (
        ("account_id", "account_id"),
        ("lot_id", "lot_id"),
        ("broker_instrument_id", "broker_instrument_id"),
        ("broker_listing_id", "broker_listing_id"),
        ("external_id", "external_id"),
        ("instrument_id", "broker_catalogue_instrument_id"),
    ):
        value = _nested_first(position, (source_key,))
        if value is not None:
            broker_identifiers[target_key] = value
    if broker_identifiers.get("broker") is None and broker is not None:
        broker_identifiers["broker"] = broker

    value_base = _position_value_base(position)
    value_local = _position_value_local(position)
    market_price = _num(_nested_first(position, ("market_price", "price")))

    record = {
        "position_index": index,
        # Distinct identities — deliberately not merged into one another.
        "issuer_identity": {
            "issuer_id": issuer_id,
            "issuer_name": issuer_name,
            "isin": isin,
            "cik": _nested_first(position, ("cik", "CIK")),
            "lei": _nested_first(position, ("lei", "LEI")),
        },
        "instrument_identity": {
            "instrument_id": instrument_id,
            "symbol": symbol,
            "isin": isin,
            "instrument_type": instrument_type,
            "asset_class": asset_class,
            "share_class": share_class,
            "adr_ads_ratio": adr_ratio,
            "adr_ratio": adr_ratio,
            "ads_ratio": adr_ratio,
        },
        "listing_identity": {
            "listing_id": listing_id,
            "symbol": symbol,
            "listing_venue": exchange,
            "exchange": exchange,
            "trading_currency": _text(trading_currency).upper() if trading_currency else None,
            "market_price": market_price,
            "price_date": _nested_first(position, ("price_date", "market_price_date")),
            "price_source": _nested_first(position, ("price_source", "market_price_source")),
        },
        "issuer_id": issuer_id,
        "issuer_name": issuer_name,
        "instrument_id": instrument_id,
        "listing_id": listing_id,
        "symbol": symbol,
        "ticker": symbol,
        "isin": isin,
        "share_class": share_class,
        "adr_ads_ratio": adr_ratio,
        "adr_ratio": adr_ratio,
        "instrument_type": instrument_type,
        "asset_class": asset_class,
        "broker_specific_identifiers": broker_identifiers,
        "broker": broker,
        "account_id": account_id,
        "lot_id": _nested_first(position, ("lot_id",)),
        "research_reference": research_reference,
        # Currency distinctions — trading, reporting, base and economic are separate fields.
        "reporting_currency": _text(reporting_currency).upper() if reporting_currency else None,
        "trading_currency": _text(trading_currency).upper() if trading_currency else None,
        "portfolio_base_currency": base_currency,
        "base_currency": base_currency,
        "economic_currency_exposure": _text(economic_currency).upper() if economic_currency else None,
        "economic_currency": _text(economic_currency).upper() if economic_currency else None,
        # Geography / venue distinctions.
        "domicile": domicile,
        "operating_geography": operating_geography,
        "listing_venue": exchange,
        "exchange": exchange,
        "tradable": _first(position, ("nontradable", "tradable"), None),
        "nontradable": bool(position.get("nontradable")) if position.get("nontradable") is not None else None,
        "market_price": market_price,
        "price_date": _nested_first(position, ("price_date", "market_price_date")),
        "market_value_base": value_base,
        "value_base": value_base,
        "market_value_local": value_local,
        "quantity": _num(_nested_first(position, ("quantity", "shares"))),
        "research_scope": "issuer_level_reusable_across_listings",
        "price_scope": "listing_specific_never_transferred",
        "tradability_scope": "listing_specific",
        "currency_conversion_scope": "listing_specific",
        "tax_lots_scope": "lot_specific",
    }
    # Preserve any explicit nested blocks verbatim for downstream consumers.
    if issuer_block:
        record["issuer_block"] = issuer_block
    if instrument_block:
        record["instrument_block"] = instrument_block
    if listing_block:
        record["listing_block"] = listing_block
    return record


def _is_adr_like(record: dict) -> bool:
    text = " ".join(_text(record.get(key)) for key in ("instrument_type", "asset_class", "symbol") if record.get(key))
    return bool(_ADR_RE.search(text)) or record.get("adr_ads_ratio") is not None


def _is_fund_like(record: dict) -> bool:
    text = " ".join(_text(record.get(key)).lower() for key in ("instrument_type", "asset_class") if record.get(key))
    return any(token in text for token in ("fund", "etf", "etc", "etn", "money_market", "mutual"))


def build_portfolio_identity_contract(positions, *, base_currency: str = "EUR") -> dict:
    """Build the WP2 portfolio identity contract from broker positions/lots.

    Args:
        positions: list of position/lot dicts (a portfolio/computed dict with
            ``positions``/``lots``/``holdings`` is also accepted).  Fields are read from the
            position itself or its nested ``issuer``/``instrument``/``listing``/``identity``/
            ``market``/``profile`` blocks; absent distinctions stay ``None`` rather than
            being inferred from another field (e.g. trading currency is never copied into
            economic currency exposure).
        base_currency: portfolio base currency (upper-cased).

    Returns a structured contract with per-position records (listings preserved), per-issuer
    aggregated exposure, research-reuse mapping, double-counting risks and structured
    ``issues``/``warnings``.  Research is reusable across listings of the same issuer;
    price, tradability, currency conversion, broker restrictions and tax lots remain
    listing/instrument/lot-specific and a price is never transferred between listings.
    """
    base_ccy = _text(base_currency).upper() or "EUR"
    rows = _extract_positions(positions)
    records = [_identity_record(row, index, base_ccy) for index, row in enumerate(rows)]

    issues: list[dict] = []

    def add_issue(code, severity, detail, **extra):
        issues.append(_issue(code, severity, detail, **extra))

    # --- per-position identity completeness ---------------------------------
    lot_id_counts: dict[str, list[int]] = {}
    for record in records:
        idx = record["position_index"]
        identifying = [record.get("instrument_id"), record.get("listing_id"), record.get("symbol"), record.get("isin")]
        if not any(identifying):
            add_issue(
                "missing_instrument_identity",
                "error",
                "position has no instrument_id, listing_id, symbol or ISIN; it cannot be reliably identified or researched",
                position_indexes=[idx],
            )
        if (record.get("instrument_id") or record.get("listing_id") or record.get("symbol")) and not record.get("issuer_id"):
            add_issue(
                "missing_issuer_mapping",
                "warning",
                "instrument/listing is present but no issuer_id mapping is surfaced; issuer research cannot be safely reused for this position",
                position_indexes=[idx],
                symbol=record.get("symbol"),
            )
        if record.get("instrument_id") and not record.get("listing_id"):
            add_issue(
                "missing_listing_identity",
                "warning",
                "instrument_id present but no listing_id; listing venue/price/tradability cannot be distinguished",
                position_indexes=[idx],
                instrument_id=record.get("instrument_id"),
            )
        if not record.get("trading_currency"):
            add_issue(
                "missing_trading_currency",
                "warning",
                "no trading/price currency surfaced for this listing",
                position_indexes=[idx],
                listing_id=record.get("listing_id"),
            )
        if not record.get("reporting_currency"):
            add_issue(
                "missing_reporting_currency",
                "info",
                "no issuer reporting currency surfaced; reporting currency is not inferred from trading currency",
                position_indexes=[idx],
                issuer_id=record.get("issuer_id"),
            )
        if not record.get("economic_currency_exposure"):
            add_issue(
                "missing_economic_currency_exposure",
                "warning",
                "no economic currency exposure surfaced; economic exposure is not assumed to equal trading currency",
                position_indexes=[idx],
                issuer_id=record.get("issuer_id"),
                trading_currency=record.get("trading_currency"),
            )
        if record.get("domicile") is None:
            add_issue(
                "missing_domicile",
                "info",
                "domicile not surfaced (a bare country field is treated as operating geography, not domicile)",
                position_indexes=[idx],
                issuer_id=record.get("issuer_id"),
            )
        if record.get("operating_geography") is None:
            add_issue(
                "missing_operating_geography",
                "info",
                "operating geography not surfaced",
                position_indexes=[idx],
                issuer_id=record.get("issuer_id"),
            )
        if _is_adr_like(record):
            ratio = record.get("adr_ads_ratio")
            if ratio is None:
                add_issue(
                    "missing_adr_ads_ratio",
                    "warning",
                    "ADR/ADS-like instrument without an ADR/ADS ratio; per-share economics cannot be converted to the underlying without a verified ratio",
                    position_indexes=[idx],
                    issuer_id=record.get("issuer_id"),
                    symbol=record.get("symbol"),
                )
            elif ratio <= 0:
                add_issue(
                    "invalid_adr_ads_ratio",
                    "error",
                    f"ADR/ADS ratio must be positive, got {ratio}",
                    position_indexes=[idx],
                    issuer_id=record.get("issuer_id"),
                )
        # Currency-conversion / base-value completeness.
        if record.get("trading_currency") and record["trading_currency"] != base_ccy and record.get("market_value_base") is None and record.get("market_value_local") is not None:
            add_issue(
                "missing_currency_conversion",
                "warning",
                f"trading currency {record['trading_currency']} differs from base currency {base_ccy} and no base-currency value is surfaced; FX conversion is not invented",
                position_indexes=[idx],
                listing_id=record.get("listing_id"),
            )
        if record.get("reporting_currency") and record.get("trading_currency") and record["reporting_currency"] != record["trading_currency"]:
            add_issue(
                "reporting_vs_trading_currency_distinction",
                "info",
                f"reporting currency {record['reporting_currency']} differs from trading currency {record['trading_currency']}; both are preserved separately",
                position_indexes=[idx],
                issuer_id=record.get("issuer_id"),
            )
        if _text(record.get("listing_identity", {}).get("price_source")).lower().startswith(("transferred", "cross_listing", "other_listing")):
            add_issue(
                "price_transferred_between_listings",
                "error",
                "price source indicates transfer from another listing; prices must not be transferred between listings without verified economic and currency conversion",
                position_indexes=[idx],
                listing_id=record.get("listing_id"),
            )
        lot_id = record.get("lot_id")
        if lot_id:
            lot_id_counts.setdefault(_text(lot_id), []).append(idx)

    for lot_id, indexes in sorted(lot_id_counts.items()):
        if len(indexes) > 1:
            add_issue(
                "duplicate_lot_reference",
                "error",
                f"lot_id {lot_id!r} appears {len(indexes)} times; summing these rows would double-count the same tax lot",
                position_indexes=indexes,
                lot_id=lot_id,
            )

    # --- per-issuer aggregation (listings preserved, exposure counted once) --
    by_issuer: dict[str, dict] = {}
    for record in records:
        issuer_id = record.get("issuer_id")
        key = _text(issuer_id) if issuer_id else f"unresolved:{record.get('instrument_id') or record.get('symbol') or record.get('listing_id') or recordic_index(record)}"
        bucket = by_issuer.setdefault(
            key,
            {
                "issuer_id": issuer_id,
                "issuer_name": record.get("issuer_name"),
                "listing_ids": [],
                "instrument_ids": [],
                "symbols": [],
                "accounts": [],
                "brokers": [],
                "trading_currencies": [],
                "economic_currencies": [],
                "reporting_currencies": [],
                "share_classes": [],
                "adr_ads_ratios": [],
                "listings": [],
                "position_indexes": [],
                "total_value_base": 0.0,
                "has_value_base": False,
                "value_local_by_currency": {},
                "research_references": [],
                "domiciles": [],
                "operating_geographies": [],
                "listing_venues": [],
            },
        )
        bucket["position_indexes"].append(record["position_index"])
        bucket["listings"].append(record)
        for field, target in (
            ("listing_id", "listing_ids"),
            ("instrument_id", "instrument_ids"),
            ("symbol", "symbols"),
            ("account_id", "accounts"),
            ("broker", "brokers"),
            ("trading_currency", "trading_currencies"),
            ("economic_currency_exposure", "economic_currencies"),
            ("reporting_currency", "reporting_currencies"),
            ("share_class", "share_classes"),
            ("domicile", "domiciles"),
            ("operating_geography", "operating_geographies"),
            ("listing_venue", "listing_venues"),
        ):
            value = record.get(field)
            if value is not None and value not in bucket[target]:
                bucket[target].append(value)
        if record.get("adr_ads_ratio") is not None and record["adr_ads_ratio"] not in bucket["adr_ads_ratios"]:
            bucket["adr_ads_ratios"].append(record["adr_ads_ratio"])
        if record.get("research_reference") and record["research_reference"] not in bucket["research_references"]:
            bucket["research_references"].append(record["research_reference"])
        if bucket["issuer_name"] is None and record.get("issuer_name"):
            bucket["issuer_name"] = record["issuer_name"]
        if record.get("market_value_base") is not None:
            bucket["total_value_base"] += float(record["market_value_base"])
            bucket["has_value_base"] = True
        if record.get("market_value_local") is not None:
            ccy = record.get("trading_currency") or "unknown"
            bucket["value_local_by_currency"][ccy] = bucket["value_local_by_currency"].get(ccy, 0.0) + float(record["market_value_local"])

    issuer_exposures = []
    total_value_base = sum(bucket["total_value_base"] for bucket in by_issuer.values() if bucket["has_value_base"])
    for key in sorted(by_issuer):
        bucket = by_issuer[key]
        exposure = {
            "issuer_id": bucket["issuer_id"],
            "issuer_name": bucket["issuer_name"],
            "exposure_key": key,
            "total_value_base": round(bucket["total_value_base"], 6) if bucket["has_value_base"] else None,
            "value_fraction_of_positions": (round(bucket["total_value_base"] / total_value_base, 6) if bucket["has_value_base"] and total_value_base > 0 else None),
            "value_local_by_currency": {ccy: round(value, 6) for ccy, value in sorted(bucket["value_local_by_currency"].items())},
            "listing_ids": bucket["listing_ids"],
            "instrument_ids": bucket["instrument_ids"],
            "symbols": bucket["symbols"],
            "accounts": bucket["accounts"],
            "brokers": bucket["brokers"],
            "trading_currencies": bucket["trading_currencies"],
            "economic_currencies": bucket["economic_currencies"],
            "reporting_currencies": bucket["reporting_currencies"],
            "share_classes": bucket["share_classes"],
            "adr_ads_ratios": bucket["adr_ads_ratios"],
            "research_references": bucket["research_references"],
            "domiciles": bucket["domiciles"],
            "operating_geographies": bucket["operating_geographies"],
            "listing_venues": bucket["listing_venues"],
            "listings": bucket["listings"],
            "position_indexes": bucket["position_indexes"],
            "positions_count": len(bucket["position_indexes"]),
            "research_reusable_across_listings": bool(bucket["issuer_id"]),
            "price_transferable_between_listings": False,
            "note": (
                "Issuer exposure aggregates listing values once. Issuer research may be reused across "
                "these listings; market price, tradability, currency conversion, broker restrictions "
                "and tax lots remain listing/lot-specific and prices are never transferred."
            ),
        }
        issuer_exposures.append(exposure)

    # --- cross-listing / multiple-account / share-class / duplicate-research --
    double_counting_risks: list[dict] = []
    research_reuse: dict[str, dict] = {}
    reference_to_issuers: dict[str, set] = {}
    for exposure in issuer_exposures:
        issuer_id = exposure["issuer_id"]
        if not issuer_id:
            continue
        for ref in exposure["research_references"]:
            reference_to_issuers.setdefault(_text(ref), set()).add(_text(issuer_id))
        research_reuse[_text(issuer_id)] = {
            "issuer_id": issuer_id,
            "research_references": exposure["research_references"],
            "listing_ids": exposure["listing_ids"],
            "instrument_ids": exposure["instrument_ids"],
            "reusable_across_listings": True,
            "price_transferable_between_listings": False,
            "tradability_listing_specific": True,
            "currency_conversion_listing_specific": True,
            "tax_lots_lot_specific": True,
        }
        distinct_listings = {lid for lid in exposure["listing_ids"] if lid}
        if len(distinct_listings) > 1:
            risk = {
                "code": "cross_listing_double_counting_risk",
                "severity": "warning",
                "detail": (
                    f"issuer {issuer_id!r} appears on {len(distinct_listings)} listings; issuer exposure must be "
                    "aggregated once and issuer research counted once (research NAV must not be summed per listing)"
                ),
                "issuer_id": issuer_id,
                "listing_ids": sorted(distinct_listings),
            }
            double_counting_risks.append(risk)
            add_issue(risk["code"], "warning", risk["detail"], issuer_id=issuer_id, listing_ids=risk["listing_ids"])
        if len(set(exposure["accounts"])) > 1 or len(set(exposure["brokers"])) > 1:
            # Multiple accounts are legitimate holdings; the risk is counting duplicate research per account.
            risk = {
                "code": "multiple_account_same_issuer",
                "severity": "info",
                "detail": (
                    f"issuer {issuer_id!r} is held across multiple accounts/brokers; position values are distinct holdings but issuer research must be acquired/reused once, not once per account"
                ),
                "issuer_id": issuer_id,
                "accounts": exposure["accounts"],
                "brokers": exposure["brokers"],
            }
            double_counting_risks.append(risk)
            add_issue(risk["code"], "info", risk["detail"], issuer_id=issuer_id, accounts=exposure["accounts"])
        if len([sc for sc in exposure["share_classes"] if sc]) > 1:
            add_issue(
                "multiple_share_classes_same_issuer",
                "info",
                f"issuer {issuer_id!r} has multiple share classes {exposure['share_classes']}; issuer research is reusable but share-class prices/dividends remain distinct",
                issuer_id=issuer_id,
                share_classes=exposure["share_classes"],
            )
        if len(exposure["adr_ads_ratios"]) > 1:
            add_issue(
                "multiple_adr_ads_ratios_same_issuer",
                "warning",
                f"issuer {issuer_id!r} surfaces conflicting ADR/ADS ratios {exposure['adr_ads_ratios']}; conversion requires the verified listing-specific ratio",
                issuer_id=issuer_id,
                adr_ads_ratios=exposure["adr_ads_ratios"],
            )

    # Duplicate research references: same issuer = expected reuse (info); different issuers = collision (warning).
    for ref in sorted(reference_to_issuers):
        issuers_for_ref = reference_to_issuers[ref]
        positions_for_ref = [r["position_index"] for r in records if _text(r.get("research_reference")) == ref and r.get("research_reference") is not None]
        if len(issuers_for_ref) > 1:
            risk = {
                "code": "duplicate_research_reference_across_issuers",
                "severity": "warning",
                "detail": f"research reference {ref!r} is shared by multiple issuers {sorted(issuers_for_ref)}; research coverage would be double-counted if summed per reference",
                "research_reference": ref,
                "issuer_ids": sorted(issuers_for_ref),
                "position_indexes": positions_for_ref,
            }
            double_counting_risks.append(risk)
            add_issue(risk["code"], "warning", risk["detail"], research_reference=ref, issuer_ids=sorted(issuers_for_ref))
        elif len(positions_for_ref) > 1:
            add_issue(
                "duplicate_issuer_research_reference",
                "info",
                f"research reference {ref!r} is reused across {len(positions_for_ref)} positions of issuer {min(issuers_for_ref)!r}; reuse is permitted at issuer level and must be counted once",
                research_reference=ref,
                issuer_ids=sorted(issuers_for_ref),
                position_indexes=positions_for_ref,
            )

    # Price present on one listing but missing on a sibling listing of the same issuer.
    for exposure in issuer_exposures:
        if not exposure["issuer_id"] or len(exposure["listings"]) < 2:
            continue
        priced = [row for row in exposure["listings"] if row.get("market_price") is not None]
        unpriced = [row for row in exposure["listings"] if row.get("market_price") is None]
        if priced and unpriced:
            add_issue(
                "missing_price_on_cross_listing_transfer_blocked",
                "warning",
                "a sibling listing has a price but this listing does not; the price must not be transferred between listings "
                "without verified economic and currency conversion (including any ADR/ADS ratio and FX)",
                issuer_id=exposure["issuer_id"],
                priced_listing_ids=[row.get("listing_id") for row in priced],
                unpriced_position_indexes=[row["position_index"] for row in unpriced],
            )

    # Fund look-through double counting: direct issuer also present underneath a held fund.
    direct_issuer_ids = {_text(row.get("issuer_id")) for row in records if row.get("issuer_id")}
    for record, row in zip(records, rows, strict=False):
        if not _is_fund_like(record):
            continue
        underlying = _nested_first(row, ("underlying_holdings", "lookthrough_holdings", "fund_holdings", "lookthrough"))
        if isinstance(underlying, list) and underlying:
            underlying_ids = {_text(_first(item, ("issuer_id",))) or _text(_first(item, ("ticker", "symbol"))) for item in underlying if isinstance(item, dict)}
            overlap = sorted(iid for iid in underlying_ids if iid and iid in direct_issuer_ids)
            add_issue(
                "fund_lookthrough_exposure_only",
                "info",
                "fund look-through exposure is attributed for exposure analysis only and is never added to NAV a second time",
                position_indexes=[record["position_index"]],
                issuer_id=record.get("issuer_id"),
            )
            if overlap:
                risk = {
                    "code": "fund_lookthrough_double_counting_risk",
                    "severity": "warning",
                    "detail": f"fund look-through overlaps directly held issuer(s) {overlap}; direct NAV plus look-through exposure must not be summed as double economic exposure without attribution",
                    "position_indexes": [record["position_index"]],
                    "overlapping_issuer_ids": overlap,
                }
                double_counting_risks.append(risk)
                add_issue(risk["code"], "warning", risk["detail"], position_indexes=[record["position_index"]], overlapping_issuer_ids=overlap)

    warnings = [issue for issue in issues if issue["severity"] == "warning"]
    errors = [issue for issue in issues if issue["severity"] == "error"]
    instruments_by_id: dict[str, dict] = {}
    for record in records:
        key = _text(record.get("instrument_id")) or f"unresolved:{record.get('symbol') or record.get('listing_id') or record['position_index']}"
        bucket = instruments_by_id.setdefault(
            key,
            {
                "instrument_id": record.get("instrument_id"),
                "symbol": record.get("symbol"),
                "issuer_id": record.get("issuer_id"),
                "listing_ids": [],
                "position_indexes": [],
            },
        )
        if record.get("listing_id") and record["listing_id"] not in bucket["listing_ids"]:
            bucket["listing_ids"].append(record["listing_id"])
        bucket["position_indexes"].append(record["position_index"])

    return {
        "base_currency": base_ccy,
        "portfolio_base_currency": base_ccy,
        "positions": records,
        "listings": records,
        "instruments": [instruments_by_id[key] for key in sorted(instruments_by_id)],
        "issuers": {exposure["issuer_id"]: exposure for exposure in issuer_exposures if exposure["issuer_id"]},
        "issuer_exposures": issuer_exposures,
        "per_issuer_exposure": issuer_exposures,
        "research_reuse": research_reuse,
        "research_reuse_by_issuer": research_reuse,
        "double_counting_risks": double_counting_risks,
        "price_transfer": {
            "allowed_between_listings": False,
            "rule": "never transfer a price between listings without verified economic and currency conversion (including ADR/ADS ratio and FX); missing listing price stays missing",
        },
        "issues": issues,
        "warnings": warnings,
        "warning_messages": [issue["detail"] for issue in warnings],
        "errors": errors,
        "error_messages": [issue["detail"] for issue in errors],
        "summary": {
            "positions_count": len(records),
            "listings_count": len({r.get("listing_id") for r in records if r.get("listing_id")}),
            "instruments_count": len(instruments_by_id),
            "issuers_count": len([e for e in issuer_exposures if e["issuer_id"]]),
            "unresolved_issuer_count": len([e for e in issuer_exposures if not e["issuer_id"]]),
            "issues_count": len(issues),
            "errors_count": len(errors),
            "warnings_count": len(warnings),
            "total_value_base": round(total_value_base, 6) if total_value_base else None,
            "has_errors": bool(errors),
        },
        "note": (
            "Issuer research may be reused across holdings of the same issuer and is counted once per issuer. "
            "Market prices, tradability, currency conversion, broker restrictions and tax lots remain "
            "instrument/listing/lot-specific; a price is never transferred between listings without verified "
            "economic and currency conversion. Trading currency, reporting currency, portfolio base currency "
            "and economic currency exposure are preserved as separate fields."
        ),
    }


def recordic_index(record: dict) -> str:
    return str(record.get("position_index"))


# ---------------------------------------------------------------------------
# WP2 — analysis / cache compatibility contract
# ---------------------------------------------------------------------------


def _extract_schema_version(document: dict):
    if not isinstance(document, dict):
        return None
    for key in _SCHEMA_KEYS:
        value = document.get(key)
        if isinstance(value, dict):
            nested = _first(value, ("version", "schema_version", "name"))
            if nested is not None:
                return nested
            continue
        if value is not None and value != "":
            return value
    for block_name in ("cache", "metadata", "cache_metadata", "provenance"):
        block = document.get(block_name)
        if isinstance(block, dict):
            value = _first(block, (*_SCHEMA_KEYS, "version"))
            if value is not None:
                return value
    return None


def _classify_schema(schema_version):
    """Return (classification, detail) where classification is current/legacy/incompatible/absent."""
    if schema_version is None or (isinstance(schema_version, str) and not schema_version.strip()):
        return "absent", "no schema_version surfaced; compatibility is judged from document structure"
    text = _text(schema_version).lower()
    if text in CURRENT_ANALYSIS_SCHEMAS:
        return "current", f"schema_version {schema_version!r} is a known current analysis schema"
    if text in LEGACY_ANALYSIS_SCHEMAS:
        return "legacy", f"schema_version {schema_version!r} is a legacy analysis schema"
    match = _NUMERIC_VERSION_RE.match(text)
    if match:
        major = int(match.group(1))
        minor = int(match.group(2) or 0)
        if major > 7:
            return "incompatible", f"schema_version {schema_version!r} is newer than the known current analysis schema and cannot be validated by this contract"
        if major == 7 and minor >= 3:
            return "current", f"schema_version {schema_version!r} follows the 7.3+ unified analysis schema line"
        if major in (1, 2) and minor == 0:
            return "current", f"schema_version {schema_version!r} is a known current analysis schema"
        return "legacy", f"schema_version {schema_version!r} predates the current unified analysis schema"
    return "incompatible", f"schema_version {schema_version!r} is not a known current or legacy analysis schema"


def _extract_document_as_of(document: dict):
    if not isinstance(document, dict):
        return None
    value = _first(document, _AS_OF_KEYS)
    if value is not None:
        return value
    point_in_time = document.get("point_in_time")
    if isinstance(point_in_time, dict):
        value = _first(point_in_time, ("requested_as_of", "as_of", "market_retrieved_at"))
        if value is not None:
            return value
    for block_name in ("cache", "metadata"):
        block = document.get(block_name)
        if isinstance(block, dict):
            value = _first(block, (*_AS_OF_KEYS, "requested_as_of"))
            if value is not None:
                return value
    return None


def _is_superseded(document: dict):
    if not isinstance(document, dict):
        return False, ""
    if document.get("superseded") is True:
        return True, "document is explicitly marked superseded"
    if document.get("superseded_by") or document.get("superseded_at"):
        return True, f"document was superseded (superseded_by={document.get('superseded_by')!r})"
    status = _text(document.get("status") or document.get("evidence_status") or document.get("cache_status")).lower()
    if status == "superseded":
        return True, "document status is superseded"
    for block_name in ("cache", "metadata", "provenance"):
        block = document.get(block_name)
        if isinstance(block, dict):
            if block.get("superseded") is True or block.get("superseded_by"):
                return True, f"{block_name} block marks the document superseded"
            if _text(block.get("status")).lower() == "superseded":
                return True, f"{block_name} status is superseded"
    eligibility = document.get("eligibility") if isinstance(document.get("eligibility"), dict) else {}
    flags = eligibility.get("flags") or document.get("flags") or []
    if isinstance(flags, list) and any("superseded" in _text(flag).lower() for flag in flags):
        return True, "eligibility/flags mark the evidence superseded"
    return False, ""


def _unwrap_document(document):
    """Return (analysis_dict, wrapped_bool, wrapper_dict_or_None)."""
    if not isinstance(document, dict):
        return {}, False, None
    # A full analysis itself?
    if any(isinstance(document.get(block), dict) for block in CORE_ANALYSIS_BLOCKS):
        return document, False, None
    for key in _WRAPPER_KEYS:
        inner = document.get(key)
        if isinstance(inner, dict) and any(isinstance(inner.get(block), dict) for block in CORE_ANALYSIS_BLOCKS):
            return inner, True, document
    return document, False, None


def _contract(document, as_of_dt=None) -> dict:
    issues: list[dict] = []

    def add(code, severity, detail, **extra):
        issues.append(_issue(code, severity, detail, **extra))

    if not isinstance(document, dict):
        add(
            "missing_document",
            "error",
            f"analysis document must be a mapping, got {type(document).__name__}",
        )
        return {
            "compatible": False,
            "schema_version": None,
            "legacy": False,
            "issues": issues,
            "as_of": None,
            "as_of_dt": _text(as_of_dt) if as_of_dt is not None else None,
            "as_of_compatible": None,
            "superseded": False,
            "conditional": False,
            "publishable_valuation": None,
            "current_validated_analysis": False,
            "is_current_fully_validated_analysis": False,
            "fully_validated": False,
            "structure": {"full": False, "wrapped": False, "core_blocks_present": [], "core_blocks_missing": list(CORE_ANALYSIS_BLOCKS)},
            "missing_fields": list(CORE_ANALYSIS_BLOCKS),
            "ticker": None,
            "known_schema": False,
            "note": "Incompatible/non-mapping documents are never treated as a current fully validated analysis.",
        }

    analysis, wrapped, wrapper = _unwrap_document(document)
    # Schema may live on the wrapper (cache envelope) or on the analysis itself.
    schema_version = _extract_schema_version(wrapper) if wrapper else None
    if schema_version is None:
        schema_version = _extract_schema_version(analysis)
    classification, schema_detail = _classify_schema(schema_version)
    legacy = classification == "legacy"
    known_schema = classification == "current"

    superseded, superseded_detail = _is_superseded(document)
    if not superseded and wrapped:
        superseded, superseded_detail = _is_superseded(analysis)
    if superseded:
        add("superseded_evidence", "error", superseded_detail or "evidence has been superseded and must not be used as current evidence")

    core_present = [block for block in CORE_ANALYSIS_BLOCKS if isinstance(analysis.get(block), dict)]
    core_missing = [block for block in CORE_ANALYSIS_BLOCKS if block not in core_present]
    structure_full = not core_missing

    # Flat/unwrapped legacy documents (e.g. analysis-enrichment rows) expose valuation-ish
    # fields at the top level without the full identity/market/financial_package/profile schema.
    flat_legacy_fields = [key for key in ("base_value_per_share", "valuation_available", "price", "research_available") if key in analysis]
    looks_flat_legacy = bool(flat_legacy_fields) and not any(isinstance(analysis.get(block), dict) for block in CORE_ANALYSIS_BLOCKS)
    if looks_flat_legacy:
        legacy = True
        add(
            "legacy_unwrapped_document",
            "error",
            "document is a flat/unwrapped legacy result without identity/market/financial_package/profile blocks; it is not a current fully validated analysis",
            fields=flat_legacy_fields,
        )

    if classification == "legacy":
        add("legacy_schema_version", "warning", schema_detail)
    elif classification == "incompatible":
        add("incompatible_schema_version", "error", schema_detail)
    elif classification == "absent" and not structure_full:
        add(
            "missing_schema_version",
            "warning",
            "no schema_version surfaced and the document does not carry the full current analysis structure",
        )

    for block in core_missing:
        # A missing identity/market block in a full-schema context is fatal; in a legacy
        # flat document it is already reported as legacy_unwrapped_document.
        if looks_flat_legacy:
            continue
        severity = "error" if block in ("identity", "market") else "warning"
        if block == "financial_package":
            severity = "error"
        add(
            "missing_field",
            severity,
            f"core analysis block {block!r} is missing or is not a mapping",
            field=block,
        )

    identity = analysis.get("identity") if isinstance(analysis.get("identity"), dict) else {}
    market = analysis.get("market") if isinstance(analysis.get("market"), dict) else {}
    financial_package = analysis.get("financial_package") if isinstance(analysis.get("financial_package"), dict) else {}
    profile = analysis.get("profile") if isinstance(analysis.get("profile"), dict) else {}
    eligibility = analysis.get("eligibility") if isinstance(analysis.get("eligibility"), dict) else {}
    publication = analysis.get("publication") if isinstance(analysis.get("publication"), dict) else {}
    valuation = analysis.get("valuation") if isinstance(analysis.get("valuation"), dict) else {}

    ticker = _first(analysis, ("ticker",)) or _first(identity, ("ticker", "symbol"))
    if structure_full:
        if not ticker:
            add("missing_field", "warning", "identity/ticker is missing; issuer identity is incomplete", field="ticker")
        identifiers = [_first(identity, ("isin", "cik", "lei", "issuer_id")), _first(profile, ("isin", "cik", "lei"))]
        if not any(identifiers):
            add(
                "incomplete_classification",
                "warning",
                "no ISIN/CIK/LEI/issuer_id surfaced in identity/profile; classification identity is incomplete",
                field="identity",
            )
        sector = _first(profile, ("sector",)) or _first(identity, ("sector", "industry")) or _first(market, ("industry", "sector"))
        if not sector or _text(sector).lower() == "unknown":
            add(
                "incomplete_classification",
                "warning",
                "economic classification (sector/industry) is missing or Unknown; the analysis classification is incomplete",
                field="sector",
            )
        if not _first(financial_package, ("reporting_currency",)):
            add(
                "incomplete_classification",
                "warning",
                "financial_package reporting_currency is missing; reporting-currency distinction cannot be verified",
                field="financial_package.reporting_currency",
            )
        if _num(_first(market, ("price",))) is None and analysis.get("price") is None:
            add(
                "missing_market_price",
                "warning",
                "market price is missing in the market block; a missing price is not zero and downstream valuation comparison must be withheld",
                field="market.price",
            )

    # Conditional calculations / publication gate (WP3 invariants).
    conditional = bool(
        eligibility.get("conditional_valuation") or analysis.get("point_estimate_justified") is False or valuation.get("refused") or publication.get("authoritative_valuation_fields_withheld")
    )
    publishable = None
    if eligibility.get("point_estimate_publishable") is not None:
        publishable = bool(eligibility.get("point_estimate_publishable"))
    elif publication.get("authoritative_valuation_fields_withheld") is not None:
        publishable = not bool(publication.get("authoritative_valuation_fields_withheld"))
    elif analysis.get("base_value_per_share_published") is not None or (valuation.get("base_value_per_share") is not None and eligibility.get("valuation_available")):
        publishable = True

    if conditional:
        add(
            "conditional_calculation",
            "warning",
            "valuation is conditional/withheld (diagnostic only); it must not be treated as an authoritative publishable valuation",
            publishable_valuation=publishable,
        )
    if eligibility.get("eligible_for_valuation_driven_allocation") is True and publishable is False:
        add(
            "eligibility_invariant_violation",
            "error",
            "eligible_for_valuation_driven_allocation is True while point_estimate_publishable is False; WP3 requires eligible_for_valuation_driven_allocation implies point_estimate_publishable",
            field="eligibility",
        )
    if publication.get("authoritative_valuation_fields_withheld") and analysis.get("base_value_per_share_published") is not None:
        add(
            "diagnostic_valuation_leakage",
            "error",
            "authoritative valuation fields are withheld but base_value_per_share_published is present; a diagnostic valuation must not leak into authoritative fields",
            field="base_value_per_share_published",
        )

    # as_of handling: document as_of vs requested as_of_dt (date-level comparison).
    doc_as_of_raw = _extract_document_as_of(analysis)
    if doc_as_of_raw is None and wrapper:
        doc_as_of_raw = _extract_document_as_of(wrapper)
    doc_date = _as_date(doc_as_of_raw)
    requested_date = _as_date(as_of_dt)
    as_of_compatible = None
    if requested_date is not None:
        if doc_date is None:
            as_of_compatible = False
            add(
                "missing_as_of",
                "error",
                f"requested as_of {requested_date.isoformat()} but the document surfaces no as_of; point-in-time compatibility cannot be verified",
                field="as_of",
            )
        elif doc_date != requested_date:
            as_of_compatible = False
            add(
                "as_of_mismatch",
                "error",
                f"document as_of {doc_date.isoformat()} differs from requested as_of {requested_date.isoformat()}; "
                "differing reporting timestamps must be handled explicitly, not silently treated as current",
                document_as_of=doc_date.isoformat(),
                requested_as_of=requested_date.isoformat(),
            )
        else:
            as_of_compatible = True
    elif doc_date is None and structure_full:
        add(
            "missing_as_of",
            "warning",
            "document surfaces no as_of; freshness/point-in-time status is unknown",
            field="as_of",
        )

    error_count = sum(1 for issue in issues if issue["severity"] == "error")
    incompatible_schema = classification == "incompatible"
    compatible = bool(structure_full and not legacy and not superseded and not incompatible_schema and error_count == 0)
    if wrapped and compatible:
        pass  # a cache envelope wrapping a full current analysis remains compatible, explicitly unwrapped
    current_validated = bool(compatible and not looks_flat_legacy)

    missing_fields = list(core_missing)
    return {
        "compatible": compatible,
        "schema_version": schema_version,
        "legacy": legacy,
        "issues": issues,
        "as_of": doc_date.isoformat() if doc_date else (str(doc_as_of_raw) if doc_as_of_raw is not None else None),
        "as_of_dt": requested_date.isoformat() if requested_date else (_text(as_of_dt) if as_of_dt is not None else None),
        "as_of_compatible": as_of_compatible,
        "superseded": superseded,
        "conditional": conditional,
        "publishable_valuation": publishable,
        "current_validated_analysis": current_validated,
        "is_current_fully_validated_analysis": current_validated,
        "fully_validated": current_validated,
        "structure": {
            "full": structure_full,
            "wrapped": wrapped,
            "unwrapped_legacy": looks_flat_legacy,
            "core_blocks_present": core_present,
            "core_blocks_missing": core_missing,
            "expected_blocks_present": [b for b in EXPECTED_ANALYSIS_BLOCKS if isinstance(analysis.get(b), dict)],
            "expected_blocks_missing": [b for b in EXPECTED_ANALYSIS_BLOCKS if not isinstance(analysis.get(b), dict)],
        },
        "missing_fields": missing_fields,
        "ticker": ticker,
        "known_schema": known_schema,
        "schema_classification": classification,
        "error_codes": [issue["code"] for issue in issues if issue["severity"] == "error"],
        "warning_codes": [issue["code"] for issue in issues if issue["severity"] == "warning"],
        "has_errors": error_count > 0,
        "note": (
            "Legacy, superseded or incompatible documents are never silently classified as a current fully "
            "validated analysis. Conditional/diagnostic valuations remain compatible as documents only when "
            "explicitly flagged conditional; they are not publishable authoritative valuations."
        ),
    }


def validate_analysis_contract(analysis, *, as_of_dt=None, **kwargs) -> dict:
    """Validate one company-analysis document against the WP2 analysis contract.

    ``analysis`` is expected to be an (unwrapped) full analysis with
    ``identity``/``market``/``financial_package``/``profile`` (plus valuation/eligibility/
    confidence/research) blocks.  Legacy flat results, missing blocks, incomplete
    classifications, conditional calculations and eligibility-invariant violations are
    reported as structured issues; ``compatible`` is False for legacy/incompatible/
    superseded documents.  ``as_of_dt`` (datetime/date/ISO string) is optional; when given,
    a differing document ``as_of`` date is an explicit ``as_of_mismatch`` error.
    """
    if as_of_dt is None:
        as_of_dt = kwargs.get("as_of") or kwargs.get("requested_as_of") or kwargs.get("requested_as_of_dt")
    return _contract(analysis, as_of_dt=as_of_dt)


def analyze_cache_compatibility(document, *, as_of_dt=None, **kwargs) -> dict:
    """Assess compatibility of a cached/wrapped analysis document for reuse.

    Handles cache envelopes wrapping a full analysis, flat legacy cached research,
    incompatible schema versions, superseded evidence and differing ``as_of`` timestamps.
    Pure and deterministic; intended for use by research orchestration before reusing a
    cached result as current evidence.
    """
    if as_of_dt is None:
        as_of_dt = kwargs.get("as_of") or kwargs.get("requested_as_of") or kwargs.get("requested_as_of_dt")
    return _contract(document, as_of_dt=as_of_dt)


__all__ = [
    "CORE_ANALYSIS_BLOCKS",
    "CURRENT_ANALYSIS_SCHEMAS",
    "EXPECTED_ANALYSIS_BLOCKS",
    "LEGACY_ANALYSIS_SCHEMAS",
    "analyze_cache_compatibility",
    "build_portfolio_identity_contract",
    "validate_analysis_contract",
]
