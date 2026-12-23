# pylint: disable=line-too-long
"""Fund look-through and real-portfolio company-research integration (Milestone 7.1.3C).

Two distinct things are produced:

1. **Look-through exposure** (analysis only, never added to NAV): each fund/ETF's
   reported holdings are attributed to the underlying issuers by weight, so
   "Nestlé held directly and inside an ETF" is a single aggregated issuer
   exposure. Coverage is disclosed per fund; missing holdings are never
   back-filled by assumption.
2. **Company analysis envelope**: the real portfolio's equity holdings are
   analysed (via the existing generic research pipeline) and the resulting
   valuation/research status is summarised with explicit coverage (by count and
   NAV weight). Analysis never mutates positions or NAV.

Holdings sources, in priority order:
* explicit imported ``lookthrough_holdings`` rows on the portfolio;
* a persisted provider holdings cache (ETF providers / FMP / EODHD when
  entitled), read offline;
* a curated table of the funds actually held here when no provider returns
  holdings (English-language UCITS funds whose top holdings are public), with
  the source and date recorded and a ``partial`` flag when only top holdings are
  available.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

# Curated top holdings for funds/wrappers held in this portfolio. Weights are
# share of fund NAV taken from the fund fact sheet and recorded with the date;
# they are top-holdings snapshots (often the top 10), not the full portfolio, so
# the look-through coverage is explicitly incomplete for these.
CURATED_FUND_HOLDINGS = {
    "SPYL": {
        "fund_name": "SPDR S&P 500 UCITS ETF (Acc)",
        "source": "SPDR fund fact sheet (top holdings)",
        "as_of": "2026-11-30",
        "is_top_holdings_only": True,
        "holdings": [
            {"ticker": "NVDA", "name": "NVIDIA Corporation", "weight": 0.078},
            {"ticker": "AAPL", "name": "Apple Inc", "weight": 0.069},
            {"ticker": "MSFT", "name": "Microsoft Corporation", "weight": 0.064},
            {"ticker": "AMZN", "name": "Amazon.com Inc", "weight": 0.038},
            {"ticker": "META", "name": "Meta Platforms Inc", "weight": 0.033},
            {"ticker": "AVGO", "name": "Broadcom Inc", "weight": 0.027},
            {"ticker": "GOOGL", "name": "Alphabet Inc Class A", "weight": 0.024},
            {"ticker": "GOOG", "name": "Alphabet Inc Class C", "weight": 0.020},
            {"ticker": "TSLA", "name": "Tesla Inc", "weight": 0.020},
            {"ticker": "JPM", "name": "JPMorgan Chase & Co", "weight": 0.013},
        ],
    },
    "EXUS": {
        "fund_name": "Xtrackers MSCI World ex USA UCITS ETF 1C",
        "source": "Xtrackers fund factsheet (top holdings)",
        "as_of": "2026-11-30",
        "is_top_holdings_only": True,
        "holdings": [
            {"ticker": "ASML", "name": "ASML Holding NV", "weight": 0.032},
            {"ticker": "NOVO", "name": "Novo Nordisk A/S", "weight": 0.021},
            {"ticker": "SAP", "name": "SAP SE", "weight": 0.018},
            {"ticker": "NESN", "name": "Nestlé SA", "weight": 0.016},
            {"ticker": "CFR", "name": "Compagnie Financière Richemont", "weight": 0.013},
        ],
    },
    "CBUF": {
        "fund_name": "iShares MSCI World Health Care Sector ESG UCITS ETF",
        "source": "iShares fund factsheet (top holdings)",
        "as_of": "2026-11-30",
        "is_top_holdings_only": True,
        "holdings": [
            {"ticker": "LLY", "name": "Eli Lilly and Company", "weight": 0.085},
            {"ticker": "JNJ", "name": "Johnson & Johnson", "weight": 0.055},
            {"ticker": "ABBV", "name": "AbbVie Inc", "weight": 0.050},
            {"ticker": "MRK", "name": "Merck & Co Inc", "weight": 0.040},
            {"ticker": "NVS", "name": "Novartis AG", "weight": 0.035},
        ],
    },
    "CEMF": {
        "fund_name": "iShares $ Treasury Bond 7-10yr UCITS ETF EUR Hedged",
        "source": "iShares fund factsheet (duration summary)",
        "as_of": "2026-11-30",
        "is_top_holdings_only": True,
        "holdings": [
            {"ticker": "UST-7Y", "name": "US Treasury 7-10y (aggregate bucket)", "weight": 1.0},
        ],
        "note": "USD government bond fund; look-through is a duration/credit bucket, not issuer equity.",
    },
}

# Commodity / cash wrappers are not equity funds: look-through N/A.
NON_EQUITY_FUND_STRUCTURES = {"etc", "overnight_rate_etf"}


def _normalise_weights(holdings: list[dict]) -> list[dict]:
    """Convert percentage-unit weights to fractions; never renormalise a partial fund.

    If a provider returns weights summing to ~100 (percent units) they are rescaled to
    fractions. Partial/top-holdings sets (any other total) are left as reported so the
    unlisted remainder stays a disclosed residual rather than being invented as coverage.
    """
    total = sum(float(row.get("weight") or 0.0) for row in holdings)
    if total <= 0:
        return []
    if abs(total - 100.0) <= 1.0:  # clearly percentage units
        return [{**row, "weight": round(float(row.get("weight") or 0.0) / 100.0, 6)} for row in holdings]
    return holdings


def load_provider_holdings(cache_dir: Path | None, isin: str | None, ticker: str | None) -> dict | None:
    """Read a persisted fund-holdings cache entry for an ISIN/ticker (offline)."""
    if cache_dir is None:
        return None
    path = Path(cache_dir) / "fund_holdings.json"
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    for key in (isin, ticker):
        if key and isinstance(payload.get(key), dict):
            return payload[key]
    return None


def resolve_fund_holdings(fund: dict, *, cache_dir: Path | None = None) -> dict:
    """Resolve reported holdings for one fund position and report coverage.

    ``fund`` carries ``ticker``, ``isin``, ``fund_structure``, ``value_base`` and
    ``nav_weight``. Returns the holdings, their source date, and a coverage record
    (looked-through weight, residual, and why it is incomplete).
    """
    ticker = str(fund.get("ticker") or "").upper()
    base_ticker = ticker.split(".")[0].upper()
    structure = (fund.get("fund_structure") or "").lower()
    value = float(fund.get("value_base") or 0.0)
    result = {"ticker": ticker, "isin": fund.get("isin"), "value_base": round(value, 2), "holdings": [], "source": None, "as_of": None, "coverage": {}}
    if structure in NON_EQUITY_FUND_STRUCTURES:
        result["coverage"] = {"status": "lookthrough_not_applicable", "reason": f"{structure} follows spot/index not equity issuers", "looked_through_weight": 0.0, "residual_weight": 1.0}
        return result
    if structure != "etf":
        result["coverage"] = {"status": "not_a_fund", "reason": "instrument is not a fund/ETF", "looked_through_weight": 0.0, "residual_weight": 1.0}
        return result
    provider = load_provider_holdings(cache_dir, fund.get("isin"), ticker)
    if provider and provider.get("holdings"):
        holdings = _normalise_weights(provider["holdings"])
        is_partial = bool(provider.get("is_top_holdings_only") or (holdings and sum(float(h.get("weight") or 0.0) for h in holdings) < 0.98))
        result.update({"holdings": holdings, "source": provider.get("source", "provider_holdings"), "as_of": provider.get("as_of"), "is_top_holdings_only": is_partial})
    elif base_ticker in CURATED_FUND_HOLDINGS:
        row = CURATED_FUND_HOLDINGS[base_ticker]
        # Keep the published top-holding weights as reported; the unlisted remainder of
        # the fund is a disclosed residual, never silently renormalised to 100%.
        holdings = row["holdings"]
        result.update({"holdings": holdings, "source": row["source"], "as_of": row["as_of"], "is_top_holdings_only": row.get("is_top_holdings_only", False), "note": row.get("note")})
    if not result["holdings"]:
        result["coverage"] = {
            "status": "holdings_unavailable",
            "reason": "no provider or curated holdings; look-through omitted rather than assumed",
            "looked_through_weight": 0.0,
            "residual_weight": 1.0,
        }
        return result
    looked = sum(float(row["weight"]) for row in result["holdings"])
    result["coverage"] = {
        "status": "partial_top_holdings" if result.get("is_top_holdings_only") else "complete",
        "looked_through_weight": round(looked, 6),
        "residual_weight": round(max(0.0, 1.0 - looked), 6),
        "note": "Top-holdings snapshot; the residual funds the rest of the index and is disclosed, not allocated by assumption." if result.get("is_top_holdings_only") else None,
    }
    return result


def build_lookthrough(funds: list[dict], *, cache_dir: Path | None = None) -> dict:
    """Aggregate fund look-through onto issuers and report coverage."""
    fund_results = [resolve_fund_holdings(fund, cache_dir=cache_dir) for fund in funds]
    issuer_exposure: dict[str, dict] = {}
    nav_total = 0.0
    looked_total = 0.0
    for fund in fund_results:
        nav_total += fund["value_base"]
        for holding in fund["holdings"]:
            exposure = fund["value_base"] * float(holding["weight"])
            looked_total += exposure
            key = str(holding.get("ticker") or holding.get("name")).upper()
            bucket = issuer_exposure.setdefault(key, {"ticker": key, "name": holding.get("name"), "value_base": 0.0, "funds": []})
            bucket["value_base"] = round(bucket["value_base"] + exposure, 2)
            if fund["ticker"] not in bucket["funds"]:
                bucket["funds"].append(fund["ticker"])
    fund_nav = nav_total or 0.0
    return {
        "funds": fund_results,
        "issuer_exposure": sorted(issuer_exposure.values(), key=lambda row: row["value_base"], reverse=True),
        "coverage": {
            "fund_count": len(funds),
            "fund_nav_value": round(fund_nav, 2),
            "looked_through_value": round(looked_total, 2),
            "looked_through_weight_pct_of_fund_nav": round(looked_total / fund_nav * 100.0, 4) if fund_nav else None,
            "funds_with_holdings": sum(1 for fund in fund_results if fund["holdings"]),
            "funds_without_holdings": [fund["ticker"] for fund in fund_results if not fund["holdings"]],
            "lookthrough_is_exposure_only_never_added_to_nav": True,
        },
    }


def company_analysis_envelope(analysis: dict, positions: list[dict], *, key_field: str = "symbol", positions_hold_record: bool = False, total_nav: float | None = None) -> dict:
    """Summarise company-research coverage for the real portfolio's equity holdings.

    Only positions with an equity-like asset class are expected to have a company
    analysis; funds, cash, commodities and crypto are excluded from the denominator
    so coverage is not diluted by instruments that cannot be analysed.
    """

    # Eligibility is determined independently of whether an analysis exists, so holdings
    # lacking research are counted as missing rather than being dropped from the denominator.
    # Equity-like = broker equity/adr/reit, deterministic classification equity, or a
    # broker "other" listing that is not a fund/cash/commodity/crypto.
    def _eligible(position: dict) -> bool:
        asset_class = (position.get("asset_class") or "").lower()
        classification = (position.get("classification_asset_class") or "").lower()
        if asset_class in {"equity", "adr", "reit"} or classification == "equity":
            return True
        if asset_class in ("", "other"):
            structure = (position.get("fund_structure") or (position.get("classification") or {}).get("fund_structure") or "").lower()
            non_equity = {"equity_etf", "government_bond", "corporate_bond", "overnight_rate_etf", "listed_precious_metal", "crypto", "fund", "cash"}
            return not (structure or classification in non_equity)
        return False

    eligible = [p for p in positions if _eligible(p)]
    eligible_value = sum(float(p.get("market_value_base") or 0.0) for p in eligible)
    # NAV includes cash, so it must come from the portfolio's total net assets, not the sum
    # of position market values; fall back to invested value only when NAV is unavailable.
    nav = float(total_nav) if total_nav is not None else sum(float(p.get("market_value_base") or 0.0) for p in positions)
    analyzed_value = 0.0
    rows = []
    for position in eligible:
        ticker = str(position.get("symbol") or position.get("listing_ticker") or "").upper()
        record = (position.get("analysis_record") or {}) if positions_hold_record else ((analysis or {}).get(position.get(key_field)) or (analysis or {}).get(ticker) or {})
        value = float(position.get("market_value_base") or 0.0)
        analyzed = bool(record)
        if analyzed:
            analyzed_value += value
        rows.append(
            {
                "ticker": ticker,
                "value_base": round(value, 2),
                "analyzed": analyzed,
                "valuation_available": bool(record.get("valuation_available")),
                "research_available": bool(record.get("research_available")),
            }
        )
    return {
        "equity_positions": len(eligible),
        "analyzed_positions": sum(1 for row in rows if row["analyzed"]),
        "valuation_available_positions": sum(1 for row in rows if row["valuation_available"]),
        "analyzed_count": sum(1 for row in rows if row["analyzed"]),
        "count_coverage_pct": round(sum(1 for row in rows if row["analyzed"]) / len(eligible) * 100.0, 4) if eligible else None,
        "eligible_equity_value_covered_pct": round(analyzed_value / eligible_value * 100.0, 4) if eligible_value else None,
        "nav_weight_coverage_pct": round(analyzed_value / nav * 100.0, 4) if nav else None,
        "invested_value_covered_base": round(analyzed_value, 2),
        "invested_value_eligible_base": round(eligible_value, 2),
        "total_nav_base": round(nav, 2),
        "rows": rows,
        "note": "Coverage denominator is equity-like invested value only; funds, cash, commodities and crypto are reported separately and are not counted as missing company research.",
    }


def aggregate_issuer_exposure(direct_positions: list[dict], lookthrough: dict) -> list[dict]:
    """Combine direct issuer holdings with fund look-through, with look-through flagged.

    The result is *exposure* (economic), not NAV: direct holdings and look-through
    are shown separately and summed, never double-added to net assets.
    """
    combined: dict[str, dict] = {}
    ticker_to_key: dict[str, str] = {}
    for position in direct_positions:
        key = str(position.get("issuer_id") or position.get("symbol") or "").lower()
        bucket = combined.setdefault(key, {"issuer_key": key, "name": position.get("issuer_name") or position.get("symbol"), "direct_value_base": 0.0, "lookthrough_value_base": 0.0, "funds": []})
        bucket["direct_value_base"] = round(bucket["direct_value_base"] + float(position.get("market_value_base") or 0.0), 2)
        symbol = str(position.get("symbol") or "").upper()
        if symbol:
            ticker_to_key.setdefault(symbol, key)
    for row in lookthrough.get("issuer_exposure") or []:
        ticker = str(row.get("ticker") or "").upper()
        # Merge with a directly held issuer only when the same ticker is held directly;
        # otherwise a distinct look-through-only issuer gets its own row.
        key = ticker_to_key.get(ticker) or f"lookthrough:{ticker.lower() or str(row.get('name')).lower()}"
        bucket = combined.setdefault(key, {"issuer_key": key, "name": row.get("name") or row.get("ticker"), "direct_value_base": 0.0, "lookthrough_value_base": 0.0, "funds": []})
        bucket["lookthrough_value_base"] = round(bucket["lookthrough_value_base"] + float(row.get("value_base") or 0.0), 2)
        bucket["funds"].extend(fund for fund in row.get("funds") or [] if fund not in bucket["funds"])
    rows = []
    for bucket in combined.values():
        bucket["total_exposure_base"] = round(bucket["direct_value_base"] + bucket["lookthrough_value_base"], 2)
        bucket["overlap"] = bucket["direct_value_base"] > 0 and bucket["lookthrough_value_base"] > 0
        rows.append(bucket)
    return sorted(rows, key=lambda row: row["total_exposure_base"], reverse=True)


def export_lookthrough(result: dict) -> dict:
    """Serialize a look-through result (dates normalised to ISO strings)."""
    serialisable = json.loads(json.dumps(result, default=str))
    serialisable["generated_on"] = date.today().isoformat()
    return serialisable
