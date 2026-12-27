"""Public and configured-key market and reference data provider clients."""

import csv
import io
import statistics
import urllib.parse
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from typing import Any, ClassVar

from ..artifacts import iso_utc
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

# A field spec is ``(output_key, source_key)`` for a plain ``item.get(source)``
# projection, ``(output_key, (source, fallback))`` for the first source that
# is not ``None``, and optionally a third element: ``"or"`` (truthy fallback
# over a tuple of sources), ``"or_none"`` (``value or None`` for a single
# source), or a number to divide a non-``None`` value by.
_FieldSpec = tuple[str, str | tuple[str, ...], ...]
_ErrorMessage = str | Callable[[HttpResponse], str]


def _ensure_ok(http: CachedHttpClient, response: HttpResponse, error_message: _ErrorMessage) -> None:
    """Raise provider errors for non-200 responses, preserving legacy behavior."""
    if response.status != 200:
        http.raise_for_status(response)
        raise ProviderError(error_message(response) if callable(error_message) else error_message)


def _get_response(
    http: CachedHttpClient,
    url: str,
    *,
    headers: dict[str, str],
    error_message: _ErrorMessage,
) -> HttpResponse:
    """GET ``url`` and apply the shared non-200 handling."""
    response = http.get(url, headers=headers)
    _ensure_ok(http, response, error_message)
    return response


def _get_json(
    http: CachedHttpClient,
    url: str,
    *,
    error_message: _ErrorMessage,
    headers: dict[str, str] | None = None,
) -> tuple[Any, HttpResponse]:
    """GET ``url`` as JSON, returning ``(payload, response)``."""
    response = _get_response(
        http,
        url,
        headers=headers if headers is not None else {"Accept": "application/json"},
        error_message=error_message,
    )
    return response.json(), response


def _meta(response: HttpResponse, source_url: str | None = None) -> dict:
    """Return the shared source/retrieval metadata keys, in their usual order."""
    return {
        "source_url": sanitize_url(response.url) if source_url is None else source_url,
        "retrieved_at": iso_utc(response.retrieved_at),
        "sha256": response.sha256,
        "http_status": response.status,
    }


def _project_row(item: dict, spec: Iterable[_FieldSpec]) -> dict:
    """Project ``item`` onto ordered output fields described by ``spec``."""
    row: dict = {}
    for output, source, *rest in spec:
        transform = rest[0] if rest else None
        if isinstance(source, tuple):
            value = None
            if transform == "or":
                for key in source:
                    value = item.get(key)
                    if value:
                        break
            else:
                for key in source:
                    value = item.get(key)
                    if value is not None:
                        break
        else:
            value = item.get(source)
            if transform == "or_none":
                value = value or None
            elif isinstance(transform, (int, float)) and not isinstance(transform, bool):
                value = value / transform if value is not None else None
        row[output] = value
    return row


def _fields(*entries: str | _FieldSpec) -> tuple[_FieldSpec, ...]:
    """Build a field spec from identity fields (``"name"``) and explicit tuples."""
    return tuple((entry, entry) if isinstance(entry, str) else entry for entry in entries)


class _ConfiguredKeyClient:
    """Base for providers requiring a configured API key."""

    _missing_key_message: ClassVar[str] = ""

    def __init__(self, http: CachedHttpClient, api_key: str | None) -> None:
        self.http = http
        self.api_key = (api_key or "").strip()

    def _require_key(self) -> str:
        if not self.api_key:
            raise ProviderError(self._missing_key_message)
        return self.api_key

    def _get_json(self, url: str, *, error_message: _ErrorMessage) -> tuple[Any, HttpResponse]:
        """GET ``url`` as JSON with the providers' shared ``Accept`` header."""
        return _get_json(self.http, url, error_message=error_message)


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
        payload, response = _get_json(
            self.http,
            url,
            headers={"Accept": "application/vnd.api+json"},
            error_message=lambda r: f"HTTP {r.status} from {url}",
        )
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
            **_meta(response, source_url=url),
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

    _CANDIDATE_FIELDS: ClassVar[tuple[_FieldSpec, ...]] = _fields(
        "ticker", ("exch_code", "exchCode"), ("security_type", "securityType"), ("market_sector", "marketSector"),
        "name", "figi", ("composite_figi", "compositeFIGI"), ("share_class_figi", "shareClassFIGI"),
    )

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
        _ensure_ok(self.http, response, lambda r: f"HTTP {r.status} from OpenFIGI")
        data = response.json()
        item = data[0] if data else {}
        rows = item.get("data", []) if isinstance(item, dict) else []
        candidates = [_project_row(row, self._CANDIDATE_FIELDS) for row in rows[:5]]
        result = {
            "id_type": id_type,
            "id_value": value,
            "result_count": len(rows),
            "candidates": candidates,
            "error": item.get("error") if isinstance(item, dict) else None,
            **_meta(response, source_url=OPENFIGI_MAPPING),
        }
        return result, response


class EcbFxCsvClient:
    """Client for ECB reference FX CSV data."""

    def __init__(self, http: CachedHttpClient) -> None:
        self.http = http

    def fetch_eurusd(self) -> tuple[list[dict], HttpResponse]:
        """Fetch recent ECB EUR/USD reference rates."""
        response = _get_response(
            self.http,
            ECB_EURUSD_URL,
            headers={"Accept": "text/csv"},
            error_message=lambda r: f"HTTP {r.status} from ECB Data Portal",
        )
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
                    "retrieved_at": iso_utc(response.retrieved_at),
                    "verification": "verified",
                }
            )
        return rates, response


class MarketstackClient(_ConfiguredKeyClient):
    """Client for Marketstack ticker identity and EOD endpoints."""

    _missing_key_message = "Marketstack API key is not configured"

    _EOD_FIELDS: ClassVar[tuple[_FieldSpec, ...]] = _fields("symbol", "exchange", "date", "open", "high", "low", "close", "volume", "adj_close")

    _TICKER_V2_DATA_FIELDS: ClassVar[tuple[_FieldSpec, ...]] = _fields(
        "symbol", "name", ("cik", "cik", "or_none"), ("isin", "isin", "or_none"), ("lei", "lei", "or_none"),
        "item_type", "sector", "industry",
    )

    _TICKER_V2_EXCHANGE_FIELDS: ClassVar[tuple[_FieldSpec, ...]] = _fields(
        "mic", "operating_mic", ("exchange_name", "name"), ("exchange_acronym", "acronym"), "country_code", "exchange_lei",
    )

    _TICKER_V1_DATA_FIELDS: ClassVar[tuple[_FieldSpec, ...]] = _fields("symbol", "name")

    _TICKER_V1_EXCHANGE_FIELDS: ClassVar[tuple[_FieldSpec, ...]] = _fields(
        "mic", ("exchange_name", "name"), ("exchange_acronym", "acronym"), "country_code",
    )

    _TICKER_V1_TRAILING_FIELDS: ClassVar[tuple[_FieldSpec, ...]] = _fields("has_eod", "has_intraday")

    def _ticker(
        self,
        symbol: str,
        *,
        api_version: str,
        url_template: str,
        data_fields: tuple[_FieldSpec, ...],
        exchange_fields: tuple[_FieldSpec, ...],
        trailing_fields: tuple[_FieldSpec, ...] = (),
    ) -> dict:
        """Fetch ticker metadata, projecting payload and ``stock_exchange`` fields in order."""
        key = self._require_key()
        encoded = urllib.parse.quote(symbol, safe="")
        url = url_template.format(symbol=encoded) + "?" + urllib.parse.urlencode({"access_key": key})
        payload, response = self._get_json(url, error_message=lambda r: f"Marketstack HTTP {r.status} for {symbol}")
        exchange = payload.get("stock_exchange") or {}
        result: dict = {"provider": "Marketstack", "api_version": api_version, "requested_symbol": symbol}
        result.update(_project_row(payload, data_fields))
        result.update(_project_row(exchange, exchange_fields))
        result.update(_project_row(payload, trailing_fields))
        result.update(_meta(response))
        return result

    def ticker_v2(self, symbol: str) -> dict:
        """Fetch Marketstack V2 ticker metadata."""
        return self._ticker(
            symbol,
            api_version="v2",
            url_template=MARKETSTACK_V2_TICKER,
            data_fields=self._TICKER_V2_DATA_FIELDS,
            exchange_fields=self._TICKER_V2_EXCHANGE_FIELDS,
        )

    def ticker_v1(self, symbol: str) -> dict:
        """Fetch Marketstack V1 ticker metadata."""
        return self._ticker(
            symbol,
            api_version="v1",
            url_template=MARKETSTACK_V1_TICKER,
            data_fields=self._TICKER_V1_DATA_FIELDS,
            exchange_fields=self._TICKER_V1_EXCHANGE_FIELDS,
            trailing_fields=self._TICKER_V1_TRAILING_FIELDS,
        )

    def eod_latest(self, symbols: list[str]) -> dict:
        """Fetch latest EOD rows for a list of symbols."""
        key = self._require_key()
        url = MARKETSTACK_EOD_LATEST + "?" + urllib.parse.urlencode({"access_key": key, "symbols": ",".join(symbols)})
        payload, response = self._get_json(url, error_message=lambda r: f"Marketstack HTTP {r.status} for EOD latest")
        rows = [_project_row(row, self._EOD_FIELDS) for row in payload.get("data", [])]
        return {"provider": "Marketstack", "rows": rows, **_meta(response)}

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
        payload, response = self._get_json(url, error_message=lambda r: f"Marketstack HTTP {r.status} for EOD history")
        raw_rows = payload.get("data", []) if isinstance(payload, dict) else []
        if not isinstance(raw_rows, list):
            raw_rows = []
        rows = [_project_row(row, self._EOD_FIELDS) for row in raw_rows if isinstance(row, dict)]
        return {
            "provider": "Marketstack",
            "rows": rows,
            **_meta(response),
            "pagination": payload.get("pagination") if isinstance(payload, dict) else None,
        }


class FinnhubClient(_ConfiguredKeyClient):
    """Client for Finnhub company profiles and quotes."""

    _missing_key_message = "Finnhub API key is not configured"

    _PROFILE_FIELDS: ClassVar[tuple[_FieldSpec, ...]] = _fields(
        "ticker", "name", "country", "currency", ("estimate_currency", "estimateCurrency"), "exchange", "ipo",
        ("market_capitalization_musd", "marketCapitalization"), ("share_outstanding_m", "shareOutstanding"),
        ("industry", "finnhubIndustry"), "weburl",
    )

    _QUOTE_FIELDS: ClassVar[tuple[_FieldSpec, ...]] = _fields(
        ("current", "c"), ("change", "d"), ("change_pct", "dp"), ("high", "h"), ("low", "l"), ("open", "o"), ("previous_close", "pc"), ("timestamp", "t"),
    )

    _SEARCH_FIELDS: ClassVar[tuple[_FieldSpec, ...]] = _fields("symbol", "displaySymbol", "description", "type")

    _RECOMMENDATION_FIELDS: ClassVar[tuple[_FieldSpec, ...]] = _fields(
        "symbol", "period", ("strong_buy", "strongBuy"), "buy", "hold", "sell", ("strong_sell", "strongSell"),
    )

    def profile2(self, symbol: str) -> dict:
        """Fetch a Finnhub company profile."""
        key = self._require_key()
        url = f"{FINNHUB_BASE}/stock/profile2?" + urllib.parse.urlencode({"symbol": symbol, "token": key})
        payload, response = self._get_json(url, error_message=lambda r: f"Finnhub HTTP {r.status} for {symbol}")
        if not payload:
            raise ProviderError(f"Finnhub returned empty profile for {symbol}")
        return {
            "provider": "Finnhub",
            "requested_symbol": symbol,
            **_project_row(payload, self._PROFILE_FIELDS),
            **_meta(response),
        }

    def quote(self, symbol: str) -> dict:
        """Fetch a latest quote from the provider."""
        key = self._require_key()
        url = f"{FINNHUB_BASE}/quote?" + urllib.parse.urlencode({"symbol": symbol, "token": key})
        payload, response = self._get_json(url, error_message=lambda r: f"Finnhub HTTP {r.status} for {symbol}")
        if not payload or payload.get("c") in (None, 0):
            raise ProviderError(f"Finnhub returned no quote for {symbol}")
        return {
            "provider": "Finnhub",
            "requested_symbol": symbol,
            **_project_row(payload, self._QUOTE_FIELDS),
            **_meta(response),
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
        payload, response = self._get_json(url, error_message=lambda r: f"Finnhub HTTP {r.status} for search {query}")
        raw_items = payload.get("result", []) if isinstance(payload, dict) else []
        if not isinstance(raw_items, list):
            raw_items = []
        items = [_project_row(item, self._SEARCH_FIELDS) for item in raw_items[:limit] if isinstance(item, dict)]
        return {
            "provider": "Finnhub",
            "query": query,
            "exchange": exchange,
            "items": items,
            **_meta(response),
        }

    def recommendation_trends(self, symbol: str) -> dict:
        """Fetch Finnhub analyst recommendation-trend rows for a symbol."""
        key = self._require_key()
        url = f"{FINNHUB_BASE}/stock/recommendation?" + urllib.parse.urlencode({"symbol": symbol, "token": key})
        payload, response = self._get_json(url, error_message=lambda r: f"Finnhub HTTP {r.status} for recommendation trends {symbol}")
        raw_rows = payload if isinstance(payload, list) else []
        rows = [_project_row(item, self._RECOMMENDATION_FIELDS) for item in raw_rows if isinstance(item, dict)]
        return {
            "provider": "Finnhub",
            "requested_symbol": symbol,
            "rows": rows,
            **_meta(response),
        }


class FmpClient(_ConfiguredKeyClient):
    """Client for FMP stable company profile endpoints."""

    _missing_key_message = "FMP API key is not configured"

    _PROFILE_FIELDS: ClassVar[tuple[_FieldSpec, ...]] = _fields(
        "symbol", ("company_name", "companyName"), "price", "currency", "cik", "isin", "cusip", "exchange",
        ("exchange_full_name", "exchangeFullName"), "industry", "sector", "country", "description",
        ("employees", "fullTimeEmployees"), "beta", ("market_cap", "marketCap"),
    )

    _SEARCH_FIELDS: ClassVar[tuple[_FieldSpec, ...]] = _fields(
        "symbol", "name", "currency", ("exchange", ("exchangeFullName", "exchange"), "or"), ("exchange_short", "exchange"),
    )

    _INCOME_FIELDS: ClassVar[tuple[_FieldSpec, ...]] = _fields(
        "date", ("filing_date", "filingDate"), ("accepted_date", "acceptedDate"), ("fiscal_year", "fiscalYear"), "period", ("reported_currency", "reportedCurrency"),
        "revenue", ("cost_of_revenue", "costOfRevenue"), ("gross_profit", "grossProfit"), ("operating_income", "operatingIncome"), "ebitda", ("net_income", "netIncome"),
        ("pretax_income", "incomeBeforeTax"), ("income_tax_expense", "incomeTaxExpense"), ("interest_expense", "interestExpense"), ("eps_diluted", "epsDiluted"),
        ("shares_basic_m", "weightedAverageShsOut", 1e6), ("shares_diluted_m", "weightedAverageShsOutDil", 1e6),
    )

    _BALANCE_FIELDS: ClassVar[tuple[_FieldSpec, ...]] = _fields(
        "date", ("filing_date", "filingDate"), ("reported_currency", "reportedCurrency"),
        ("cash_and_equivalents", "cashAndCashEquivalents"), ("short_term_investments", "shortTermInvestments"), ("cash_and_short_term_investments", "cashAndShortTermInvestments"),
        ("total_debt", "totalDebt"), ("long_term_debt", "longTermDebt"), ("current_debt", ("currentPortionOfLongTermDebt", "shortTermDebt")),
        ("minority_interest", "minorityInterest"), ("preferred_stock", "preferredStock"),
        ("total_stockholders_equity", "totalStockholdersEquity"), ("total_assets", "totalAssets"), ("total_liabilities", "totalLiabilities"), ("net_debt", "netDebt"),
        ("operating_lease_liabilities", "operatingLeaseLiabilities"), ("finance_lease_liabilities", "capitalLeaseObligations"),
        ("long_term_investments", ("longTermInvestments", "investmentsInOtherCompanies")),
    )

    _CASH_FLOW_FIELDS: ClassVar[tuple[_FieldSpec, ...]] = _fields(
        "date", ("filing_date", "filingDate"), ("reported_currency", "reportedCurrency"),
        ("operating_cash_flow", "operatingCashFlow"), ("capital_expenditure", "capitalExpenditure"), ("free_cash_flow", "freeCashFlow"),
        ("depreciation_amortization", "depreciationAndAmortization"), ("stock_based_compensation", "stockBasedCompensation"), ("change_in_working_capital", "changeInWorkingCapital"),
        ("sale_purchase_of_business", "acquisitionsNet"), ("buybacks", ("commonStockRepurchased", "paymentsForRepurchaseOfCommonStock")),
        ("dividends_paid", ("commonDividendsPaid", "netDividendsPaid")),
    )

    def profile(self, symbol: str) -> dict:
        """Fetch a company profile from the provider."""
        key = self._require_key()
        url = f"{FMP_BASE}/profile?" + urllib.parse.urlencode({"symbol": symbol, "apikey": key})
        payload, response = self._get_json(url, error_message=lambda r: f"FMP HTTP {r.status} for {symbol}")
        if not payload or not isinstance(payload, list):
            raise ProviderError(f"FMP returned no profile for {symbol}")
        item = payload[0]
        return {
            "provider": "FMP",
            "requested_symbol": symbol,
            **_project_row(item, self._PROFILE_FIELDS),
            **_meta(response),
        }

    def _stable_list(self, path: str, params: dict, label: str) -> dict:
        key = self._require_key()
        query = {**params, "apikey": key}
        url = f"{FMP_BASE}/{path}?" + urllib.parse.urlencode(query)
        payload, response = self._get_json(url, error_message=lambda r: f"FMP HTTP {r.status} for {label}")
        if not isinstance(payload, list):
            raise ProviderError(f"FMP returned non-list payload for {label}")
        return {"provider": "FMP", "rows": payload, **_meta(response)}

    def _stable_rows(self, path: str, params: dict, label: str, fields: tuple[_FieldSpec, ...]) -> dict:
        """Fetch a stable list and project each row onto ``fields``."""
        result = self._stable_list(path, params, label)
        result["rows"] = [_project_row(item, fields) for item in result["rows"]]
        return result

    def search_symbol(self, query: str, *, limit: int = 10) -> dict:
        """Search FMP symbols/companies by exact symbol or name (stable ``search-symbol``)."""
        result = self._stable_list("search-symbol", {"query": query, "limit": limit}, f"search {query}")
        rows = [_project_row(item, self._SEARCH_FIELDS) for item in result["rows"][:limit]]
        return {**result, "results": rows, "query": query}

    def income_statement(self, symbol: str, *, limit: int = 5, period: str = "annual") -> dict:
        """Fetch normalized annual or quarterly income statements."""
        params = {"symbol": symbol, "limit": limit}
        if period != "annual":
            params["period"] = period
        return self._stable_rows("income-statement", params, f"{symbol} income statement", self._INCOME_FIELDS)

    def balance_sheet(self, symbol: str, *, limit: int = 5) -> dict:
        """Fetch normalized annual balance sheets."""
        return self._stable_rows("balance-sheet-statement", {"symbol": symbol, "limit": limit}, f"{symbol} balance sheet", self._BALANCE_FIELDS)

    def cash_flow(self, symbol: str, *, limit: int = 5) -> dict:
        """Fetch normalized annual cash-flow statements."""
        return self._stable_rows("cash-flow-statement", {"symbol": symbol, "limit": limit}, f"{symbol} cash flow", self._CASH_FLOW_FIELDS)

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
        payload, response = self._get_json(url, error_message=lambda r: f"FMP HTTP {r.status} for FX {symbol}")
        if not isinstance(payload, list) or not payload:
            raise ProviderError(f"FMP returned no FX quote for {symbol}")
        item = payload[0]
        return {
            "provider": "FMP",
            "symbol": symbol,
            "price": item.get("price"),
            "timestamp": item.get("timestamp"),
            **_meta(response),
        }


class EodhdClient(_ConfiguredKeyClient):
    """Client for EODHD EOD prices, FX and symbol search."""

    _missing_key_message = "EODHD API key is not configured"

    _EOD_FIELDS: ClassVar[tuple[_FieldSpec, ...]] = _fields("date", "open", "high", "low", "close", "adjusted_close", "volume")

    _SEARCH_FIELDS: ClassVar[tuple[_FieldSpec, ...]] = _fields(
        ("code", "Code"), ("exchange", "Exchange"), ("name", "Name"), ("type", "Type"), ("country", "Country"), ("currency", "Currency"),
        ("isin", "ISIN"), ("is_primary", "isPrimary"), ("previous_close", "previousClose"), ("previous_close_date", "previousCloseDate"),
    )

    _SYMBOL_LIST_FIELDS: ClassVar[tuple[_FieldSpec, ...]] = _fields(
        ("code", "Code"), ("exchange", "Exchange"), ("name", "Name"), ("type", "Type"), ("isin", ("ISIN", "Isin")), ("currency", "Currency"),
    )

    _FX_FIELDS: ClassVar[tuple[_FieldSpec, ...]] = _fields("date", "close")

    def _eod_payload(self, symbol: str, from_date: str, to_date: str, *, error_label: str) -> tuple[Any, HttpResponse]:
        """GET the EODHD daily EOD endpoint shared by ``eod`` and ``fx_series``."""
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
        return self._get_json(url, error_message=lambda r: f"EODHD HTTP {r.status} for {error_label}")

    def eod(
        self,
        symbol: str,
        from_date: str,
        to_date: str,
        limit_rows: int = 5,
    ) -> dict:
        """Fetch daily EOD rows for a symbol."""
        payload, response = self._eod_payload(symbol, from_date, to_date, error_label=symbol)
        if not isinstance(payload, list) or not payload:
            raise ProviderError(f"EODHD returned no rows for {symbol}")
        rows = [_project_row(row, self._EOD_FIELDS) for row in payload[-limit_rows:]]
        return {
            "provider": "EODHD",
            "symbol": symbol,
            "rows": rows,
            "latest": rows[-1],
            **_meta(response),
        }

    def search(self, query: str, limit: int = 10) -> dict:
        """Search EODHD symbols by query."""
        key = self._require_key()
        url = f"{EODHD_BASE}/search/" + urllib.parse.quote(query) + "?" + urllib.parse.urlencode({"api_token": key, "fmt": "json", "limit": limit})
        payload, response = self._get_json(url, error_message=lambda r: f"EODHD HTTP {r.status} for search {query}")
        items = payload if isinstance(payload, list) else []
        return {
            "provider": "EODHD",
            "query": query,
            "items": [_project_row(item, self._SEARCH_FIELDS) for item in items[:limit]],
            **_meta(response),
        }

    def symbol_list(self, exchange: str) -> dict:
        """Fetch the full EODHD symbol list for an exchange."""
        key = self._require_key()
        encoded = urllib.parse.quote(exchange, safe="")
        url = f"{EODHD_BASE}/exchange-symbol-list/{encoded}?" + urllib.parse.urlencode({"api_token": key, "fmt": "json"})
        payload, response = self._get_json(url, error_message=lambda r: f"EODHD HTTP {r.status} for exchange symbol list {exchange}")
        raw_items = payload if isinstance(payload, list) else []
        items = [_project_row(item, self._SYMBOL_LIST_FIELDS) for item in raw_items if isinstance(item, dict)]
        return {
            "provider": "EODHD",
            "exchange": exchange,
            "items": items,
            **_meta(response),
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
        symbol = f"{pair}.FOREX"
        payload, response = self._eod_payload(symbol, from_date, to_date, error_label=f"FX {pair}")
        if not isinstance(payload, list) or not payload:
            raise ProviderError(f"EODHD returned no FX rows for {pair}")
        rows = [_project_row(row, self._FX_FIELDS) for row in payload if isinstance(row, dict)]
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
            **_meta(response),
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
        payload, response = self._get_json(url, error_message=lambda r: f"EODHD HTTP {r.status} for intraday {symbol}")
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
            **_meta(response),
        }
