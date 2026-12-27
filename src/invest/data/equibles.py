"""Equibles REST API adapter built on the shared CachedHttpClient.

The adapter owns only Equibles API communication, endpoint parameters, provider-specific error
classification and cache freshness defaults. Financial interpretation lives in
``invest.analysis.equibles`` so the downstream engine is independent of this transport.

Credentials are sent exclusively in the ``Authorization: Bearer ...`` request header. They are never
included in URLs, cache metadata, exceptions, diagnostics or serialized outputs.
"""

from __future__ import annotations

# The adapter intentionally exposes one small method per documented REST endpoint.
# pylint: disable=too-many-public-methods
import json
import urllib.parse
from datetime import UTC, datetime, timedelta
from typing import Any

from ..config import env, load_dotenv
from ..errors import (
    AuthenticationError,
    EntitlementError,
    MissingDataError,
    ProviderError,
    QuotaExhaustedError,
    TransientProviderError,
)
from .http import CachedHttpClient, HttpResponse, OfflineTransport, OfflineViolation, ResponseStore, sanitize_url
from .policies import get_policy

EQUIBLES_BASE_URL = "https://api.equibles.com/v1"
EQUIBLES_API_KEY_ENV = "EQUIBLES_API_KEY"
EQUIBLES_ENABLED_ENV = "EQUIBLES_ENABLED"

# Endpoint-specific freshness: historical and corporate-action data is reusable, while guidance,
# insider activity and estimates refresh on shorter publication-driven windows.
FRESHNESS_SECONDS = {
    "listings": 30 * 86400,
    "stock": 30 * 86400,
    "financial_facts": 7 * 86400,
    "financial_statement": 7 * 86400,
    "revenue_breakdown": 7 * 86400,
    "kpis": 7 * 86400,
    "guidance": 86400,
    "valuation_multiples": 86400,
    "analyst_estimates": 86400,
    "non_gaap_bridge": 7 * 86400,
    "debt_profile": 7 * 86400,
    "going_concern": 7 * 86400,
    "customer_concentration": 7 * 86400,
    "dividends": 7 * 86400,
    "splits": 7 * 86400,
    "buyback_programs": 7 * 86400,
    "atm_programs": 7 * 86400,
    "insider_transactions": 86400,
    "insider_ownership": 86400,
    "executive_compensation": 7 * 86400,
    "investor_events": 7 * 86400,
    "earnings_call": 7 * 86400,
    "earnings_call_transcript": 30 * 86400,
    "earnings_briefs": 7 * 86400,
    "shareholder_votes": 30 * 86400,
    "ir_news": 86400,
}


def _iso_date(value: str | datetime | None) -> str | None:
    """Normalize a date/datetime to ISO date text."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.astimezone(UTC).date().isoformat()
    return str(value)[:10]


def _int_or_none(value: Any) -> int | None:
    """Parse an integer metric header value when possible."""
    try:
        return int(float(str(value).strip()))
    except (TypeError, ValueError):
        return None


class EquiblesClient:
    """Small endpoint adapter over CachedHttpClient for api.equibles.com/v1."""

    def __init__(
        self,
        http: CachedHttpClient,
        api_key: str | None = None,
        *,
        enabled: bool | None = None,
    ) -> None:
        """Initialize the adapter and read the gitignored API key from the environment."""
        self.http = http
        if api_key is None:
            load_dotenv()
            api_key = env(EQUIBLES_API_KEY_ENV)
        self._api_key = str(api_key).strip() if api_key else ""
        if enabled is None:
            load_dotenv()
            raw_enabled = str(env(EQUIBLES_ENABLED_ENV, "true") or "true").strip().lower()
            enabled = raw_enabled not in {"0", "false", "no", "off", "disabled"}
        self.enabled = bool(enabled)

    @property
    def configured(self) -> bool:
        """Return True when the client is enabled and an API key is configured."""
        return bool(self.enabled and self._api_key)

    def __repr__(self) -> str:  # never expose credentials
        """Return a credential-free representation."""
        return f"EquiblesClient(configured={self.configured}, enabled={self.enabled})"

    def remaining_budget(self) -> int | None:
        """Return the remaining local/provider daily request allowance for today, if known."""
        try:
            snapshot = self.http.quotas.snapshot().get("equibles") or {}
        except OSError:
            return None
        now = self.http.clock() if hasattr(self.http, "clock") else datetime.now(UTC)
        today = now.astimezone(UTC).date().isoformat()
        policy = get_policy("equibles", getattr(self.http, "policies", None))
        remaining: int | None = None
        if policy.daily_quota is not None:
            used = int(snapshot.get("day_count", 0)) if snapshot.get("day") == today else 0
            remaining = max(0, policy.daily_quota - used)
        if snapshot.get("day") == today and snapshot.get("provider_remaining_day") == today and snapshot.get("provider_remaining") is not None:
            provider_remaining = _int_or_none(snapshot.get("provider_remaining"))
            if provider_remaining is not None:
                remaining = provider_remaining if remaining is None else min(remaining, max(0, provider_remaining))
        return remaining

    def _authorization_headers(self) -> dict[str, str]:
        """Build request headers without logging or storing the bearer token."""
        return {"Authorization": f"Bearer {self._api_key}", "Accept": "application/json"}

    def _get(
        self,
        path: str,
        params: dict[str, Any] | None = None,
        *,
        freshness_key: str,
    ) -> HttpResponse:
        """Execute a cached Equibles GET request and classify provider errors."""
        if not self.enabled:
            raise ProviderError("Equibles provider disabled (EQUIBLES_ENABLED=false)")
        if not self._api_key:
            raise AuthenticationError("EQUIBLES_API_KEY is not configured; Equibles requests skipped")
        url = EQUIBLES_BASE_URL + path
        clean = {key: value for key, value in (params or {}).items() if value is not None and value != ""}
        if clean:
            url += "?" + urllib.parse.urlencode(clean, doseq=True)
        freshness = float(FRESHNESS_SECONDS.get(freshness_key, 86400))
        # Offline mode must never count blocked requests as external calls. Serve fresh cached
        # Equibles responses and fail missing/stale entries before the transport metrics increment.
        if isinstance(self.http.transport, OfflineTransport):
            cached = self.http.store.load(ResponseStore.cache_key("GET", url, None)) if self.http.store is not None else None
            if cached is None:
                raise OfflineViolation(f"offline: Equibles cache miss for {sanitize_url(url)}")
            fresh_until = cached.fresh_until or (cached.retrieved_at + timedelta(seconds=freshness))
            endpoint_fresh_until = cached.retrieved_at + timedelta(seconds=freshness)
            if not cached.negative_cache:
                fresh_until = min(fresh_until, endpoint_fresh_until)
            if fresh_until < self.http.clock():
                raise OfflineViolation(f"offline: Equibles cached response stale for {sanitize_url(url)}")
        response = self.http.get(
            url,
            headers=self._authorization_headers(),
            provider="equibles",
            freshness_seconds=freshness,
        )
        self._raise_for_status(response)
        return response

    def _raise_for_status(self, response: HttpResponse) -> None:
        """Raise a classified provider exception for non-success HTTP responses."""
        status = int(response.status)
        if 200 <= status < 300:
            return
        url = sanitize_url(response.url)
        error_code = ""
        error_message = ""
        try:
            payload = json.loads(response.body.decode("utf-8"))
            error = payload.get("error") if isinstance(payload, dict) else None
            if isinstance(error, dict):
                error_code = str(error.get("code") or "")
                error_message = str(error.get("message") or "")
        except (UnicodeDecodeError, json.JSONDecodeError, AttributeError):
            payload = None
        suffix = f" [{error_code}]" if error_code else ""
        if status == 401:
            raise AuthenticationError(f"Equibles authentication failed (HTTP 401{suffix}); check {EQUIBLES_API_KEY_ENV}")
        if status == 403:
            raise EntitlementError(f"Equibles entitlement restriction (HTTP 403{suffix}) at {url}: the current plan does not include this data")
        if status in (404, 410):
            raise MissingDataError(f"Equibles resource not found (HTTP {status}{suffix}) at {url}")
        if status == 429:
            headers_lower = {str(key).lower(): value for key, value in (response.headers or {}).items()}
            retry_after = headers_lower.get("retry-after")
            message = error_message.lower()
            if "parallel" in message:
                detail = f"Retry-After={retry_after}s" if retry_after else "retry after in-flight requests finish"
                raise TransientProviderError(f"Equibles parallel request limit (HTTP 429, uncharged) at {url}; {detail}")
            reset = headers_lower.get("x-ratelimit-reset")
            detail_parts = ["daily allowance exhausted; reset at 00:00 UTC"]
            if reset:
                detail_parts.append(f"reset_epoch={reset}")
            if retry_after:
                detail_parts.append(f"Retry-After={retry_after}s")
            raise QuotaExhaustedError(f"Equibles daily quota exhausted (HTTP 429{suffix}) at {url}; " + ", ".join(detail_parts))
        if status == 402:
            raise QuotaExhaustedError(f"Equibles plan/quota response (HTTP {status}{suffix}) at {url}")
        if status in (408, 425) or status >= 500:
            raise TransientProviderError(f"Equibles transient error (HTTP {status}{suffix}) at {url}")
        raise ProviderError(f"Equibles request failed (HTTP {status}{suffix}) at {url}")

    # --- Identity / listings -----------------------------------------------------------------
    def listings(
        self,
        *,
        query: str | None = None,
        isin: str | None = None,
        exchange: str | None = None,
        market: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> HttpResponse:
        """Search Equibles exchange listings by ticker, name or ISIN."""
        return self._get(
            "/listings",
            {"query": query, "isin": isin, "exchange": exchange, "market": market, "limit": limit, "offset": offset},
            freshness_key="listings",
        )

    def stock(self, ticker: str) -> HttpResponse:
        """Fetch the Equibles company profile for one listing ticker."""
        return self._get(f"/stocks/{urllib.parse.quote(str(ticker).strip(), safe=':')}", freshness_key="stock")

    # --- Financial statements and facts ------------------------------------------------------
    def financial_facts(self, ticker: str) -> HttpResponse:
        """Fetch normalized annual/quarterly financial facts for one listing ticker."""
        return self._get(
            f"/stocks/{urllib.parse.quote(str(ticker).strip(), safe=':')}/financial-facts",
            freshness_key="financial_facts",
        )

    def financial_statement(
        self,
        ticker: str,
        statement: str,
        *,
        year: int | None = None,
        period: str | None = None,
        as_of: str | datetime | None = None,
    ) -> HttpResponse:
        """Fetch one financial statement with optional period/year/as-of filters."""
        if statement not in {"income", "balance", "cashflow"}:
            raise ProviderError(f"unsupported Equibles statement {statement!r}; expected income, balance or cashflow")
        return self._get(
            f"/stocks/{urllib.parse.quote(str(ticker).strip(), safe=':')}/financial-statements/{statement}",
            {"year": year, "period": period, "asOf": _iso_date(as_of)},
            freshness_key="financial_statement",
        )

    def revenue_breakdown(self, ticker: str) -> HttpResponse:
        """Fetch historical revenue by segment, geography and product."""
        return self._get(
            f"/stocks/{urllib.parse.quote(str(ticker).strip(), safe=':')}/revenue-breakdown",
            freshness_key="revenue_breakdown",
        )

    def kpis(self, ticker: str) -> HttpResponse:
        """Fetch issuer-specific operating KPI series and source observations."""
        return self._get(
            f"/stocks/{urllib.parse.quote(str(ticker).strip(), safe=':')}/kpis",
            freshness_key="kpis",
        )

    def guidance(
        self,
        ticker: str,
        *,
        fiscal_year: int | None = None,
        max_releases: int | None = None,
        limit: int | None = None,
    ) -> HttpResponse:
        """Fetch structured forward-guidance rows grouped by release."""
        return self._get(
            f"/stocks/{urllib.parse.quote(str(ticker).strip(), safe=':')}/guidance",
            {"fiscalYear": fiscal_year, "maxReleases": max_releases, "limit": limit},
            freshness_key="guidance",
        )

    def valuation_multiples(self, ticker: str) -> HttpResponse:
        """Fetch valuation-multiple history and industry peer context."""
        return self._get(
            f"/stocks/{urllib.parse.quote(str(ticker).strip(), safe=':')}/valuation-multiples",
            freshness_key="valuation_multiples",
        )

    def analyst_estimates(
        self,
        ticker: str,
        *,
        as_of: str | datetime | None = None,
        metric: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> HttpResponse:
        """Fetch compiled analyst estimates, optionally filtered by as-of/metric."""
        params: dict[str, Any] = {"limit": limit, "offset": offset, "metric": metric}
        if as_of is not None:
            if isinstance(as_of, datetime):
                params["asOf"] = as_of.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            else:
                params["asOf"] = str(as_of)
        return self._get(
            f"/stocks/{urllib.parse.quote(str(ticker).strip(), safe=':')}/analyst-estimates",
            params,
            freshness_key="analyst_estimates",
        )

    def non_gaap_bridge(self, ticker: str, *, limit: int = 6) -> HttpResponse:
        """Fetch non-GAAP reconciliation bridge data."""
        return self._get(
            f"/stocks/{urllib.parse.quote(str(ticker).strip(), safe=':')}/non-gaap-bridge",
            {"limit": limit},
            freshness_key="non_gaap_bridge",
        )

    def debt_profile(self, ticker: str, *, reported_total_limit: int = 25, instrument_limit: int = 25) -> HttpResponse:
        """Fetch debt instruments, maturity profile and reported debt balances."""
        return self._get(
            f"/stocks/{urllib.parse.quote(str(ticker).strip(), safe=':')}/debt-profile",
            {"reportedTotalLimit": reported_total_limit, "instrumentLimit": instrument_limit},
            freshness_key="debt_profile",
        )

    def going_concern(self, ticker: str) -> HttpResponse:
        """Fetch going-concern disclosure status and supporting excerpt."""
        return self._get(
            f"/stocks/{urllib.parse.quote(str(ticker).strip(), safe=':')}/going-concern",
            freshness_key="going_concern",
        )

    def customer_concentration(self, ticker: str) -> HttpResponse:
        """Fetch disclosed customer-concentration observations."""
        return self._get(
            f"/stocks/{urllib.parse.quote(str(ticker).strip(), safe=':')}/customer-concentration",
            freshness_key="customer_concentration",
        )

    # --- Shareholder returns and corporate actions -------------------------------------------
    def dividends(
        self,
        ticker: str,
        *,
        start_date: str | datetime | None = None,
        end_date: str | datetime | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> HttpResponse:
        """Fetch dividend history within an optional date window."""
        return self._get(
            f"/stocks/{urllib.parse.quote(str(ticker).strip(), safe=':')}/dividends",
            {"startDate": _iso_date(start_date), "endDate": _iso_date(end_date), "limit": limit, "offset": offset},
            freshness_key="dividends",
        )

    def splits(
        self,
        ticker: str,
        *,
        start_date: str | datetime | None = None,
        end_date: str | datetime | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> HttpResponse:
        """Fetch stock-split history within an optional date window."""
        return self._get(
            f"/stocks/{urllib.parse.quote(str(ticker).strip(), safe=':')}/splits",
            {"startDate": _iso_date(start_date), "endDate": _iso_date(end_date), "limit": limit, "offset": offset},
            freshness_key="splits",
        )

    def buyback_programs(self, ticker: str) -> HttpResponse:
        """Fetch authorized and executed share-repurchase program history."""
        return self._get(
            f"/stocks/{urllib.parse.quote(str(ticker).strip(), safe=':')}/buyback-programs",
            freshness_key="buyback_programs",
        )

    def atm_programs(self, ticker: str) -> HttpResponse:
        """Fetch at-the-market issuance program history."""
        return self._get(
            f"/stocks/{urllib.parse.quote(str(ticker).strip(), safe=':')}/atm-programs",
            freshness_key="atm_programs",
        )

    # --- Governance and management -----------------------------------------------------------
    def insider_transactions(
        self,
        ticker: str,
        *,
        start_date: str | datetime | None = None,
        end_date: str | datetime | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> HttpResponse:
        """Fetch insider transaction observations within an optional window."""
        return self._get(
            f"/stocks/{urllib.parse.quote(str(ticker).strip(), safe=':')}/insider-transactions",
            {"startDate": _iso_date(start_date), "endDate": _iso_date(end_date), "limit": limit, "offset": offset},
            freshness_key="insider_transactions",
        )

    def insider_ownership(self, ticker: str) -> HttpResponse:
        """Fetch reported insider ownership observations."""
        return self._get(
            f"/stocks/{urllib.parse.quote(str(ticker).strip(), safe=':')}/insider-ownership",
            freshness_key="insider_ownership",
        )

    def executive_compensation(self, ticker: str) -> HttpResponse:
        """Fetch executive compensation observations."""
        return self._get(
            f"/stocks/{urllib.parse.quote(str(ticker).strip(), safe=':')}/executive-compensation",
            freshness_key="executive_compensation",
        )

    def shareholder_votes(self, ticker: str, *, limit: int = 5) -> HttpResponse:
        """Fetch shareholder vote results."""
        return self._get(
            f"/stocks/{urllib.parse.quote(str(ticker).strip(), safe=':')}/shareholder-votes",
            {"limit": limit},
            freshness_key="shareholder_votes",
        )

    # --- Earnings calls, transcripts and news ------------------------------------------------
    def investor_events(self, ticker: str, *, limit: int = 25, offset: int = 0) -> HttpResponse:
        """Fetch investor events including earnings-call availability and transcripts."""
        return self._get(
            f"/stocks/{urllib.parse.quote(str(ticker).strip(), safe=':')}/investor-events",
            {"limit": limit, "offset": offset},
            freshness_key="investor_events",
        )

    def earnings_call(self, ticker: str, fiscal_year: int, fiscal_quarter: int) -> HttpResponse:
        """Fetch one earnings-call event by fiscal year and quarter."""
        return self._get(
            f"/stocks/{urllib.parse.quote(str(ticker).strip(), safe=':')}/earnings-calls/{int(fiscal_year)}/{int(fiscal_quarter)}",
            freshness_key="earnings_call",
        )

    def earnings_call_transcript(
        self,
        ticker: str,
        fiscal_year: int,
        fiscal_quarter: int,
        *,
        limit: int = 200,
        offset: int = 0,
    ) -> HttpResponse:
        """Fetch paginated speaker turns for one earnings-call transcript."""
        return self._get(
            f"/stocks/{urllib.parse.quote(str(ticker).strip(), safe=':')}/earnings-calls/{int(fiscal_year)}/{int(fiscal_quarter)}/speakers",
            {"limit": limit, "offset": offset},
            freshness_key="earnings_call_transcript",
        )

    def earnings_briefs(self, ticker: str, *, limit: int = 2) -> HttpResponse:
        """Fetch provider earnings-call briefs for recent calls."""
        return self._get(
            f"/stocks/{urllib.parse.quote(str(ticker).strip(), safe=':')}/earnings-briefs",
            {"limit": limit},
            freshness_key="earnings_briefs",
        )

    def ir_news(self, ticker: str, *, limit: int = 10) -> HttpResponse:
        """Fetch investor-relations news items."""
        return self._get(
            f"/stocks/{urllib.parse.quote(str(ticker).strip(), safe=':')}/ir-news",
            {"limit": limit},
            freshness_key="ir_news",
        )
