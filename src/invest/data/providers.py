"""Public and configured-key market and reference data provider clients."""

import csv
import io
import urllib.parse
from datetime import UTC

from ..errors import ProviderError
from .http import CachedHttpClient, HttpResponse

GLEIF_BASE = "https://api.gleif.org/api/v1/lei-records"
OPENFIGI_MAPPING = "https://api.openfigi.com/v3/mapping"
ECB_EURUSD_URL = "https://data-api.ecb.europa.eu/service/data/EXR/D.USD.EUR.SP00.A?lastNObservations=5&format=csvdata"
MARKETSTACK_V2_TICKER = "https://api.marketstack.com/v2/tickers/{symbol}"
MARKETSTACK_V1_TICKER = "https://api.marketstack.com/v1/tickers/{symbol}"
MARKETSTACK_EOD_LATEST = "https://api.marketstack.com/v1/eod/latest"
FINNHUB_BASE = "https://finnhub.io/api/v1"
FMP_BASE = "https://financialmodelingprep.com/stable"
EODHD_BASE = "https://eodhd.com/api"


def _iso(value) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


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

    def map_isin(self, isin: str) -> tuple[dict, HttpResponse]:
        """Map an ISIN to instrument candidates using OpenFIGI."""
        headers = {}
        if self.api_key:
            headers["X-OPENFIGI-APIKEY"] = self.api_key
        payload = [{"idType": "ID_ISIN", "idValue": isin}]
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
                    "figi": row.get("figi"),
                    "composite_figi": row.get("compositeFIGI"),
                    "share_class_figi": row.get("shareClassFIGI"),
                }
            )
        result = {
            "isin": isin,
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
            "source_url": response.url,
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
            "source_url": response.url,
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
            "source_url": response.url,
            "retrieved_at": _iso(response.retrieved_at),
            "sha256": response.sha256,
            "http_status": response.status,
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
            "source_url": response.url,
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
            "source_url": response.url,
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
            "beta": item.get("beta"),
            "market_cap": item.get("marketCap"),
            "source_url": response.url,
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
            "source_url": response.url,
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
            "source_url": response.url,
            "retrieved_at": _iso(response.retrieved_at),
            "sha256": response.sha256,
            "http_status": response.status,
        }
