# pylint: disable=line-too-long
"""Milestone 7.2A — instrument currency & economic-exposure model.

A single security conflates several distinct currencies and exposures that the
allocation engine (7.2B) and FX/return attribution (7.2B/7.2D) must not blend:

* **trading currency** — the currency the security is bought/sold in on its
  broker venue (e.g. OM3G trades in EUR on Gettex/Munich);
* **share-class currency** — the fund share class' declared dealing currency
  (e.g. iShares $ Ultrashort Bond UCITS ETF USD (Acc) declares USD);
* **underlying economic currency exposure** — the currency of the assets the
  security actually holds, before hedging (e.g. USD corporate bonds);
* **currency hedging** — whether the share class hedges the underlying exposure
  back to its share-class currency (OM3G is *unhedged*);
* **fixed-income / risk classification** — what economic risk the security
  carries (US investment-grade ultra-short credit), independent of currency.

OM3G is the regression case: it trades in EUR, is a USD share class, holds USD
credit with no hedge, so its *price returns in EUR* already embed USD/EUR FX —
counting the underlying USD exposure again in FX attribution would double-count.
This module therefore computes, per position:

* ``trading_currency`` (price currency the returns are measured in);
* ``share_class_currency`` (declared fund currency);
* ``economic_exposure_currency`` (underlying, pre-hedge) with the weight mix
  when the underlying is multi-currency;
* ``fx_hedged`` (bool) and ``hedge_ratio`` (0..1, exposure hedged to share-class);
* ``asset_risk_class`` (equity / government_bond / corporate_bond / ...);
* ``price_currency_equals_economic`` and a ``double_counting_guard`` flag the
  return/FX attribution uses to split EUR-price returns from USD economic
  exposure without applying FX twice.

The model is deterministic and offline; it reads the economic classification and
persisted provider metadata, and it never guesses a hedge it cannot evidence.
"""

from __future__ import annotations

# Risk classes used by allocation and the FX/return attribution.
RISK_CLASSES = (
    "equity",
    "government_bond",
    "corporate_bond",
    "cash",
    "listed_precious_metal",
    "commodity",
    "crypto",
    "reit",
    "other",
)

# Persisted provider/curated facts for instruments whose currencies cannot be read
# from the broker record alone (trading currency on a foreign venue differs from the
# share-class/underlying currency). Keyed by ISIN first, then base symbol.
CURRENCY_EVIDENCE = {
    "IE00BGCSB447": {
        # OM3G — iShares $ Ultrashort Bond UCITS ETF, USD (Acc).
        "name": "iShares $ Ultrashort Bond UCITS ETF USD (Acc)",
        "share_class_currency": "USD",
        "economic_exposure_currency": "USD",
        "fx_hedged": False,
        "hedge_ratio": 0.0,
        "asset_risk_class": "corporate_bond",
        "instrument_kind": "ucits_etf_fixed_income",
        "source": "issuer_factsheet_ie00bgcsb447",
    },
}

# Curated facts keyed by base symbol (fallback when the ISIN is unavailable).
CURRENCY_EVIDENCE_BY_SYMBOL = {
    "OM3G": CURRENCY_EVIDENCE["IE00BGCSB447"],
}

_HEDGED_NAME_MARKERS = ("HEDGED", "EUR HEDGED", "GBP HEDGED", "USD HEDGED", "(HEDGED)", "HGD")
_FIXED_INCOME_NAME_MARKERS = ("BOND", "TREASURY", "CREDIT", "YIELD", "GOVT", "NOTES", "TIPS", "ULTRASHORT", "ULTRA-SHORT", "CORPORATE")
_CASH_NAME_MARKERS = ("OVERNIGHT", "MONEY MARKET", "MMF", "CASH")
_METAL_NAME_MARKERS = ("PHYSICAL GOLD", "PHYSICAL SILVER", "PHYSICAL PLATINUM", "PHYSICAL PALLADIUM", " ETC")


def _upper(value) -> str:
    return str(value or "").strip().upper()


def asset_risk_class_from(classification: dict, name: str | None = None) -> str:
    """Map a deterministic classification/name to a coarse risk class."""
    asset_class = _upper(classification.get("asset_class")).lower()
    structure = _upper(classification.get("fund_structure"))
    industry = _upper(classification.get("industry"))
    sector = _upper(classification.get("sector"))
    text = _upper(name) or _upper(classification.get("name"))
    if asset_class in {"crypto", "cfd"}:
        return "crypto" if asset_class == "crypto" else "other"
    if asset_class in {"listed_precious_metal", "etc"} or structure == "ETC" or any(m in text for m in _METAL_NAME_MARKERS):
        return "listed_precious_metal"
    if asset_class == "overnight_rate_etf" or any(m in text for m in _CASH_NAME_MARKERS):
        return "cash"
    if asset_class in {"government_bond", "corporate_bond"}:
        return asset_class
    if any(m in text for m in _FIXED_INCOME_NAME_MARKERS) or any(m in industry for m in ("BOND", "TREASURY", "CREDIT")):
        return "government_bond" if ("TREASURY" in text or "GOVT" in text or "GOVERNMENT" in text) else "corporate_bond"
    if asset_class == "reit" or sector == "REAL ESTATE":
        return "reit"
    if asset_class in {"equity", "equity_etf"} or structure == "ETF" or sector not in {"", "UNKNOWN"}:
        return "equity"
    return "other"


def _hedged_from(classification: dict, evidence: dict, name: str | None) -> tuple[bool, float]:
    if "fx_hedged" in evidence:
        return bool(evidence["fx_hedged"]), float(evidence.get("hedge_ratio", 1.0 if evidence["fx_hedged"] else 0.0))
    text = _upper(name) or _upper(classification.get("name"))
    hedged = any(marker in text for marker in _HEDGED_NAME_MARKERS)
    return hedged, (1.0 if hedged else 0.0)


def resolve_instrument_currency(position: dict, instrument: dict, classification: dict | None = None) -> dict:
    """Resolve the five currency/exposure dimensions for one position.

    ``position`` carries the broker ``currency`` (trading/market-value currency);
    ``instrument`` carries ``isin``/``symbol``/``name``; ``classification`` is the
    deterministic economic classification. All outputs are explicit; nothing is
    silently assumed unhedged when a hedge is evidenced, and nothing is relabelled.
    """
    classification = classification or instrument.get("classification") or {}
    isin = _upper(instrument.get("isin") or position.get("isin"))
    base_symbol = _upper(str(instrument.get("symbol") or position.get("symbol") or "").split(".")[0])
    trading_currency = _upper(position.get("currency") or position.get("market_value_currency") or instrument.get("currency") or "")
    name = instrument.get("name") or position.get("name")
    evidence = CURRENCY_EVIDENCE.get(isin) or CURRENCY_EVIDENCE_BY_SYMBOL.get(base_symbol) or {}
    risk_class = evidence.get("asset_risk_class") or asset_risk_class_from(classification, name)

    # Share-class currency: evidenced, else the instrument's declared currency, else the
    # trading currency (a plain listed equity's share class is its trading currency).
    share_class_currency = _upper(evidence.get("share_class_currency") or instrument.get("currency") or trading_currency)
    hedged, hedge_ratio = _hedged_from(classification, evidence, name)

    # Underlying economic exposure currency: evidenced, else the share-class currency for a
    # non-hedged fund/security. A hedged share class has (essentially) the underlying currency
    # reduced toward the hedging currency, tracked via hedge_ratio rather than relabelled here.
    if evidence.get("economic_exposure_currency"):
        economic_currency = _upper(evidence["economic_exposure_currency"])
        evidence_source = evidence.get("source", "curated_evidence")
        confidence = "high"
    else:
        economic_currency = share_class_currency
        evidence_source = "derived_from_share_class"
        confidence = "medium" if share_class_currency else "low"

    price_currency_equals_economic = bool(trading_currency and economic_currency and trading_currency == economic_currency)
    # Double-counting guard: if the price is already quoted in a different currency than the
    # underlying exposure and the instrument is not hedged, the price returns in the trading
    # currency ALREADY embed that FX move; FX attribution must not add it again.
    # A hedge isolates the exposure from price FX; otherwise a trading/economic currency gap
    # means the price already embeds it.
    price_embeds_economic_fx = not (hedged and hedge_ratio > 0) and bool(trading_currency and economic_currency and trading_currency != economic_currency)
    return {
        "isin": isin or None,
        "symbol": base_symbol or None,
        "trading_currency": trading_currency or None,
        "share_class_currency": share_class_currency or None,
        "economic_exposure_currency": economic_currency or None,
        "fx_hedged": hedged,
        "hedge_ratio": round(hedge_ratio, 4),
        "asset_risk_class": risk_class,
        "price_currency_equals_economic": price_currency_equals_economic,
        "price_embeds_economic_fx_move": price_embeds_economic_fx,
        "double_counting_guard": {
            "economic_fx_already_in_price": price_embeds_economic_fx,
            "rule": (
                "When the price is quoted in the trading currency and differs from the economic exposure "
                "currency and is unhedged, the price return already contains the FX move; FX attribution counts "
                "it once (in the price), not again as a separate exposure contribution."
                if price_embeds_economic_fx
                else "No embedded FX in price (currencies equal or hedged); exposure FX may be attributed separately."
            ),
        },
        "evidence_source": evidence_source,
        "confidence": confidence,
        "name": name,
    }


def currency_exposure_bridge(positions: list[dict], portfolio: dict) -> dict:
    """Aggregate trading vs economic currency exposure across positions (no double counting).

    Returns NAV-weighted exposure by trading currency and by economic currency, the
    translation/FX component that is *already inside* listed prices, and the residual
    economic exposure that needs separate FX attribution.
    """
    instruments = portfolio.get("instruments") or {}
    base_currency = _upper(portfolio.get("base_currency") or "EUR")
    trading_exposure: dict[str, float] = {}
    economic_exposure: dict[str, float] = {}
    embedded_fx_value = 0.0
    hedged_value = 0.0
    total = 0.0
    unresolved = []
    rows = []
    for position in positions:
        instrument = instruments.get(position.get("instrument_id")) or {}
        model = resolve_instrument_currency(position, instrument, instrument.get("classification"))
        value = float(position.get("market_value_base") or 0.0)
        total += value
        tc = model["trading_currency"] or "Unknown"
        ec = model["economic_exposure_currency"] or "Unknown"
        trading_exposure[tc] = trading_exposure.get(tc, 0.0) + value
        economic_exposure[ec] = economic_exposure.get(ec, 0.0) + value
        if model["double_counting_guard"]["economic_fx_already_in_price"]:
            embedded_fx_value += value
        if model["fx_hedged"]:
            hedged_value += value
        if model["confidence"] == "low":
            unresolved.append(position.get("symbol") or position.get("instrument_id"))
        rows.append({"instrument_id": position.get("instrument_id"), "symbol": position.get("symbol"), "value_base": round(value, 2), **model})
    return {
        "base_currency": base_currency,
        "trading_currency_exposure": _pct(trading_exposure, total),
        "economic_currency_exposure": _pct(economic_exposure, total),
        "embedded_fx_in_price_value_base": round(embedded_fx_value, 2),
        "embedded_fx_in_price_fraction": round(embedded_fx_value / total, 6) if total else None,
        "hedged_value_base": round(hedged_value, 2),
        "hedged_fraction": round(hedged_value / total, 6) if total else None,
        "unresolved_currency_instruments": sorted({symbol for symbol in unresolved if symbol}),
        "positions": rows,
        "note": (
            "Trading-currency exposure is where prices/returns are denominated; economic-currency exposure is "
            "the underlying asset currency before hedging. Embedded-FX value is already inside listed prices and "
            "must not be re-added by FX attribution (double-counting guard). Values are NAV-share fractions."
        ),
    }


def _pct(exposure: dict[str, float], total: float) -> dict[str, float]:
    if total <= 0:
        return {key: 0.0 for key in exposure}
    return {key: round(value / total, 6) for key, value in sorted(exposure.items())}
