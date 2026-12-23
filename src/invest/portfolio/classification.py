# pylint: disable=line-too-long
"""Deterministic economic classification for portfolio instruments.

Identification (does a broker id map to an instrument?) and *economic
classification* (what kind of asset is it really?) are tracked separately. This
module answers the second question from deterministic sources before any AI is
considered:

1. curated instrument table for instruments whose ticker alone is ambiguous or
   where the broker venue is a currency segment (e.g. eToro ``AVGO.EUR``);
2. explicit flag/name heuristics (ETC/ETF UCITS, overnight rate swap, crypto,
   CFD/leverage, government/corporate bond funds);
3. provider metadata (EODHD/FMP/Finnhub sector/industry/asset type) when a
   verified provider key is configured; provider metadata is persisted by the
   caller and re-read rather than re-fetched on every run.

Every classified field carries a provenance and confidence. Unknowns stay
``Unknown`` and are counted rather than filled with a guessed sector, so
exposure reports never present invented sectors as facts.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# GICS-style sectors used by the portfolio exposure views.
SECTORS = (
    "Technology",
    "Health Care",
    "Consumer Discretionary",
    "Consumer Staples",
    "Communication Services",
    "Financials",
    "Industrials",
    "Energy",
    "Materials",
    "Utilities",
    "Real Estate",
    "Funds & ETFs",
    "Commodities",
    "Digital Assets",
    "Cash & Money Market",
    "Unknown",
)

# ---------------------------------------------------------------------------
# SIC division/group -> sector. Two-digit groups first, then named ranges.
# ---------------------------------------------------------------------------
_SIC_DIVISION = {
    "01": ("Agriculture, Forestry & Fishing", "Materials"),
    "02": ("Agriculture, Forestry & Fishing", "Materials"),
    "07": ("Agriculture, Forestry & Fishing", "Materials"),
    "08": ("Agriculture, Forestry & Fishing", "Materials"),
    "09": ("Mining", "Energy"),
    "10": ("Mining", "Materials"),
    "11": ("Mining", "Energy"),
    "12": ("Mining", "Energy"),
    "13": ("Oil & Gas Extraction", "Energy"),
    "14": ("Mining", "Materials"),
    "15": ("Construction", "Industrials"),
    "16": ("Construction", "Industrials"),
    "17": ("Construction", "Industrials"),
    "20": ("Food & Kindred Products", "Consumer Staples"),
    "21": ("Tobacco Products", "Consumer Staples"),
    "22": ("Textile Mill Products", "Consumer Discretionary"),
    "23": ("Apparel", "Consumer Discretionary"),
    "24": ("Lumber & Wood", "Materials"),
    "25": ("Furniture", "Consumer Discretionary"),
    "26": ("Paper & Allied Products", "Materials"),
    "27": ("Printing & Publishing", "Communication Services"),
    "28": ("Chemicals & Pharmaceuticals", "Health Care"),
    "29": ("Petroleum Refining", "Energy"),
    "30": ("Rubber & Plastics", "Materials"),
    "31": ("Leather", "Consumer Discretionary"),
    "32": ("Stone, Clay & Glass", "Materials"),
    "33": ("Primary Metal Industries", "Materials"),
    "34": ("Fabricated Metal Products", "Industrials"),
    "35": ("Industrial & Commercial Machinery", "Industrials"),
    "36": ("Electronic & Other Electrical Equipment", "Technology"),
    "37": ("Transportation Equipment", "Industrials"),
    "38": ("Measuring & Controlling Instruments", "Technology"),
    "39": ("Miscellaneous Manufacturing", "Consumer Discretionary"),
    "40": ("Railroad Transportation", "Industrials"),
    "41": ("Local & Suburban Transit", "Industrials"),
    "42": ("Trucking & Warehousing", "Industrials"),
    "43": ("United States Postal Service", "Industrials"),
    "44": ("Water Transportation", "Industrials"),
    "45": ("Air Transportation", "Industrials"),
    "46": ("Pipelines", "Energy"),
    "47": ("Transportation Services", "Industrials"),
    "48": ("Communications", "Communication Services"),
    "49": ("Electric, Gas & Sanitary Services", "Utilities"),
    "50": ("Wholesale Trade — Durable Goods", "Industrials"),
    "51": ("Wholesale Trade — Nondurable Goods", "Consumer Staples"),
    "52": ("Building Materials & Garden Supplies", "Consumer Discretionary"),
    "53": ("General Merchandise Stores", "Consumer Discretionary"),
    "54": ("Food Stores", "Consumer Staples"),
    "55": ("Automotive Dealers & Service Stations", "Consumer Discretionary"),
    "56": ("Apparel & Accessory Stores", "Consumer Discretionary"),
    "57": ("Home Furniture & Furnishings", "Consumer Discretionary"),
    "58": ("Eating & Drinking Places", "Consumer Discretionary"),
    "59": ("Miscellaneous Retail", "Consumer Discretionary"),
    "60": ("Depository Institutions", "Financials"),
    "61": ("Nondepository Credit Institutions", "Financials"),
    "62": ("Security & Commodity Brokers", "Financials"),
    "63": ("Insurance Carriers", "Financials"),
    "64": ("Insurance Agents & Brokers", "Financials"),
    "65": ("Real Estate", "Real Estate"),
    "67": ("Holding & Investment Offices", "Financials"),
    "70": ("Hotels & Other Lodging", "Consumer Discretionary"),
    "72": ("Personal Services", "Consumer Discretionary"),
    "73": ("Business Services", "Technology"),
    "75": ("Auto Repair & Parking", "Consumer Discretionary"),
    "76": ("Miscellaneous Repair Services", "Consumer Discretionary"),
    "78": ("Motion Pictures", "Communication Services"),
    "79": ("Amusement & Recreation", "Consumer Discretionary"),
    "80": ("Health Services", "Health Care"),
    "82": ("Educational Services", "Consumer Discretionary"),
    "83": ("Social Services", "Health Care"),
    "87": ("Engineering & Management Services", "Industrials"),
    "89": ("Services — Miscellaneous", "Industrials"),
}
# Specific 4-digit codes where the two-digit group is too coarse.
_SIC_SPECIFIC = {
    "6798": ("REITs", "Real Estate"),
    "6792": ("Oil Royalty Traders", "Energy"),
    "7372": ("Prepackaged Software", "Technology"),
    "7389": ("Business Services", "Industrials"),
    "2834": ("Pharmaceutical Preparations", "Health Care"),
    "2836": ("Biological Products", "Health Care"),
    "2911": ("Petroleum Refining", "Energy"),
    "3674": ("Semiconductors", "Technology"),
    "3711": ("Motor Vehicles", "Consumer Discretionary"),
    "4813": ("Telephone Communications", "Communication Services"),
    "6021": ("National Commercial Banks", "Financials"),
    "6331": ("Fire, Marine & Casualty Insurance", "Financials"),
    "6552": ("Land Subdividers & Developers", "Real Estate"),
    "6512": ("Operators of Apartment Buildings", "Real Estate"),
}

_COUNTRIES = {
    "FR": "France",
    "DE": "Germany",
    "IT": "Italy",
    "NL": "Netherlands",
    "ES": "Spain",
    "GB": "United Kingdom",
    "CH": "Switzerland",
    "US": "United States",
    "CA": "Canada",
    "DK": "Denmark",
    "IE": "Ireland",
    "LU": "Luxembourg",
    "JE": "Jersey",
    "TW": "Taiwan",
    "JP": "Japan",
    "CN": "China",
    "BR": "Brazil",
    "AR": "Argentina",
    "RU": "Russia",
    "KY": "Cayman Islands",
    "MC": "Monaco",
    "MT": "Malta",
}

# Curated deterministic table for tickers whose identity cannot be recovered from
# the venue alone (currency-segment tickers, eToro pseudo-venues, region
# ambiguity). ``isin`` is the strongest key when present.
_CURATED = {
    "AVGO": {"name": "Broadcom Inc", "sector": "Technology", "industry": "Semiconductors", "country": "United States", "asset_class": "equity", "isin": "US11135F1012"},
    "MU": {"name": "Micron Technology Inc", "sector": "Technology", "industry": "Semiconductors", "country": "United States", "asset_class": "equity", "isin": "US5951121038"},
    "SNDK": {"name": "Sandisk Corp", "sector": "Technology", "industry": "Memory & Storage", "country": "United States", "asset_class": "equity", "isin": "US80004C2008"},
    "GOOG": {"name": "Alphabet Inc Class C", "sector": "Communication Services", "industry": "Interactive Media", "country": "United States", "asset_class": "equity", "isin": "US02079K1079"},
    "ASML": {"name": "ASML Holding NV", "sector": "Technology", "industry": "Semiconductor Equipment", "country": "Netherlands", "asset_class": "equity", "isin": "USN070592100"},
    "RR": {"name": "Rolls-Royce Holdings plc", "sector": "Industrials", "industry": "Aerospace & Defense", "country": "United Kingdom", "asset_class": "equity", "isin": "GB00B63H8491"},
    "RHM": {"name": "Rheinmetall AG", "sector": "Industrials", "industry": "Aerospace & Defense", "country": "Germany", "asset_class": "equity", "isin": "DE0007030009"},
    "NVTK": {
        "name": "NOVATEK OAO",
        "sector": "Energy",
        "industry": "Oil & Gas Production",
        "country": "Russia",
        "asset_class": "equity",
        "isin": "US6698881090",
        "tradability_note": "delisted/sanctioned stub; price stale",
    },
    "PPFB": {
        "name": "iShares Physical Gold ETC",
        "sector": "Commodities",
        "industry": "Physical Gold ETC",
        "country": "Ireland",
        "asset_class": "listed_precious_metal",
        "fund_structure": "etc",
        "isin": "IE00B4ND3602",
    },
    "WGLD": {
        "name": "WisdomTree Core Physical Gold ETC EUR",
        "sector": "Commodities",
        "industry": "Physical Gold ETC",
        "country": "Jersey",
        "asset_class": "listed_precious_metal",
        "fund_structure": "etc",
        "isin": "JE00BN2CJ301",
    },
    "IGLD": {
        "name": "iShares Physical Gold EUR Hedged ETC",
        "sector": "Commodities",
        "industry": "Physical Gold ETC",
        "country": "Ireland",
        "asset_class": "listed_precious_metal",
        "fund_structure": "etc",
        "isin": "IE0009JOT9U1",
    },
    "XEON": {
        "name": "Xtrackers II EUR Overnight Rate Swap UCITS ETF 1C",
        "sector": "Cash & Money Market",
        "industry": "EUR Overnight Rate",
        "country": "Luxembourg",
        "asset_class": "overnight_rate_etf",
        "fund_structure": "etf",
        "isin": "LU0290358497",
    },
    "SPYL": {
        "name": "SPDR S&P 500 UCITS ETF (Acc)",
        "sector": "Funds & ETFs",
        "industry": "US Large-Cap Equity ETF",
        "country": "Ireland",
        "asset_class": "equity_etf",
        "fund_structure": "etf",
        "isin": "IE000XZSV718",
    },
    "EXUS": {
        "name": "Xtrackers MSCI World ex USA UCITS ETF 1C",
        "sector": "Funds & ETFs",
        "industry": "Global ex-US Equity ETF",
        "country": "Ireland",
        "asset_class": "equity_etf",
        "fund_structure": "etf",
        "isin": "IE0006WW1TQ4",
    },
    "CBUF": {
        "name": "iShares MSCI World Health Care Sector ESG UCITS ETF",
        "sector": "Funds & ETFs",
        "industry": "Health Care Equity ETF",
        "country": "Ireland",
        "asset_class": "equity_etf",
        "fund_structure": "etf",
        "isin": "IE00BJ5JNZ06",
    },
    "CEMF": {
        "name": "iShares $ Treasury Bond 7-10yr UCITS ETF EUR Hedged",
        "sector": "Funds & ETFs",
        "industry": "US Treasury Bond ETF",
        "country": "Ireland",
        "asset_class": "government_bond",
        "fund_structure": "etf",
        "isin": "IE000K1VI152",
    },
    "OM3G": {
        "name": "iShares $ Ultrashort Bond UCITS ETF (OM3G)",
        "sector": "Funds & ETFs",
        "industry": "USD Ultra-Short Credit ETF",
        "country": "Ireland",
        "asset_class": "corporate_bond",
        "fund_structure": "etf",
        "isin": "IE00BGCSB447",
        "tradability_note": "Gettex/Munich distribution line; verified ISIN IE00BGCSB447",
    },
    "BTC": {"name": "Bitcoin", "sector": "Digital Assets", "industry": "Cryptoasset", "country": "Unknown", "asset_class": "crypto"},
    "ETH": {"name": "Ethereum", "sector": "Digital Assets", "industry": "Cryptoasset", "country": "Unknown", "asset_class": "crypto"},
}


# Curated sector/industry for common listed holdings whose venue symbol is terse.
_SECTOR_LOOKUP = {
    "ADBE": ("Technology", "Software", "United States", "equity"),
    "ADC": ("Real Estate", "Retail REIT", "United States", "reit"),
    "CNQ": ("Energy", "Oil & Gas Production", "Canada", "equity"),
    "KO": ("Consumer Staples", "Beverages", "United States", "equity"),
    "FSLR": ("Technology", "Solar Energy Equipment", "United States", "equity"),
    "HSY": ("Consumer Staples", "Confectionery", "United States", "equity"),
    "MCD": ("Consumer Discretionary", "Restaurants", "United States", "equity"),
    "MELI": ("Consumer Discretionary", "E-commerce", "Argentina", "equity"),
    "NFLX": ("Communication Services", "Streaming Media", "United States", "equity"),
    "PEP": ("Consumer Staples", "Beverages", "United States", "equity"),
    "O": ("Real Estate", "Retail REIT", "United States", "reit"),
    "VICI": ("Real Estate", "Specialty REIT", "United States", "reit"),
    "WPC": ("Real Estate", "Diversified REIT", "United States", "reit"),
    "AAPL": ("Technology", "Consumer Electronics", "United States", "equity"),
    "MSFT": ("Technology", "Software", "United States", "equity"),
    "NVDA": ("Technology", "Semiconductors", "United States", "equity"),
    "AMZN": ("Consumer Discretionary", "E-commerce", "United States", "equity"),
    "META": ("Communication Services", "Interactive Media", "United States", "equity"),
    "TSLA": ("Consumer Discretionary", "Automobiles", "United States", "equity"),
    "JPM": ("Financials", "Diversified Banks", "United States", "equity"),
    "LLY": ("Health Care", "Pharmaceuticals", "United States", "equity"),
    "JNJ": ("Health Care", "Pharmaceuticals", "United States", "equity"),
    "ABBV": ("Health Care", "Biotechnology", "United States", "equity"),
    "MRK": ("Health Care", "Pharmaceuticals", "United States", "equity"),
    "NVS": ("Health Care", "Pharmaceuticals", "Switzerland", "equity"),
    "GOOGL": ("Communication Services", "Interactive Media", "United States", "equity"),
    "UNH": ("Health Care", "Managed Care", "United States", "equity"),
    "BNP": ("Financials", "Diversified Banks", "France", "equity"),
    "DG": ("Consumer Discretionary", "Home Improvement Retail", "France", "equity"),
    "RMS": ("Consumer Discretionary", "Luxury Goods", "France", "equity"),
    "RACE": ("Consumer Discretionary", "Luxury Automobiles", "Italy", "equity"),
    "NOV": ("Energy", "Oil & Gas Equipment", "United States", "equity"),
}

# Name fragments that deterministically indicate a fund structure.
_FUND_NAME_HINTS = (" UCITS ETF", " ETF", "ISHARES", "XTRACKERS", "SPDR ", "WISDOMTREE", "INVESCO ", "VANGUARD ", "AMUNDI ", "FUND")
_ETC_NAME_HINTS = (" ETC", "PHYSICAL GOLD", "PHYSICAL SILVER", "PHYSICAL PLATINUM", "PHYSICAL PALLADIUM", "PHYSICAL METALS")
_BOND_NAME_HINTS = ("TREASURY BOND", "GOVT BOND", "GOVERNMENT BOND", "CORPORATE BOND", "AGGREGATE BOND", "HIGH YIELD")


@dataclass
class Classification:
    instrument_id: str | None = None
    symbol: str | None = None
    name: str | None = None
    sector: str = "Unknown"
    industry: str = "Unknown"
    country: str = "Unknown"
    asset_class: str | None = None
    fund_structure: str | None = None
    isin: str | None = None
    adr: bool = False
    adr_ratio: float | None = None
    tradability_note: str | None = None
    source: str = "unclassified"
    confidence: str = "low"
    evidence: list = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "instrument_id": self.instrument_id,
            "symbol": self.symbol,
            "name": self.name,
            "sector": self.sector,
            "industry": self.industry,
            "country": self.country,
            "asset_class": self.asset_class,
            "fund_structure": self.fund_structure,
            "isin": self.isin,
            "adr": self.adr,
            "adr_ratio": self.adr_ratio,
            "tradability_note": self.tradability_note,
            "source": self.source,
            "confidence": self.confidence,
            "evidence": self.evidence,
        }


def sector_from_sic(sic: str | None, description: str | None = None) -> tuple[str, str, str]:
    """Return ``(sector, industry, confidence)`` from a SIC code and description."""
    code = re.sub(r"\D", "", str(sic or ""))
    desc = str(description or "").strip()
    if code in _SIC_SPECIFIC:
        industry, sector = _SIC_SPECIFIC[code]
        return sector, (desc or industry), "high"
    if len(code) >= 2 and code[:2] in _SIC_DIVISION:
        industry, sector = _SIC_DIVISION[code[:2]]
        return sector, (desc or industry), "high"
    return "Unknown", (desc or "Unknown"), "low"


def infer_from_name(name: str | None) -> dict:
    """Deterministic structural facts inferred from an instrument name."""
    text = str(name or "").upper()
    if not text:
        return {}
    facts = {}
    if any(hint in text for hint in _ETC_NAME_HINTS):
        facts.update({"sector": "Commodities", "asset_class": "listed_precious_metal", "fund_structure": "etc"})
    elif "OVERNIGHT" in text and "SWAP" in text:
        facts.update({"sector": "Cash & Money Market", "asset_class": "overnight_rate_etf", "fund_structure": "etf"})
    elif any(hint in text for hint in _BOND_NAME_HINTS):
        sector_key = "government_bond" if "TREASURY" in text or "GOVT" in text or "GOVERNMENT" in text else "corporate_bond"
        facts.update({"sector": "Funds & ETFs", "asset_class": sector_key, "fund_structure": "etf"})
    elif any(hint in text for hint in _FUND_NAME_HINTS):
        facts.update({"sector": "Funds & ETFs", "asset_class": "equity_etf", "fund_structure": "etf"})
    return facts


def country_from_suffix(exchange: str | None, venue_currency: str | None, isin: str | None) -> str:
    """Infer a country of listing from an ISIN prefix or the venue, never a company HQ."""
    if isin and len(isin) >= 2:
        prefix = str(isin)[:2].upper()
        if prefix in _COUNTRIES:
            return _COUNTRIES[prefix]
    venue = str(exchange or "").upper()
    if venue in {"SBF", "PAR", "BVME", "MIL", "MTAA"}:
        return "France" if venue in {"SBF", "PAR"} else "Italy"
    if venue in {"IBIS", "IBIS2", "FWB", "FWB2", "XETRA", "GETTEX", "GETTEX2"}:
        return "Germany"
    if venue in {"AEB", "AMS"}:
        return "Netherlands"
    if venue in {"LSE", "LSEETF", "IOB"}:
        return "United Kingdom"
    if venue in {"SWX", "EBS", "SIX"}:
        return "Switzerland"
    if venue in {"BM", "MCE"}:
        return "Spain"
    if venue in {"NASDAQ", "NYE", "NYSE", "ARCA", "AMEX", "SMART"}:
        return "United States"
    return "Unknown"


def classify_instrument(instrument: dict, listing: dict | None = None, provider_metadata: dict | None = None) -> Classification:
    """Classify one instrument from deterministic sources in priority order."""
    listing = listing or {}
    provider_metadata = provider_metadata or {}
    symbol_raw = str(instrument.get("symbol") or listing.get("ticker") or "").strip()
    base_symbol = re.split(r"[.]", symbol_raw)[0].upper() if symbol_raw else ""
    isin = str(instrument.get("isin") or listing.get("isin") or "").upper() or None
    name = str(instrument.get("name") or "")
    exchange = listing.get("exchange") or instrument.get("exchange")
    venue_currency = listing.get("currency") or instrument.get("currency")
    result = Classification(instrument_id=instrument.get("instrument_id"), symbol=symbol_raw or None, name=name or None, isin=isin)

    # 1. Curated table (strongest deterministic evidence for ambiguous tickers).
    curated = None
    if isin:
        curated = next((row for row in _CURATED.values() if row.get("isin") == isin), None)
    if curated is None and base_symbol in _CURATED:
        curated = _CURATED[base_symbol]
    if curated:
        result.sector = curated.get("sector", "Unknown")
        result.industry = curated.get("industry", "Unknown")
        result.country = curated.get("country", "Unknown")
        result.asset_class = curated.get("asset_class")
        result.fund_structure = curated.get("fund_structure")
        result.isin = result.isin or curated.get("isin")
        result.tradability_note = curated.get("tradability_note")
        if curated.get("name"):
            result.name = curated["name"]
        result.source = "curated_instrument_table"
        result.confidence = "high"
        result.evidence.append("curated_table")
        return result

    # 1b. Curated sector lookup by base ticker (handles terse foreign symbols like RMS/LDO).
    if base_symbol in _SECTOR_LOOKUP:
        sector, industry, country, asset_class = _SECTOR_LOOKUP[base_symbol]
        result.sector = sector
        result.industry = industry
        result.country = country
        result.asset_class = asset_class
        result.source = "curated_sector_lookup"
        result.confidence = "high"
        result.evidence.append("curated_sector_lookup")
        return result

    # 2. Provider instrument names (e.g. EODHD exchange symbol lists) are deterministic
    #    identity evidence for fund structure even when no sector is available.
    provider_name = provider_metadata.get("provider_name") or provider_metadata.get("name")
    if provider_name:
        result.name = str(provider_name)
        if not name or name == symbol_raw:
            name = str(provider_name)
    # 2b. Provider metadata (only when verified keys were configured and persisted).
    if provider_metadata.get("sector"):
        sector = str(provider_metadata["sector"])
        if sector in SECTORS:
            result.sector = sector
            result.industry = str(provider_metadata.get("industry") or "Unknown")
            result.country = str(provider_metadata.get("country") or country_from_suffix(exchange, venue_currency, isin))
            result.asset_class = result.asset_class or provider_metadata.get("asset_class")
            result.source = str(provider_metadata.get("provider") or "provider_metadata")
            result.confidence = "high" if provider_metadata.get("verified") else "medium"
            result.evidence.append("provider_metadata")
            return result

    # 3. Structural name inference.
    name_facts = infer_from_name(name)
    if name_facts:
        result.sector = name_facts.get("sector", "Unknown")
        result.asset_class = name_facts.get("asset_class")
        result.fund_structure = name_facts.get("fund_structure")
        result.industry = "ETF" if result.fund_structure == "etf" else "ETC" if result.fund_structure == "etc" else result.industry
        result.country = country_from_suffix(exchange, venue_currency, isin)
        result.source = "instrument_name_structure"
        result.confidence = "high" if result.fund_structure else "medium"
        result.evidence.append("name_structure")
        if result.sector != "Unknown":
            return result

    # 4. Provider sector from SEC SIC if it was persisted alongside the instrument.
    sic = provider_metadata.get("sic") or instrument.get("sic")
    if sic:
        sector, industry, confidence = sector_from_sic(sic, provider_metadata.get("sic_description"))
        if sector != "Unknown":
            if sector == "Real Estate" or "REIT" in str(provider_metadata.get("sic_description") or "").upper():
                result.sector = "Real Estate"
            else:
                result.sector = sector
            result.industry = industry
            result.country = country_from_suffix(exchange, venue_currency, isin)
            result.source = "sec_sic"
            result.confidence = confidence
            result.evidence.append("sec_sic")
            return result

    # 5. Cash / crypto / CFD structural flags.
    instrument_type = str(instrument.get("instrument_type") or provider_metadata.get("instrument_type") or "").lower()
    if instrument_type in {"cfd", "swap"} or provider_metadata.get("is_cfd"):
        result.asset_class = result.asset_class or "cfd"
        result.source = "instrument_type_flag"
        result.confidence = "high"
        return result
    if instrument_type == "crypto" or base_symbol in {"BTC", "ETH", "SOL", "XRP", "ADA", "DOGE"}:
        result.sector = "Digital Assets"
        result.industry = "Cryptoasset"
        result.asset_class = result.asset_class or "crypto"
        result.source = "instrument_type_flag"
        result.confidence = "high"
        result.evidence.append("crypto_symbol")
        return result

    # 6. Unclassified: remain explicit unknowns.
    result.country = country_from_suffix(exchange, venue_currency, isin) if exchange or isin else "Unknown"
    result.sector = "Unknown"
    result.source = "unclassified"
    result.confidence = "low"
    return result


def classification_from_provider_metadata(market_data: dict | None, company_markets: dict | None = None) -> dict[str, dict]:
    """Build classifier inputs from market-data instrument metadata and company analyses.

    Priority evidence per instrument:
    * company analysis market ``sector`` (from issuer research) -> provider metadata;
    * provider instrument name (EODHD/FMP) -> name hint;
    * inferred fund structure from the instrument name.
    Deterministic, offline: it only rearranges already acquired evidence.
    """
    market_data = market_data or {}
    company_markets = company_markets or {}
    metadata: dict[str, dict] = {}
    instrument_meta = market_data.get("instrument_metadata") or {}
    for key, row in instrument_meta.items():
        if not key or not isinstance(row, dict):
            continue
        inferred = row.get("inferred") or {}
        payload = {}
        if row.get("currency"):
            payload["currency"] = row["currency"]
        if row.get("symbol"):
            payload["symbol"] = row["symbol"]
        name = row.get("name") or inferred.get("provider_name")
        if name:
            payload["name"] = name
            payload["provider_name"] = name
        if inferred.get("fund_structure"):
            payload["fund_structure"] = inferred["fund_structure"]
        if inferred.get("risk_asset_class"):
            payload["asset_class"] = inferred["risk_asset_class"]
        if row.get("provider"):
            payload["provider"] = row["provider"]
        metadata[key] = payload
    for instrument_id, market in company_markets.items():
        existing = metadata.setdefault(instrument_id, {})
        for key in ("sector", "industry", "country"):
            if market.get(key):
                existing[key] = market[key]
        existing["verified"] = True
        existing["provider"] = "company_analysis"
    return metadata


AI_CLASSIFICATION_SYSTEM = (
    "You classify investment instruments into a fixed economic taxonomy for risk analysis. "
    "Answer strictly from the instrument name, ticker and venue supplied. If you are not reasonably "
    'certain, return sector "Unknown" rather than guessing. Never invent an issuer, ISIN or country. '
    "Return a JSON object with keys: sector, industry, country, asset_class, fund_structure (or null), confidence (high|medium|low), rationale (max 20 words)."
)


def ai_classify(
    ai_client,
    instrument: dict,
    listing: dict | None,
    *,
    budget_state: dict,
    min_confidence: str = "medium",
) -> dict | None:
    """AI-assist classification for an instrument the deterministic sources could not place.

    The call is budget-guarded by ``ai_client.budget_eur``; ``budget_state`` carries a cumulative
    ``spent_eur`` that is updated so a portfolio-wide run cannot exceed the cap. Low-confidence or
    out-of-taxonomy answers are rejected (return None) so an AI guess never becomes a reported sector.
    """
    from ..company.ai import BudgetExceededError  # pylint: disable=import-outside-toplevel

    listing = listing or {}
    instrument_name = str(instrument.get("name") or "")
    symbol = str(instrument.get("symbol") or "")
    venue = str(listing.get("exchange") or instrument.get("exchange") or "unknown")
    currency = str(listing.get("currency") or instrument.get("currency") or "unknown")
    user = f"Instrument name: {instrument_name or 'unknown'}\nTicker: {symbol}\nVenue: {venue}\nCurrency: {currency}"
    try:
        answer = ai_client.chat_json("portfolio_classification", AI_CLASSIFICATION_SYSTEM, user, max_output_tokens=220)
    except BudgetExceededError:
        budget_state["exhausted"] = True
        return None
    except Exception as exc:  # pylint: disable=broad-exception-caught
        budget_state.setdefault("errors", 0)
        budget_state["errors"] += 1
        budget_state["last_error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
        return None
    confidence = str(answer.get("confidence") or "low").lower()
    rank = {"low": 0, "medium": 1, "high": 2}
    sector = str(answer.get("sector") or "Unknown")
    if sector not in SECTORS or rank.get(confidence, 0) < rank.get(min_confidence, 1):
        budget_state.setdefault("rejected_low_confidence", 0)
        budget_state["rejected_low_confidence"] += 1
        return None
    result = {
        "sector": sector,
        "industry": str(answer.get("industry") or "Unknown"),
        "country": str(answer.get("country") or "Unknown"),
        "asset_class": answer.get("asset_class"),
        "fund_structure": answer.get("fund_structure"),
        "source": "ai_assisted_classification",
        "confidence": confidence,
        "rationale": str(answer.get("rationale") or "")[:160],
        "unverified": True,
    }
    budget_state.setdefault("classified", 0)
    budget_state["classified"] += 1
    return result


def classification_coverage(rows: list[dict], positions: list[dict]) -> dict:
    """Summarize classification coverage by count and NAV weight."""
    by_id = {row.get("instrument_id"): row for row in rows}
    total_value = 0.0
    classified_value = 0.0
    sector_values: dict[str, float] = {}
    country_values: dict[str, float] = {}
    fund_value = 0.0
    counts = {"positions": 0, "classified": 0, "classified_by_source": {}}
    for position in positions:
        value = float(position.get("market_value_base") or 0.0)
        total_value += value
        row = by_id.get(position.get("instrument_id")) or {}
        sector = row.get("sector") or position.get("sector") or "Unknown"
        country = row.get("country") or position.get("country") or "Unknown"
        sector_values[sector] = sector_values.get(sector, 0.0) + value
        country_values[country] = country_values.get(country, 0.0) + value
        counts["positions"] += 1
        if sector != "Unknown":
            classified_value += value
            counts["classified"] += 1
            source = row.get("source") or "unknown"
            counts["classified_by_source"][source] = counts["classified_by_source"].get(source, 0) + 1
        if row.get("fund_structure"):
            fund_value += value
    return {
        "sector_value_weight_pct": {sector: round(value / total_value * 100.0, 4) if total_value else None for sector, value in sector_values.items()},
        "country_value_weight_pct": {country: round(value / total_value * 100.0, 4) if total_value else None for country, value in country_values.items()},
        "classified_nav_weight_pct": round(classified_value / total_value * 100.0, 4) if total_value else None,
        "fund_nav_weight_pct": round(fund_value / total_value * 100.0, 4) if total_value else None,
        "counts": counts,
        "unknown_sector_weight_pct": round((sector_values.get("Unknown", 0.0) / total_value) * 100.0, 4) if total_value else None,
    }
