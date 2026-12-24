"""Public and configured-key market and reference data provider clients."""

import csv
import io
import statistics
import urllib.parse
from datetime import UTC, datetime
from typing import ClassVar

from ..errors import ProviderError
from .http import CachedHttpClient, HttpResponse, sanitize_url

GLEIF_BASE = "https://api.gleif.org/api/v1/lei-records"
OPENFIGI_MAPPING = "https://api.openfigi.com/v3/mapping"
ECB_EURUSD_URL = "https://data-api.ecb.europa.eu/service/data/EXR/D.USD.EUR.SP00.A?lastNObservations=5&format=csvdata"
MARKETSTACK_V2_TICKER = "https://api.marketstack.com/v2/tickers/{symbol}"
MARKETSTACK_V1_TICKER = "https://api.marketstack.com/v1/tickers/{symbol}"
MARKETSTACK_EOD_LATEST = "https://api.marketstack.com/v1/eod/latest"
MARKETSTACK_EOD = "https://api.marketstack.com/v1/eod"
FINNHUB_BASE = "https://finnhub.io/api/v1"
FMP_BASE = "https://financialmodelingprep.com/stable"
EODHD_BASE = "https://eodhd.com/api"


def _iso(value) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def eodhd_currency_code_evidence(payload: dict) -> dict:
    """Classify EODHD exchange-symbol-list currency conventions.

    The payload is expected to be a dictionary with an ``items`` list whose
    entries use EODHD's exchange symbol-list keys (``Code``, ``Exchange``,
    ``Currency``, ``Type``, ``Isin``, ``Name``). Instrument tickers ending in
    ``X`` or currencies reported as ``GBp``/``GBX`` indicate pence-quoted
    (minor-unit) UK instruments. The convention is only ``minor_units_GBX``
    when every such instrument is a UK-listed GBP instrument; otherwise the
    listing is ``mixed_or_unknown``.
    """
    items = payload.get("items") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        items = []
    valid_items = [item for item in items if isinstance(item, dict)]

    exchange = next((item.get("Exchange") for item in valid_items if item.get("Exchange")), None)
    if exchange is None and isinstance(payload, dict):
        exchange = payload.get("exchange")

    def _is_gbx_coded(item: dict) -> bool:
        code = str(item.get("Code") or "")
        currency = str(item.get("Currency") or "")
        return code.upper().endswith("X") or currency.upper() == "GBX" or currency == "GBp"

    def _is_uk_gbp(item: dict) -> bool:
        exchange_code = str(item.get("Exchange") or "").upper()
        currency = str(item.get("Currency") or "").upper()
        uk_listed = exchange_code.startswith("LSE") or exchange_code.startswith("XLON")
        return uk_listed and currency in {"GBP", "GBX"}

    gbx_items = [item for item in valid_items if _is_gbx_coded(item)]
    if not gbx_items:
        convention = "major_units"
    elif all(_is_uk_gbp(item) for item in gbx_items):
        convention = "minor_units_GBX"
    else:
        convention = "mixed_or_unknown"

    def _isin(item: dict):
        value = item.get("Isin")
        return value if value is not None else item.get("ISIN")

    observations = len(valid_items)
    return {
        "exchange": exchange,
        "observations": observations,
        "gbp_pence_fraction": (len(gbx_items) / observations) if observations else None,
        "sample": [{"code": item.get("Code"), "type": item.get("Type"), "isin": _isin(item)} for item in valid_items[:5]],
        "convention": convention,
    }


def currency_unit_certificate(currency: str, quote_data: list[tuple[float, float]]) -> dict:
    """Infer whether a currency's provider prices use major or minor units.

    ``quote_data`` pairs each provider price with a known reference price. The
    median provider/known ratio is classified as ``major_units`` near 1,
    ``minor_units`` near 100 (or 0.01 for the inverse ratio direction), and
    ``unknown`` otherwise. Empty data is treated as ``major_units`` with a
    ``None`` ratio.
    """
    ratios = [float(provider) / float(known) for provider, known in quote_data if known]
    ratio = statistics.median(ratios) if ratios else None
    if ratio is None or abs(ratio - 1.0) <= 0.01:
        convention = "major_units"
    elif abs(ratio - 100.0) <= 10.0 or abs(ratio - 0.01) <= 0.001:
        convention = "minor_units"
    else:
        convention = "unknown"
    return {
        "currency": currency,
        "price_scale_ratio": ratio,
        "convention": convention,
        "observations": len(ratios),
        "method": "provider_vs_reference_fx_implied_ratio",
    }


class GleifClient:
    """Client for GLEIF legal entity LEI records."""

    def __init__(self, http: CachedHttpClient) -> None:
        self.http = http

    def fetch_lei(self, lei: str) -> tuple[dict, HttpResponse]:
        """Fetch a GLEIF LEI record."""
        url = f"{GLEIF_BASE}/{lei}"
        response = self.http.get(url, headers={"Accept": "application/vnd.api+json"})
        if response.status != 200:
            self.http.raise_for_status(response)
            raise ProviderError(f"HTTP {response.status} from {url}")
        payload = response.json()
        attributes = payload.get("data", {}).get("attributes", {})
        entity = attributes.get("entity", {})
        registration = attributes.get("registration", {})
        result = {
            "lei": attributes.get("lei", lei),
            "legal_name": entity.get("legalName", {}).get("name"),
            "jurisdiction": entity.get("jurisdiction"),
            "registration_status": registration.get("status"),
            "entity_status": entity.get("status"),
            "legal_country": entity.get("legalAddress", {}).get("country"),
            "source_url": url,
            "retrieved_at": _iso(response.retrieved_at),
            "sha256": response.sha256,
            "http_status": response.status,
        }
        return result, response


class OpenFigiClient:
    """Client for OpenFIGI instrument mapping."""

    def __init__(self, http: CachedHttpClient, api_key: str | None = None) -> None:
        self.http = http
        self.api_key = api_key

    _OPENFIGI_ID_TYPES: ClassVar[dict[str, str]] = {
        "isin": "ID_ISIN",
        "figi": "ID_BB_GLOBAL",
        "composite_figi": "ID_BB_GLOBAL_COMPOSITE",
        "wkn": "ID_WERTPAPIER",
        "cusip": "ID_CUSIP",
        "ticker": "TICKER",
    }

    def map_isin(self, isin: str) -> tuple[dict, HttpResponse]:
        """Map an ISIN to instrument candidates using OpenFIGI."""
        return self.map_id("isin", isin)

    def map_id(self, id_type: str, value: str) -> tuple[dict, HttpResponse]:
        """Map a verified identifier (ISIN/FIGI/WKN/CUSIP/ticker) to instrument candidates.

        OpenFIGI accepts a WKN only via ``ID_WERTPAPIER``; a trading symbol submitted here would
        return unrelated or no results, which is exactly the conflation this project avoids.
        Callers must pass a *verified* identifier — the WKN slot only holds a format-valid WKN.
        """
        openfigi_id_type = self._OPENFIGI_ID_TYPES.get(id_type)
        if openfigi_id_type is None:
            raise ProviderError(f"unsupported OpenFIGI id type: {id_type}")
        headers = {}
        if self.api_key:
            headers["X-OPENFIGI-APIKEY"] = self.api_key
        payload = [{"idType": openfigi_id_type, "idValue": value}]
        response = self.http.post_json(OPENFIGI_MAPPING, payload, headers=headers)
        if response.status != 200:
            self.http.raise_for_status(response)
            raise ProviderError(f"HTTP {response.status} from OpenFIGI")
        data = response.json()
        item = data[0] if data else {}
        rows = item.get("data", []) if isinstance(item, dict) else []
        candidates = []
        for row in rows[:5]:
            candidates.append(
                {
                    "ticker": row.get("ticker"),
                    "exch_code": row.get("exchCode"),
                    "security_type": row.get("securityType"),
                    "market_sector": row.get("marketSector"),
                    "name": row.get("name"),
                    "figi": row.get("figi"),
                    "composite_figi": row.get("compositeFIGI"),
                    "share_class_figi": row.get("shareClassFIGI"),
                }
            )
        result = {
            "id_type": id_type,
            "id_value": value,
            "result_count": len(rows),
            "candidates": candidates,
            "error": item.get("error") if isinstance(item, dict) else None,
            "source_url": OPENFIGI_MAPPING,
            "retrieved_at": _iso(response.retrieved_at),
            "sha256": response.sha256,
            "http_status": response.status,
        }
        return result, response


class EcbFxCsvClient:
    """Client for ECB reference FX CSV data."""

    def __init__(self, http: CachedHttpClient) -> None:
        self.http = http

    def fetch_eurusd(self) -> tuple[list[dict], HttpResponse]:
        """Fetch recent ECB EUR/USD reference rates."""
        response = self.http.get(ECB_EURUSD_URL, headers={"Accept": "text/csv"})
        if response.status != 200:
            self.http.raise_for_status(response)
            raise ProviderError(f"HTTP {response.status} from ECB Data Portal")
        text = response.text()
        rows = list(csv.DictReader(io.StringIO(text)))
        rates = []
        for row in rows:
            if row.get("CURRENCY") != "USD" or row.get("CURRENCY_DENOM") != "EUR":
                continue
            rates.append(
                {
                    "base": "EUR",
                    "quote": "USD",
                    "rate": float(row["OBS_VALUE"]),
                    "rate_date": row["TIME_PERIOD"],
                    "source_url": ECB_EURUSD_URL,
                    "digest": response.sha256,
                    "retrieved_at": _iso(response.retrieved_at),
                    "verification": "verified",
                }
            )
        return rates, response


class MarketstackClient:
    """Client for Marketstack ticker identity and EOD endpoints."""

    def __init__(self, http: CachedHttpClient, api_key: str | None) -> None:
        self.http = http
        self.api_key = (api_key or "").strip()

    def _require_key(self) -> str:
        if not self.api_key:
            raise ProviderError("Marketstack API key is not configured")
        return self.api_key

    def ticker_v2(self, symbol: str) -> dict:
        """Fetch Marketstack V2 ticker metadata."""
        key = self._require_key()
        encoded = urllib.parse.quote(symbol, safe="")
        url = MARKETSTACK_V2_TICKER.format(symbol=encoded) + "?" + urllib.parse.urlencode({"access_key": key})
        response = self.http.get(url, headers={"Accept": "application/json"})
        if response.status != 200:
            self.http.raise_for_status(response)
            raise ProviderError(f"Marketstack HTTP {response.status} for {symbol}")
        payload = response.json()
        exchange = payload.get("stock_exchange") or {}
        return {
            "provider": "Marketstack",
            "api_version": "v2",
            "requested_symbol": symbol,
            "symbol": payload.get("symbol"),
            "name": payload.get("name"),
            "cik": payload.get("cik") or None,
            "isin": payload.get("isin") or None,
            "lei": payload.get("lei") or None,
            "item_type": payload.get("item_type"),
            "sector": payload.get("sector"),
            "industry": payload.get("industry"),
            "mic": exchange.get("mic"),
            "operating_mic": exchange.get("operating_mic"),
            "exchange_name": exchange.get("name"),
            "exchange_acronym": exchange.get("acronym"),
            "country_code": exchange.get("country_code"),
            "exchange_lei": exchange.get("exchange_lei"),
            "source_url": sanitize_url(response.url),
            "retrieved_at": _iso(response.retrieved_at),
            "sha256": response.sha256,
            "http_status": response.status,
        }

    def ticker_v1(self, symbol: str) -> dict:
        """Fetch Marketstack V1 ticker metadata."""
        key = self._require_key()
        encoded = urllib.parse.quote(symbol, safe="")
        url = MARKETSTACK_V1_TICKER.format(symbol=encoded) + "?" + urllib.parse.urlencode({"access_key": key})
        response = self.http.get(url, headers={"Accept": "application/json"})
        if response.status != 200:
            self.http.raise_for_status(response)
            raise ProviderError(f"Marketstack HTTP {response.status} for {symbol}")
        payload = response.json()
        exchange = payload.get("stock_exchange") or {}
        return {
            "provider": "Marketstack",
            "api_version": "v1",
            "requested_symbol": symbol,
            "symbol": payload.get("symbol"),
            "name": payload.get("name"),
            "mic": exchange.get("mic"),
            "exchange_name": exchange.get("name"),
            "exchange_acronym": exchange.get("acronym"),
            "country_code": exchange.get("country_code"),
            "has_eod": payload.get("has_eod"),
            "has_intraday": payload.get("has_intraday"),
            "source_url": sanitize_url(response.url),
            "retrieved_at": _iso(response.retrieved_at),
            "sha256": response.sha256,
            "http_status": response.status,
        }

    def eod_latest(self, symbols: list[str]) -> dict:
        """Fetch latest EOD rows for a list of symbols."""
        key = self._require_key()
        url = MARKETSTACK_EOD_LATEST + "?" + urllib.parse.urlencode({"access_key": key, "symbols": ",".join(symbols)})
        response = self.http.get(url, headers={"Accept": "application/json"})
        if response.status != 200:
            self.http.raise_for_status(response)
            raise ProviderError(f"Marketstack HTTP {response.status} for EOD latest")
        payload = response.json()
        rows = []
        for row in payload.get("data", []):
            rows.append(
                {
                    "symbol": row.get("symbol"),
                    "exchange": row.get("exchange"),
                    "date": row.get("date"),
                    "open": row.get("open"),
                    "high": row.get("high"),
                    "low": row.get("low"),
                    "close": row.get("close"),
                    "volume": row.get("volume"),
                    "adj_close": row.get("adj_close"),
                }
            )
        return {
            "provider": "Marketstack",
            "rows": rows,
            "source_url": sanitize_url(response.url),
            "retrieved_at": _iso(response.retrieved_at),
            "sha256": response.sha256,
            "http_status": response.status,
        }

    def eod_history(
        self,
        symbols: list[str],
        from_date: str,
        to_date: str,
        limit: int = 200,
    ) -> dict:
        """Fetch paginated EOD history rows for a list of symbols."""
        key = self._require_key()
        url = (
            MARKETSTACK_EOD
            + "?"
            + urllib.parse.urlencode(
                {
                    "access_key": key,
                    "symbols": ",".join(symbols),
                    "date_from": from_date,
                    "date_to": to_date,
                    "limit": limit,
                }
            )
        )
        response = self.http.get(url, headers={"Accept": "application/json"})
        if response.status != 200:
            self.http.raise_for_status(response)
            raise ProviderError(f"Marketstack HTTP {response.status} for EOD history")
        payload = response.json()
        raw_rows = payload.get("data", []) if isinstance(payload, dict) else []
        if not isinstance(raw_rows, list):
            raw_rows = []
        rows = []
        for row in raw_rows:
            if not isinstance(row, dict):
                continue
            rows.append(
                {
                    "symbol": row.get("symbol"),
                    "exchange": row.get("exchange"),
                    "date": row.get("date"),
                    "open": row.get("open"),
                    "high": row.get("high"),
                    "low": row.get("low"),
                    "close": row.get("close"),
                    "volume": row.get("volume"),
                    "adj_close": row.get("adj_close"),
                }
            )
        return {
            "provider": "Marketstack",
            "rows": rows,
            "source_url": sanitize_url(response.url),
            "retrieved_at": _iso(response.retrieved_at),
            "sha256": response.sha256,
            "http_status": response.status,
            "pagination": payload.get("pagination") if isinstance(payload, dict) else None,
        }


class FinnhubClient:
    """Client for Finnhub company profiles and quotes."""

    def __init__(self, http: CachedHttpClient, api_key: str | None) -> None:
        self.http = http
        self.api_key = (api_key or "").strip()

    def _require_key(self) -> str:
        if not self.api_key:
            raise ProviderError("Finnhub API key is not configured")
        return self.api_key

    def profile2(self, symbol: str) -> dict:
        """Fetch a Finnhub company profile."""
        key = self._require_key()
        url = f"{FINNHUB_BASE}/stock/profile2?" + urllib.parse.urlencode({"symbol": symbol, "token": key})
        response = self.http.get(url, headers={"Accept": "application/json"})
        if response.status != 200:
            self.http.raise_for_status(response)
            raise ProviderError(f"Finnhub HTTP {response.status} for {symbol}")
        payload = response.json()
        if not payload:
            raise ProviderError(f"Finnhub returned empty profile for {symbol}")
        return {
            "provider": "Finnhub",
            "requested_symbol": symbol,
            "ticker": payload.get("ticker"),
            "name": payload.get("name"),
            "country": payload.get("country"),
            "currency": payload.get("currency"),
            "estimate_currency": payload.get("estimateCurrency"),
            "exchange": payload.get("exchange"),
            "ipo": payload.get("ipo"),
            "market_capitalization_musd": payload.get("marketCapitalization"),
            "share_outstanding_m": payload.get("shareOutstanding"),
            "industry": payload.get("finnhubIndustry"),
            "weburl": payload.get("weburl"),
            "source_url": sanitize_url(response.url),
            "retrieved_at": _iso(response.retrieved_at),
            "sha256": response.sha256,
            "http_status": response.status,
        }

    def quote(self, symbol: str) -> dict:
        """Fetch a latest quote from the provider."""
        key = self._require_key()
        url = f"{FINNHUB_BASE}/quote?" + urllib.parse.urlencode({"symbol": symbol, "token": key})
        response = self.http.get(url, headers={"Accept": "application/json"})
        if response.status != 200:
            self.http.raise_for_status(response)
            raise ProviderError(f"Finnhub HTTP {response.status} for {symbol}")
        payload = response.json()
        if not payload or payload.get("c") in (None, 0):
            raise ProviderError(f"Finnhub returned no quote for {symbol}")
        return {
            "provider": "Finnhub",
            "requested_symbol": symbol,
            "current": payload.get("c"),
            "change": payload.get("d"),
            "change_pct": payload.get("dp"),
            "high": payload.get("h"),
            "low": payload.get("l"),
            "open": payload.get("o"),
            "previous_close": payload.get("pc"),
            "timestamp": payload.get("t"),
            "source_url": sanitize_url(response.url),
            "retrieved_at": _iso(response.retrieved_at),
            "sha256": response.sha256,
            "http_status": response.status,
        }

    def symbol_lookup(self, symbol: str, exchange: str) -> dict:
        """Search Finnhub symbols restricted to one exchange."""
        key = self._require_key()
        url = f"{FINNHUB_BASE}/search?" + urllib.parse.urlencode({"token": key, "q": symbol, "exchange": exchange})
        return self._search_payload(url, symbol, exchange=exchange)

    def search(self, query: str, *, limit: int = 15) -> dict:
        """Global Finnhub symbol search (any venue).

        The free Finnhub tier grants US *prices* only, but ``/search`` returns instruments on every
        venue (``ABEC.DE``, ``MC.PA``, ``7203.T``, ``005930.KS`` ...). This is the primary free
        identifier for German exchange trading symbols that cannot be matched by name alone.
        """
        key = self._require_key()
        url = f"{FINNHUB_BASE}/search?" + urllib.parse.urlencode({"token": key, "q": query})
        return self._search_payload(url, query, exchange=None, limit=limit)

    def _search_payload(self, url: str, query: str, *, exchange: str | None, limit: int = 15) -> dict:
        response = self.http.get(url, headers={"Accept": "application/json"})
        if response.status != 200:
            self.http.raise_for_status(response)
            raise ProviderError(f"Finnhub HTTP {response.status} for search {query}")
        payload = response.json()
        raw_items = payload.get("result", []) if isinstance(payload, dict) else []
        if not isinstance(raw_items, list):
            raw_items = []
        items = [
            {
                "symbol": item.get("symbol"),
                "displaySymbol": item.get("displaySymbol"),
                "description": item.get("description"),
                "type": item.get("type"),
            }
            for item in raw_items[:limit]
            if isinstance(item, dict)
        ]
        return {
            "provider": "Finnhub",
            "query": query,
            "exchange": exchange,
            "items": items,
            "source_url": sanitize_url(response.url),
            "retrieved_at": _iso(response.retrieved_at),
            "sha256": response.sha256,
            "http_status": response.status,
        }

    def recommendation_trends(self, symbol: str) -> dict:
        """Fetch Finnhub analyst recommendation-trend rows for a symbol."""
        key = self._require_key()
        url = f"{FINNHUB_BASE}/stock/recommendation?" + urllib.parse.urlencode({"symbol": symbol, "token": key})
        response = self.http.get(url, headers={"Accept": "application/json"})
        if response.status != 200:
            self.http.raise_for_status(response)
            raise ProviderError(f"Finnhub HTTP {response.status} for recommendation trends {symbol}")
        payload = response.json()
        raw_rows = payload if isinstance(payload, list) else []
        rows = [
            {
                "symbol": item.get("symbol"),
                "period": item.get("period"),
                "strong_buy": item.get("strongBuy"),
                "buy": item.get("buy"),
                "hold": item.get("hold"),
                "sell": item.get("sell"),
                "strong_sell": item.get("strongSell"),
            }
            for item in raw_rows
            if isinstance(item, dict)
        ]
        return {
            "provider": "Finnhub",
            "requested_symbol": symbol,
            "rows": rows,
            "source_url": sanitize_url(response.url),
            "retrieved_at": _iso(response.retrieved_at),
            "sha256": response.sha256,
            "http_status": response.status,
        }


class FmpClient:
    """Client for FMP stable company profile endpoints."""

    def __init__(self, http: CachedHttpClient, api_key: str | None) -> None:
        self.http = http
        self.api_key = (api_key or "").strip()

    def _require_key(self) -> str:
        if not self.api_key:
            raise ProviderError("FMP API key is not configured")
        return self.api_key

    def profile(self, symbol: str) -> dict:
        """Fetch a company profile from the provider."""
        key = self._require_key()
        url = f"{FMP_BASE}/profile?" + urllib.parse.urlencode({"symbol": symbol, "apikey": key})
        response = self.http.get(url, headers={"Accept": "application/json"})
        if response.status != 200:
            self.http.raise_for_status(response)
            raise ProviderError(f"FMP HTTP {response.status} for {symbol}")
        payload = response.json()
        if not payload or not isinstance(payload, list):
            raise ProviderError(f"FMP returned no profile for {symbol}")
        item = payload[0]
        return {
            "provider": "FMP",
            "requested_symbol": symbol,
            "symbol": item.get("symbol"),
            "company_name": item.get("companyName"),
            "price": item.get("price"),
            "currency": item.get("currency"),
            "cik": item.get("cik"),
            "isin": item.get("isin"),
            "cusip": item.get("cusip"),
            "exchange": item.get("exchange"),
            "exchange_full_name": item.get("exchangeFullName"),
            "industry": item.get("industry"),
            "sector": item.get("sector"),
            "country": item.get("country"),
            "description": item.get("description"),
            "employees": item.get("fullTimeEmployees"),
            "beta": item.get("beta"),
            "market_cap": item.get("marketCap"),
            "source_url": sanitize_url(response.url),
            "retrieved_at": _iso(response.retrieved_at),
            "sha256": response.sha256,
            "http_status": response.status,
        }

    def _stable_list(self, path: str, params: dict, label: str) -> dict:
        key = self._require_key()
        query = {**params, "apikey": key}
        url = f"{FMP_BASE}/{path}?" + urllib.parse.urlencode(query)
        response = self.http.get(url, headers={"Accept": "application/json"})
        if response.status != 200:
            self.http.raise_for_status(response)
            raise ProviderError(f"FMP HTTP {response.status} for {label}")
        payload = response.json()
        if not isinstance(payload, list):
            raise ProviderError(f"FMP returned non-list payload for {label}")
        return {
            "provider": "FMP",
            "rows": payload,
            "source_url": sanitize_url(response.url),
            "retrieved_at": _iso(response.retrieved_at),
            "sha256": response.sha256,
            "http_status": response.status,
        }

    def search_symbol(self, query: str, *, limit: int = 10) -> dict:
        """Search FMP symbols/companies by exact symbol or name (stable ``search-symbol``)."""
        result = self._stable_list("search-symbol", {"query": query, "limit": limit}, f"search {query}")
        rows = []
        for item in result["rows"][:limit]:
            rows.append(
                {
                    "symbol": item.get("symbol"),
                    "name": item.get("name"),
                    "currency": item.get("currency"),
                    "exchange": item.get("exchangeFullName") or item.get("exchange"),
                    "exchange_short": item.get("exchange"),
                }
            )
        return {**result, "results": rows, "query": query}

    def income_statement(self, symbol: str, *, limit: int = 5, period: str = "annual") -> dict:
        """Fetch normalized annual or quarterly income statements."""
        params = {"symbol": symbol, "limit": limit}
        if period != "annual":
            params["period"] = period
        result = self._stable_list("income-statement", params, f"{symbol} income statement")
        rows = []
        for item in result["rows"]:
            rows.append(
                {
                    "date": item.get("date"),
                    "filing_date": item.get("filingDate"),
                    "accepted_date": item.get("acceptedDate"),
                    "fiscal_year": item.get("fiscalYear"),
                    "period": item.get("period"),
                    "reported_currency": item.get("reportedCurrency"),
                    "revenue": item.get("revenue"),
                    "cost_of_revenue": item.get("costOfRevenue"),
                    "gross_profit": item.get("grossProfit"),
                    "operating_income": item.get("operatingIncome"),
                    "ebitda": item.get("ebitda"),
                    "net_income": item.get("netIncome"),
                    "pretax_income": item.get("incomeBeforeTax"),
                    "income_tax_expense": item.get("incomeTaxExpense"),
                    "interest_expense": item.get("interestExpense"),
                    "eps_diluted": item.get("epsDiluted"),
                    "shares_basic_m": (item.get("weightedAverageShsOut") / 1e6) if item.get("weightedAverageShsOut") is not None else None,
                    "shares_diluted_m": (item.get("weightedAverageShsOutDil") / 1e6) if item.get("weightedAverageShsOutDil") is not None else None,
                }
            )
        result["rows"] = rows
        return result

    def balance_sheet(self, symbol: str, *, limit: int = 5) -> dict:
        """Fetch normalized annual balance sheets."""
        result = self._stable_list("balance-sheet-statement", {"symbol": symbol, "limit": limit}, f"{symbol} balance sheet")
        rows = []
        for item in result["rows"]:
            rows.append(
                {
                    "date": item.get("date"),
                    "filing_date": item.get("filingDate"),
                    "reported_currency": item.get("reportedCurrency"),
                    "cash_and_equivalents": item.get("cashAndCashEquivalents"),
                    "short_term_investments": item.get("shortTermInvestments"),
                    "cash_and_short_term_investments": item.get("cashAndShortTermInvestments"),
                    "total_debt": item.get("totalDebt"),
                    "long_term_debt": item.get("longTermDebt"),
                    "current_debt": item.get("currentPortionOfLongTermDebt") if item.get("currentPortionOfLongTermDebt") is not None else item.get("shortTermDebt"),
                    "minority_interest": item.get("minorityInterest"),
                    "preferred_stock": item.get("preferredStock"),
                    "total_stockholders_equity": item.get("totalStockholdersEquity"),
                    "total_assets": item.get("totalAssets"),
                    "total_liabilities": item.get("totalLiabilities"),
                    "net_debt": item.get("netDebt"),
                    "operating_lease_liabilities": item.get("operatingLeaseLiabilities"),
                    "finance_lease_liabilities": item.get("capitalLeaseObligations"),
                    "long_term_investments": item.get("longTermInvestments") if item.get("longTermInvestments") is not None else item.get("investmentsInOtherCompanies"),
                }
            )
        result["rows"] = rows
        return result

    def cash_flow(self, symbol: str, *, limit: int = 5) -> dict:
        """Fetch normalized annual cash-flow statements."""
        result = self._stable_list("cash-flow-statement", {"symbol": symbol, "limit": limit}, f"{symbol} cash flow")
        rows = []
        for item in result["rows"]:
            rows.append(
                {
                    "date": item.get("date"),
                    "filing_date": item.get("filingDate"),
                    "reported_currency": item.get("reportedCurrency"),
                    "operating_cash_flow": item.get("operatingCashFlow"),
                    "capital_expenditure": item.get("capitalExpenditure"),
                    "free_cash_flow": item.get("freeCashFlow"),
                    "depreciation_amortization": item.get("depreciationAndAmortization"),
                    "stock_based_compensation": item.get("stockBasedCompensation"),
                    "change_in_working_capital": item.get("changeInWorkingCapital"),
                    "sale_purchase_of_business": item.get("acquisitionsNet"),
                    "buybacks": item.get("commonStockRepurchased") if item.get("commonStockRepurchased") is not None else item.get("paymentsForRepurchaseOfCommonStock"),
                    "dividends_paid": item.get("commonDividendsPaid") if item.get("commonDividendsPaid") is not None else item.get("netDividendsPaid"),
                }
            )
        result["rows"] = rows
        return result

    def price_target_consensus(self, symbol: str) -> dict:
        """Fetch analyst price-target consensus (external cross-check after internal freeze)."""
        result = self._stable_list("price-target-consensus", {"symbol": symbol}, f"{symbol} price target consensus")
        return {**result, "row": result["rows"][0] if result["rows"] else None}

    def grades_consensus(self, symbol: str) -> dict:
        """Fetch analyst rating distribution."""
        result = self._stable_list("grades-consensus", {"symbol": symbol}, f"{symbol} grades consensus")
        return {**result, "row": result["rows"][0] if result["rows"] else None}

    def analyst_estimates(self, symbol: str, *, period: str = "annual", limit: int = 3) -> dict:
        """Fetch analyst revenue/EPS estimates."""
        result = self._stable_list("analyst-estimates", {"symbol": symbol, "period": period, "limit": limit}, f"{symbol} analyst estimates")
        return result

    def fx_quote(self, symbol: str) -> dict:
        """Fetch a stable-API FX quote when the subscription permits the pair."""
        key = self._require_key()
        url = f"{FMP_BASE}/quote?" + urllib.parse.urlencode({"symbol": symbol, "apikey": key})
        response = self.http.get(url, headers={"Accept": "application/json"})
        if response.status != 200:
            self.http.raise_for_status(response)
            raise ProviderError(f"FMP HTTP {response.status} for FX {symbol}")
        payload = response.json()
        if not isinstance(payload, list) or not payload:
            raise ProviderError(f"FMP returned no FX quote for {symbol}")
        item = payload[0]
        return {
            "provider": "FMP",
            "symbol": symbol,
            "price": item.get("price"),
            "timestamp": item.get("timestamp"),
            "source_url": sanitize_url(response.url),
            "retrieved_at": _iso(response.retrieved_at),
            "sha256": response.sha256,
            "http_status": response.status,
        }


class EodhdClient:
    """Client for EODHD EOD prices, FX and symbol search."""

    def __init__(self, http: CachedHttpClient, api_key: str | None) -> None:
        self.http = http
        self.api_key = (api_key or "").strip()

    def _require_key(self) -> str:
        if not self.api_key:
            raise ProviderError("EODHD API key is not configured")
        return self.api_key

    def eod(
        self,
        symbol: str,
        from_date: str,
        to_date: str,
        limit_rows: int = 5,
    ) -> dict:
        """Fetch daily EOD rows for a symbol."""
        key = self._require_key()
        encoded = urllib.parse.quote(symbol, safe="")
        url = f"{EODHD_BASE}/eod/{encoded}?" + urllib.parse.urlencode(
            {
                "api_token": key,
                "fmt": "json",
                "period": "d",
                "from": from_date,
                "to": to_date,
            }
        )
        response = self.http.get(url, headers={"Accept": "application/json"})
        if response.status != 200:
            self.http.raise_for_status(response)
            raise ProviderError(f"EODHD HTTP {response.status} for {symbol}")
        payload = response.json()
        if not isinstance(payload, list) or not payload:
            raise ProviderError(f"EODHD returned no rows for {symbol}")
        rows = [
            {
                "date": row.get("date"),
                "open": row.get("open"),
                "high": row.get("high"),
                "low": row.get("low"),
                "close": row.get("close"),
                "adjusted_close": row.get("adjusted_close"),
                "volume": row.get("volume"),
            }
            for row in payload[-limit_rows:]
        ]
        return {
            "provider": "EODHD",
            "symbol": symbol,
            "rows": rows,
            "latest": rows[-1],
            "source_url": sanitize_url(response.url),
            "retrieved_at": _iso(response.retrieved_at),
            "sha256": response.sha256,
            "http_status": response.status,
        }

    def search(self, query: str, limit: int = 10) -> dict:
        """Search EODHD symbols by query."""
        key = self._require_key()
        url = f"{EODHD_BASE}/search/" + urllib.parse.quote(query) + "?" + urllib.parse.urlencode({"api_token": key, "fmt": "json", "limit": limit})
        response = self.http.get(url, headers={"Accept": "application/json"})
        if response.status != 200:
            self.http.raise_for_status(response)
            raise ProviderError(f"EODHD HTTP {response.status} for search {query}")
        payload = response.json()
        items = payload if isinstance(payload, list) else []
        return {
            "provider": "EODHD",
            "query": query,
            "items": [
                {
                    "code": item.get("Code"),
                    "exchange": item.get("Exchange"),
                    "name": item.get("Name"),
                    "type": item.get("Type"),
                    "country": item.get("Country"),
                    "currency": item.get("Currency"),
                    "isin": item.get("ISIN"),
                    "is_primary": item.get("isPrimary"),
                    "previous_close": item.get("previousClose"),
                    "previous_close_date": item.get("previousCloseDate"),
                }
                for item in items[:limit]
            ],
            "source_url": sanitize_url(response.url),
            "retrieved_at": _iso(response.retrieved_at),
            "sha256": response.sha256,
            "http_status": response.status,
        }

    def symbol_list(self, exchange: str) -> dict:
        """Fetch the full EODHD symbol list for an exchange."""
        key = self._require_key()
        encoded = urllib.parse.quote(exchange, safe="")
        url = f"{EODHD_BASE}/exchange-symbol-list/{encoded}?" + urllib.parse.urlencode({"api_token": key, "fmt": "json"})
        response = self.http.get(url, headers={"Accept": "application/json"})
        if response.status != 200:
            self.http.raise_for_status(response)
            raise ProviderError(f"EODHD HTTP {response.status} for exchange symbol list {exchange}")
        payload = response.json()
        raw_items = payload if isinstance(payload, list) else []
        items = [
            {
                "code": item.get("Code"),
                "exchange": item.get("Exchange"),
                "name": item.get("Name"),
                "type": item.get("Type"),
                "isin": item.get("ISIN") if item.get("ISIN") is not None else item.get("Isin"),
                "currency": item.get("Currency"),
            }
            for item in raw_items
            if isinstance(item, dict)
        ]
        return {
            "provider": "EODHD",
            "exchange": exchange,
            "items": items,
            "source_url": sanitize_url(response.url),
            "retrieved_at": _iso(response.retrieved_at),
            "sha256": response.sha256,
            "http_status": response.status,
        }

    def fx_series(self, pair: str, from_date: str, to_date: str) -> dict:
        """Fetch daily EOD rows for an EODHD FOREX pair.

        Verified live (2026-12-23): EODHD only accepts the concatenated
        six-letter symbol ``EURUSD.FOREX`` (a dotted ``USD.EUR.FOREX`` returns
        404). ``EURUSD`` quotes units of the SECOND (quote) code per ONE unit
        of the first (base) code, e.g. 1.068 EUR per 1 USD. The returned
        ``currency_base``/``currency_quote`` therefore split the six letters so
        callers never have to guess the direction.
        """
        key = self._require_key()
        symbol = f"{pair}.FOREX"
        encoded = urllib.parse.quote(symbol, safe="")
        url = f"{EODHD_BASE}/eod/{encoded}?" + urllib.parse.urlencode(
            {
                "api_token": key,
                "fmt": "json",
                "period": "d",
                "from": from_date,
                "to": to_date,
            }
        )
        response = self.http.get(url, headers={"Accept": "application/json"})
        if response.status != 200:
            self.http.raise_for_status(response)
            raise ProviderError(f"EODHD HTTP {response.status} for FX {pair}")
        payload = response.json()
        if not isinstance(payload, list) or not payload:
            raise ProviderError(f"EODHD returned no FX rows for {pair}")
        rows = [{"date": row.get("date"), "close": row.get("close")} for row in payload if isinstance(row, dict)]
        letters = "".join(ch for ch in pair.upper().split(".")[0] if ch.isalpha())
        currency_base = letters[:3] if len(letters) >= 6 else None
        currency_quote = letters[3:6] if len(letters) >= 6 else None
        return {
            "provider": "EODHD",
            "symbol": symbol,
            "rows": rows,
            "currency_base": currency_base,
            "currency_quote": currency_quote,
            "quote_convention": "units_of_quote_per_one_base",
            "source_url": sanitize_url(response.url),
            "retrieved_at": _iso(response.retrieved_at),
            "sha256": response.sha256,
            "http_status": response.status,
        }

    def intraday_chart(
        self,
        symbol: str,
        from_ts: int,
        to_ts: int,
        interval: str = "5m",
    ) -> dict:
        """Fetch intraday bars and reduce them to daily-dated close points."""
        key = self._require_key()
        encoded = urllib.parse.quote(symbol, safe="")
        url = f"{EODHD_BASE}/intraday/{encoded}?" + urllib.parse.urlencode(
            {
                "api_token": key,
                "fmt": "json",
                "interval": interval,
                "from": from_ts,
                "to": to_ts,
            }
        )
        response = self.http.get(url, headers={"Accept": "application/json"})
        if response.status != 200:
            self.http.raise_for_status(response)
            raise ProviderError(f"EODHD HTTP {response.status} for intraday {symbol}")
        payload = response.json()
        raw_bars = payload if isinstance(payload, list) else []
        points = []
        for row in raw_bars:
            if not isinstance(row, dict):
                continue
            raw_date = row.get("date") or row.get("datetime") or row.get("timestamp")
            if isinstance(raw_date, (int, float)):
                date_text = datetime.fromtimestamp(raw_date, UTC).strftime("%Y-%m-%d")
            elif isinstance(raw_date, str):
                date_text = raw_date[:10]
            else:
                continue
            points.append({"date": date_text, "close": row.get("close")})
        return {
            "provider": "EODHD",
            "symbol": symbol,
            "points": points,
            "source_url": sanitize_url(response.url),
            "retrieved_at": _iso(response.retrieved_at),
            "sha256": response.sha256,
            "http_status": response.status,
        }
