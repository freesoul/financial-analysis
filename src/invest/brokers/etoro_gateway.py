"""Explicitly opted-in, read-only access to the eToro public portfolio API.

Only the documented real/demo portfolio snapshot endpoint is requested. The
API key and user key are sent as headers and never persisted or logged; the
response body is retained only as private evidence.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from .base import Acquisition
from .config import load_etoro_config
from .errors import BrokerAuthenticationError, BrokerConfigurationError, BrokerError, BrokerRateLimitError, BrokerReportIncompleteError, BrokerUnavailableError
from .etoro_normalize import normalize_portfolio
from .policies import ETORO_POLICY
from .security import EndpointAllowlist, assert_tls_verification_enabled, configured_tls_context

_REAL_PATH = "/api/v1/trading/info/portfolio"
_DEMO_PATH = "/api/v1/trading/info/demo/portfolio"
_REAL_PNL_PATH = "/api/v1/trading/info/real/pnl"
_DEMO_PNL_PATH = "/api/v1/trading/info/demo/pnl"
_BALANCES_PATH = "/api/v1/balances/trading"
_BALANCES_HISTORY_PATH = "/api/v1/balances/trading/history"
_TRADE_HISTORY_PATH = "/api/v1/trading/info/trade/history"
_TRADE_HISTORY_DEMO_PATH = "/api/v1/trading/info/demo/trade/history"
_MARKET_SEARCH_PATH = "/api/v1/market-data/search"
_MARKET_INSTRUMENTS_PATH = "/api/v1/market-data/instruments"
_MARKET_RATES_PATH = "/api/v1/market-data/instruments/rates"
_MAX_RESPONSE = 16 * 1024 * 1024


class EToroAllowlist:
    """Fixed host and exact real/demo portfolio GET paths."""

    def __init__(self, base_url: str):
        parts = urlsplit(base_url)
        if parts.scheme != "https" or not parts.hostname:
            raise BrokerConfigurationError("eToro base URL must be HTTPS")
        self.base_url = base_url.rstrip("/")
        paths = [
            _REAL_PATH,
            _DEMO_PATH,
            _REAL_PNL_PATH,
            _DEMO_PNL_PATH,
            _BALANCES_PATH,
            _BALANCES_HISTORY_PATH,
            _TRADE_HISTORY_PATH,
            _TRADE_HISTORY_DEMO_PATH,
            _MARKET_SEARCH_PATH,
            _MARKET_INSTRUMENTS_PATH,
            _MARKET_RATES_PATH,
        ]
        query = {
            _TRADE_HISTORY_PATH: {"minDate", "MinDate", "page", "pageSize"},
            _TRADE_HISTORY_DEMO_PATH: {"minDate", "MinDate", "page", "pageSize"},
            _MARKET_SEARCH_PATH: {"fields", "internalSymbolFull", "instrumentId"},
            _MARKET_INSTRUMENTS_PATH: {"instrumentIds"},
            _MARKET_RATES_PATH: {"instrumentIds"},
        }
        # Projection/ID lists contain commas and digits: allow a slightly wider
        # but still constrained charset only on these exact endpoints.
        value_patterns = {
            _MARKET_SEARCH_PATH: r"[A-Za-z0-9,._~-]{1,4096}",
            _MARKET_INSTRUMENTS_PATH: r"[0-9,]{1,4096}",
            _MARKET_RATES_PATH: r"[0-9,]{1,4096}",
        }
        self._fixed = EndpointAllowlist({"GET": paths}, host=parts.hostname, port=parts.port or 443, query=query, value_patterns=value_patterns)

    def origin(self) -> str:
        """Return the fixed HTTPS origin for building allowed URLs."""
        parts = urlsplit(self.base_url)
        return f"https://{parts.netloc}"

    def require_allowed(self, method: str, url: str) -> None:
        """Fail closed without disclosing the URL."""
        if not self._fixed.is_allowed(method, url):
            raise PermissionError("eToro endpoint is not allowlisted")


class VerifiedEToroTransport:
    """Direct HTTPS transport with mandatory certificate and hostname verification."""

    def __init__(self, allowlist: EToroAllowlist, timeout: float = 15.0):
        self._allowlist = allowlist
        self._timeout = timeout
        try:
            self._context = configured_tls_context(None)
            assert_tls_verification_enabled(self._context)
        except (OSError, ValueError):
            raise BrokerConfigurationError("eToro TLS configuration is invalid") from None

    def request(self, method, url, headers, body, connect_timeout, read_timeout):
        """Make one allowlisted request and return the private response."""
        self._allowlist.require_allowed(method, url)
        parts = urlsplit(url)
        connection = http.client.HTTPSConnection(parts.hostname, parts.port or 443, context=self._context, timeout=connect_timeout)
        try:
            connection.connect()
            if connection.sock is not None:
                connection.sock.settimeout(read_timeout)
            target = parts.path + (f"?{parts.query}" if parts.query else "")
            connection.request(method, target, body=body, headers=headers)
            response = connection.getresponse()
            raw = response.read(_MAX_RESPONSE + 1)
            if len(raw) > _MAX_RESPONSE:
                raise BrokerUnavailableError("eToro response exceeded the size limit")
            return response.status, {}, raw
        except (OSError, http.client.HTTPException, ValueError):
            raise BrokerUnavailableError("eToro HTTPS request failed") from None
        finally:
            connection.close()


def _json(raw: bytes):
    try:
        payload = json.loads(raw)
    except (ValueError, UnicodeError, TypeError):
        raise BrokerReportIncompleteError("eToro returned invalid JSON") from None
    if not isinstance(payload, dict):
        raise BrokerReportIncompleteError("eToro returned an unexpected response")
    return payload


class EToroClient:
    """Read-only connector; API keys and payloads are never represented."""

    broker = "etoro"

    def __init__(self, config: dict, *, store, transport=None, clock=time.monotonic, sleep=time.sleep, now=None, account_id=None):
        etoro = config.get("etoro")
        if etoro is None or not etoro.configured:
            raise BrokerConfigurationError("eToro credentials are incomplete; set ETORO_API_KEY and ETORO_USER_KEY")
        if config.get("sync_enabled") is not True:
            raise BrokerConfigurationError("eToro live sync is disabled; set ETORO_SYNC_ENABLED=true to opt in")
        if store is None:
            raise BrokerConfigurationError("eToro live sync requires private storage for shared request pacing")
        self.profile = config.get("profile", "default")
        self.environment = config.get("environment", "real")
        self._demo = self.environment == "demo"
        self._allowlist = EToroAllowlist(config.get("base_url") or "https://public-api.etoro.com/api/v1")
        self._api_key = etoro.get("api_key")
        self._user_key = etoro.get("user_key")
        self._account_id = account_id or f"etoro_{self.environment}"
        self._store = store
        self._transport = transport if transport is not None else VerifiedEToroTransport(self._allowlist)
        self._clock = clock
        self._sleep = sleep
        self._now = now or (lambda: datetime.now(UTC))

    def __repr__(self):
        return "<EToroClient private>"

    def _request(self, path: str, params: dict | None = None):
        url = self._allowlist.origin() + path
        if params:
            url = url + "?" + urlencode(params)
        self._allowlist.require_allowed("GET", url)
        headers = {"Accept": "application/json", "User-Agent": "invest-etoro/1", "x-request-id": str(uuid.uuid4())}
        if self._api_key:
            headers["x-api-key"] = self._api_key
        if self._user_key:
            headers["x-user-key"] = self._user_key
        policy = ETORO_POLICY
        # Pacing keyed to the user key, never the api key or account id.
        budget_key = "etoro_user"
        for attempt in range(policy.max_retries + 1):
            try:
                with self._store.budget_lease("etoro", budget_key, clock=self._clock, sleep=self._sleep):
                    status, _response_headers, raw = self._transport.request("GET", url, headers, None, policy.connect_timeout_seconds, policy.read_timeout_seconds)
            except BrokerError:
                if attempt < policy.max_retries:
                    self._sleep(policy.backoff_base_seconds)
                    continue
                raise BrokerUnavailableError("eToro request failed") from None
            except Exception:  # pylint: disable=broad-exception-caught
                raise BrokerUnavailableError("eToro request failed") from None
            if not isinstance(status, int) or not isinstance(raw, bytes):
                raise BrokerReportIncompleteError("eToro returned an invalid response")
            if status in (401, 403):
                raise BrokerAuthenticationError("eToro credentials were rejected or lack read permission")
            if 200 <= status < 300:
                return raw
            if status == 429:
                if attempt < policy.max_retries:
                    self._sleep(policy.backoff_base_seconds * (attempt + 1))
                    continue
                raise BrokerRateLimitError("eToro rate limit reached")
            if status in (500, 502, 503, 504) and attempt < policy.max_retries:
                self._sleep(policy.backoff_base_seconds)
                continue
            raise BrokerUnavailableError("eToro endpoint returned an error")
        raise BrokerUnavailableError("eToro request failed")

    def session_state(self) -> dict:
        """Perform one authenticated read; return counts only, never IDs or keys."""
        raw = self._request(_DEMO_PATH if self._demo else _REAL_PATH)
        payload = _json(raw)
        portfolio = payload.get("clientPortfolio")
        if not isinstance(portfolio, dict) or not isinstance(portfolio.get("positions"), list):
            raise BrokerReportIncompleteError("eToro portfolio response is incomplete")
        return {"authenticated": True, "environment": self.environment, "position_count": len(portfolio["positions"])}

    def test_connection(self):
        """Authenticate and count open positions; never return account payload."""
        state = self.session_state()
        return {"status": "connected", "read_only": True, "environment": state["environment"], "position_count": state["position_count"], "accounts_masked": True}

    def _fetch_pnl(self):
        """Return the parsed PnL payload, or None when the endpoint is unavailable."""
        try:
            return _json(self._request(_DEMO_PNL_PATH if self._demo else _REAL_PNL_PATH))
        except BrokerAuthenticationError:
            raise
        except BrokerError:
            return None

    def _fetch_equity(self):
        """Return the broker-reported total trading balance, or None when unavailable."""
        try:
            payload = _json(self._request(_BALANCES_PATH))
        except BrokerAuthenticationError:
            raise
        except BrokerError:
            return None
        value = payload.get("totalBalance") if isinstance(payload, dict) else None
        return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None

    def _fetch_trade_history(self, days: int = 364):
        """Return closed-trade history rows (list) or [] when unavailable (max < 1 year)."""
        min_date = (self._now().astimezone(UTC) - timedelta(days=max(1, min(days, 364)))).date().isoformat()
        path = _TRADE_HISTORY_DEMO_PATH if self._demo else _TRADE_HISTORY_PATH
        try:
            payload = json.loads(self._request(path, {"MinDate": min_date}))
        except BrokerAuthenticationError:
            raise
        except BrokerError:
            return []
        except (ValueError, TypeError):
            return []
        return payload if isinstance(payload, list) else []

    def _fetch_balance_history(self):
        """Return end-of-day balance snapshots (best effort; 12-month limit)."""
        # The balances/{type} family is not environment-prefixed; use trading.
        path = _BALANCES_HISTORY_PATH
        try:
            payload = _json(self._request(path))
        except BrokerAuthenticationError:
            raise
        except BrokerError:
            return []
        snapshots = payload.get("snapshots") if isinstance(payload, dict) else None
        return snapshots if isinstance(snapshots, list) else []

    def _resolve_instruments(self, instrument_ids):
        """Resolve instrument id -> {name, instrument_type_id, exchange_id, symbol, isin} (best effort).

        Display data comes from one batch call; symbol/ISIN from a per-id search.
        Failures leave an id unresolved rather than fabricating identity.
        """
        ids = sorted({int(i) for i in instrument_ids if isinstance(i, int)})
        if not ids:
            return {}
        cache = self._load_instrument_cache()
        mapping = {i: cache[i] for i in ids if i in cache}
        missing = [i for i in ids if i not in mapping]
        if not missing:
            return mapping
        ids = missing
        try:
            batch = _json(self._request(_MARKET_INSTRUMENTS_PATH, {"instrumentIds": ",".join(str(i) for i in ids)}))
        except BrokerAuthenticationError:
            raise
        except BrokerError:
            return mapping
        for item in batch.get("instrumentDisplayDatas", []) if isinstance(batch, dict) else []:
            if isinstance(item, dict) and isinstance(item.get("instrumentID"), int):
                mapping[item["instrumentID"]] = {
                    "name": item.get("instrumentDisplayName"),
                    "instrument_type_id": item.get("instrumentTypeID"),
                    "exchange_id": item.get("exchangeID"),
                }
        for instrument_id in ids:
            try:
                search = _json(self._request(_MARKET_SEARCH_PATH, {"instrumentId": str(instrument_id), "fields": "instrumentId,internalSymbolFull,isin,internalExchangeName"}))
            except BrokerAuthenticationError:
                raise
            except BrokerError:
                continue
            for item in search.get("items", []) if isinstance(search, dict) else []:
                if isinstance(item, dict) and item.get("instrumentId") == instrument_id:
                    entry = mapping.setdefault(instrument_id, {})
                    entry["symbol"] = item.get("internalSymbolFull")
                    entry["isin"] = item.get("isin")
                    entry.setdefault("exchange_name", item.get("internalExchangeName"))
                    break
        self._save_instrument_cache({**cache, **mapping})
        return mapping

    def _cache_path(self):
        root = getattr(self._store, "root", None)
        return Path(root) / "cache" / "etoro-instrument-metadata.json" if root is not None else None

    def _load_instrument_cache(self) -> dict:
        path = self._cache_path()
        if path is None:
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return {int(k): v for k, v in data.items()} if isinstance(data, dict) else {}

    def _save_instrument_cache(self, mapping: dict) -> None:
        path = self._cache_path()
        if path is None:
            return
        try:
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            path.write_text(json.dumps({str(k): v for k, v in mapping.items()}, sort_keys=True), encoding="utf-8")
            path.chmod(0o600)
        except OSError:
            pass

    def fetch(self, start=None, end=None):
        """Fetch the current portfolio snapshot (with current values) without persisting evidence."""
        if start is not None or end is not None:
            raise BrokerConfigurationError("eToro only supports current snapshots")
        raw = self._request(_DEMO_PATH if self._demo else _REAL_PATH)
        payload = _json(raw)
        pnl_payload = self._fetch_pnl()
        broker_equity = self._fetch_equity()
        # Evidence must change when current-value inputs change, so bundle every
        # read used for normalization; the digest is the snapshot identity.
        trade_history = self._fetch_trade_history()
        balance_history = self._fetch_balance_history()
        position_ids = {p.get("instrumentID") for p in (payload.get("clientPortfolio", {}) or {}).get("positions", []) if isinstance(p, dict)}
        instrument_metadata = self._resolve_instruments(position_ids)
        evidence = json.dumps(
            {"portfolio": payload, "pnl": pnl_payload, "broker_equity": broker_equity, "trade_history": trade_history, "balance_history": balance_history, "instruments": instrument_metadata},
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        ).encode()
        now = self._now()
        if not isinstance(now, datetime) or now.utcoffset() is None:
            raise BrokerConfigurationError("eToro clock must be timezone-aware")
        timestamp = now.astimezone(UTC).isoformat()
        acquisition = Acquisition()
        try:
            result = normalize_portfolio(
                self._account_id,
                payload,
                evidence=evidence,
                fetched_at=timestamp,
                imported_at=timestamp,
                demo=self._demo,
                pnl_payload=pnl_payload,
                broker_equity=broker_equity,
                trade_history=trade_history,
                balance_history=balance_history,
                instrument_metadata=instrument_metadata,
            )
        except BrokerError as exc:
            if isinstance(exc, BrokerAuthenticationError):
                raise
            acquisition.warnings.append("The eToro portfolio snapshot was incomplete and was skipped; existing holdings remain unchanged.")
            return acquisition
        name = "etoro_portfolio_" + hashlib.sha256(self._account_id.encode()).hexdigest()[:24]
        acquisition.batches.append(result)
        acquisition.evidence.append((name, evidence, "application/json"))
        return acquisition


def build_etoro_client(profile: str | None = None, env_map: dict[str, str] | None = None, *, store, account_id=None) -> EToroClient:
    """Load the resolved eToro configuration and construct a client."""
    config = load_etoro_config(profile=profile, env_map=env_map)
    return EToroClient(config, store=store, account_id=account_id)
