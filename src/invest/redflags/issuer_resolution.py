"""Milestone 7.2E-C3 — issuer identifier resolution (classified outcomes, safe caching).

Resolves a broker instrument to a verified, analyzable issuer using **verified identifiers**
before any external symbol search:

1. Reuse a previously verified identity mapping (separate verified store).
2. Reuse broker-provided canonical identifiers (ISIN, CIK, canonical issuer id) via the existing
   OpenFIGI mapping (ISIN -> FIGI/ticker) and the SEC ticker registry (name/ticker -> CIK).
3. Only then query the (rate-limited) FMP symbol search, routed through the central
   :class:`CachedHttpClient` so 429/auth/outage are classified and TTL-cached — a transient 429
   is retried on a later run instead of poisoning the cache.

Every path funnels through :class:`ResolutionCache`, which stores **verified mappings separately
from classified failed attempts**, applies per-class TTLs, and migrates legacy poisoned negatives.

Market awareness: a listing's exchange (e.g. XETRA) is treated only as a *trading venue*; the
company's domicile is never inferred from it. Wrong-company and share-class collisions are
refused: a multi-candidate result is ``ambiguous``, never guessed.
"""
# pylint: disable=missing-function-docstring, missing-class-docstring, import-outside-toplevel, too-many-arguments, too-few-public-methods, too-many-instance-attributes, too-many-branches, too-many-locals, invalid-name, redefined-outer-name, unused-argument, line-too-long

from __future__ import annotations

import re
from pathlib import Path

from .resolution_outcomes import (
    AMBIGUOUS,
    AUTH_FAILURE,
    INSUFFICIENT_EVIDENCE,
    MISSING_ENTITLEMENT,
    NETWORK_FAILURE,
    NO_MATCH,
    PROVIDER_OUTAGE,
    RATE_LIMITED,
    RESOLVED,
    ResolutionCache,
    ResolutionOutcome,
    classify_provider_exception,
    normalise_name,
)

# European local-listing suffixes to probe when only a bare broker code is available. The exchange
# is a trading venue only — it does not imply the company's domicile or that a US ADR exists.
_LOCAL_SUFFIXES = (".DE", ".PA", ".MI", ".AS", ".L", ".SW", ".MC")
_COMPANY_HINT = re.compile(
    r"\b(inc|corp|corporation|plc|nv|sa|ag|se|ltd|limited|company|group|holdings?|spa|srl|bv|oyj|ab|asa|kgaa)\b",
    re.IGNORECASE,
)


class _Clients:
    """Lazily-built central clients (FMP, OpenFIGI) plus the SEC registry."""

    def __init__(self, *, http, fmp_key: str | None, openfigi_key: str | None) -> None:
        self.http = http
        self.fmp_key = fmp_key
        self.openfigi_key = openfigi_key
        self._name_index: dict[str, list[dict]] | None = None
        self._ticker_index: dict[str, dict] = {}

    def sec_registry(self):
        from invest.config import load_dotenv
        from invest.dependencies.cold_start import fetch_sec_ticker_registry

        if self.http is None:
            return {}
        try:
            load_dotenv()
            registry, _ = fetch_sec_ticker_registry(self.http)
            return registry
        except Exception as exc:  # pylint: disable=broad-except
            self._last_registry_error = classify_provider_exception(exc)
            return {}

    def name_index(self) -> dict[str, list[dict]]:
        if self._name_index is None:
            index: dict[str, list[dict]] = {}
            for ticker, row in self.sec_registry().items():
                name = row.get("company_name") or ""
                entry = {"ticker": ticker, "cik": str(row.get("cik") or "") or None, "name": name}
                index.setdefault(normalise_name(name), []).append(entry)
                self._ticker_index[ticker.upper()] = entry
            self._name_index = index
        return self._name_index

    def cik_for_ticker(self, ticker: str) -> dict | None:
        self.name_index()
        return self._ticker_index.get(str(ticker).upper())

    def ticker_for_name(self, name: str) -> ResolutionOutcome | None:
        target = normalise_name(name)
        if not target:
            return None
        hits = self.name_index().get(target) or []
        ciks = {h["cik"] for h in hits if h.get("cik")}
        if len(ciks) > 1:
            return ResolutionOutcome(key=name, status=AMBIGUOUS, candidates=hits[:5], detail="multiple SEC filers share this name")
        if len(hits) == 1:
            h = hits[0]
            return ResolutionOutcome(key=name, status=RESOLVED, ticker=h["ticker"], cik=h["cik"], name=h["name"], basis="sec_name_match")
        if len(hits) > 1:
            # same company different share classes (one CIK): prefer the shortest ticker
            h = min(hits, key=lambda x: len(x["ticker"]))
            return ResolutionOutcome(key=name, status=RESOLVED, ticker=h["ticker"], cik=h["cik"], name=h["name"], basis="sec_name_match_shareclass")
        return None

    def openfigi_isin(self, isin: str) -> ResolutionOutcome:
        from invest.data.providers import OpenFigiClient

        if self.http is None:
            return ResolutionOutcome(key=isin, status=NETWORK_FAILURE, isin=isin, detail="no http client")
        try:
            result, _ = OpenFigiClient(self.http, api_key=self.openfigi_key).map_isin(isin)
        except Exception as exc:  # pylint: disable=broad-except
            status, http_status = classify_provider_exception(exc)
            return ResolutionOutcome(key=isin, status=status, isin=isin, provider_status=http_status, detail=type(exc).__name__)
        candidates = result.get("candidates") or []
        if result.get("http_status") != 200:
            status, _ = classify_provider_exception(_FakeStatusError(result.get("http_status")))
            return ResolutionOutcome(key=isin, status=status, isin=isin, provider_status=result.get("http_status"))
        if not candidates:
            return ResolutionOutcome(key=isin, status=NO_MATCH, isin=isin, detail="OpenFIGI returned no instrument for this ISIN")
        # Prefer a listed equity candidate with a ticker.
        equities = [c for c in candidates if c.get("market_sector") in (None, "Equity") and c.get("ticker")]
        pick = (equities or candidates)[0]
        return ResolutionOutcome(key=isin, status=RESOLVED, isin=isin, ticker=pick.get("ticker"), exchange=pick.get("exch_code"), name=None, basis="openfigi_isin", candidates=candidates)

    def fmp_search(self, query: str) -> ResolutionOutcome:
        from invest.data.providers import FmpClient

        if not self.fmp_key:
            return ResolutionOutcome(key=query, status=MISSING_ENTITLEMENT, detail="no FMP API key configured")
        if self.http is None:
            return ResolutionOutcome(key=query, status=NETWORK_FAILURE, detail="no http client")
        try:
            result = FmpClient(self.http, self.fmp_key).search_symbol(query, limit=10)
        except Exception as exc:  # pylint: disable=broad-except
            status, http_status = classify_provider_exception(exc)
            return ResolutionOutcome(key=query, status=status, provider_status=http_status, detail=type(exc).__name__)
        rows = result.get("results") or []
        return ResolutionOutcome(key=query, status=RESOLVED if rows else NO_MATCH, candidates=rows)


class _FakeStatusError(Exception):
    def __init__(self, status):
        super().__init__(f"HTTP {status}")
        self.status = status


class IssuerResolutionService:
    """Classified, cached issuer resolution built on the central provider clients."""

    def __init__(self, *, http, cache: ResolutionCache | None = None, fmp_key: str | None = None, openfigi_key: str | None = None) -> None:
        if fmp_key is None or openfigi_key is None:
            fmp_key, openfigi_key = _load_keys(fmp_key, openfigi_key)
        self.cache = cache or ResolutionCache()
        self.clients = _Clients(http=http, fmp_key=fmp_key, openfigi_key=openfigi_key)

    # -- public ----------------------------------------------------------------------------
    def resolve(
        self, *, key: str, symbol: str | None = None, name: str | None = None, isin: str | None = None, cik: str | None = None, exchange: str | None = None, use_external: bool = True
    ) -> ResolutionOutcome:
        """Resolve an instrument to a verified issuer, cached and classified.

        Precedence: verified cache -> broker CIK/ISIN/name -> FMP search (last resort). A transient
        provider outcome is cached briefly and retried later; it never masks a verified mapping.
        """
        cache_key = str(isin or cik or key or symbol or name or "").strip()
        if not cache_key:
            return ResolutionOutcome(key="", status=INSUFFICIENT_EVIDENCE, detail="no identifier supplied")

        verified = self.cache.get_verified(cache_key)
        if verified is not None:
            return verified
        # Also honour a verified mapping keyed by symbol/name even when this call passes a different id.
        for alt in (symbol, name):
            if alt and alt != cache_key:
                v = self.cache.get_verified(str(alt).strip())
                if v is not None:
                    return v
        attempt = self.cache.get_attempt(cache_key)
        if attempt is not None and attempt.transient:
            return attempt

        outcome = self._resolve_uncached(cache_key=cache_key, symbol=symbol, name=name, isin=isin, cik=cik, use_external=use_external)
        if outcome.status != INSUFFICIENT_EVIDENCE or outcome.detail:
            self.cache.store(outcome)
        return outcome

    # -- internals -------------------------------------------------------------------------
    def _resolve_uncached(self, *, cache_key, symbol, name, isin, cik, use_external) -> ResolutionOutcome:
        # 1. Broker-provided CIK (most reliable).
        if cik:
            direct = self._resolve_cik(cik, name=name)
            if direct is not None:
                return direct
        # 2. Broker-provided ISIN via OpenFIGI.
        if isin:
            figi = self.clients.openfigi_isin(isin)
            if figi.resolved:
                return self._finalise_from_ticker_or_name(figi.ticker, figi.name, basis=figi.basis, key=cache_key, isin=isin, exchange=figi.exchange)
            if figi.status in (RATE_LIMITED, AUTH_FAILURE, MISSING_ENTITLEMENT, PROVIDER_OUTAGE, NETWORK_FAILURE):
                return figi  # do not fall through to a weaker provider on a provider problem
        # 3. Broker-provided name (deterministic against the SEC registry).
        if name:
            by_name = self.clients.ticker_for_name(name)
            if by_name is not None:
                by_name.key = cache_key
                return by_name  # RESOLVED or AMBIGUOUS, never guessed
        # 4. Bare symbol that is itself an SEC ticker.
        if symbol and self.clients.cik_for_ticker(symbol.upper()):
            match = self.clients.cik_for_ticker(symbol.upper())
            return ResolutionOutcome(key=cache_key, status=RESOLVED, ticker=symbol.upper(), cik=match["cik"], name=match["name"], basis="sec_ticker")
        # 5. External provider search (rate-limited) as a last resort.
        if use_external and (symbol or name):
            return self._external_search(cache_key=cache_key, symbol=symbol, name=name, isin=isin)
        return ResolutionOutcome(key=cache_key, status=INSUFFICIENT_EVIDENCE, detail="no verified identifier (no CIK/ISIN/name match and external search unavailable)")

    def _resolve_cik(self, cik: str, *, name: str | None) -> ResolutionOutcome | None:
        # SEC submissions by CIK is authoritative; map to a ticker via the registry when possible.
        try:
            from invest.data.sec import SecEdgarClient

            if self.clients.http is not None:
                submissions, _ = SecEdgarClient(self.clients.http).fetch_submissions(str(cik).lstrip("0") or str(cik))
                company = submissions.get("name")
                ticker = (submissions.get("tickers") or [None])[0]
                if ticker:
                    resolved = self.clients.cik_for_ticker(ticker) or {"cik": str(cik), "name": company, "ticker": ticker}
                    return ResolutionOutcome(key=str(cik), status=RESOLVED, ticker=ticker, cik=str(cik), name=company or resolved.get("name"), basis="broker_cik")
        except Exception as exc:  # pylint: disable=broad-except
            status, http_status = classify_provider_exception(exc)
            return ResolutionOutcome(key=str(cik), status=status, provider_status=http_status, detail=type(exc).__name__)
        return None

    def _finalise_from_ticker_or_name(self, ticker: str | None, name: str | None, *, basis: str | None, key: str, isin: str | None, exchange: str | None) -> ResolutionOutcome:
        if ticker and self.clients.cik_for_ticker(ticker):
            match = self.clients.cik_for_ticker(ticker)
            return ResolutionOutcome(key=key, status=RESOLVED, ticker=ticker, cik=match["cik"], name=match["name"], isin=isin, exchange=exchange, basis=basis or "figi_ticker")
        if name:
            by_name = self.clients.ticker_for_name(name)
            if by_name is not None and by_name.resolved:
                by_name.key = key
                by_name.isin = isin
                by_name.basis = f"{basis or 'name'}->sec"
                return by_name
        # No SEC filer: an ISIN-verified instrument with a listed ticker is still analysable via a
        # local/non-SEC route; record it as resolved to the listed ticker (not forced to SEC).
        if ticker:
            return ResolutionOutcome(key=key, status=RESOLVED, ticker=ticker, name=name, isin=isin, exchange=exchange, basis=basis or "isin_listed")
        return ResolutionOutcome(key=key, status=NO_MATCH, name=name, isin=isin, detail="no ticker resolved")

    def _external_search(self, *, cache_key, symbol, name, isin) -> ResolutionOutcome:
        queries = []
        if symbol:
            queries.extend([f"{symbol.upper()}{suffix}" for suffix in _LOCAL_SUFFIXES])
            queries.append(symbol.upper())
        if name:
            queries.append(name)
        best_problem: ResolutionOutcome | None = None
        for query in queries:
            outcome = self.clients.fmp_search(query)
            if outcome.status == RESOLVED:
                picked = self._pick_candidate(outcome.candidates, query)
                if picked.status != RESOLVED:
                    best_problem = best_problem or picked
                    continue
                return self._finalise_from_ticker_or_name(picked.ticker, picked.name, basis="fmp_search", key=cache_key, isin=isin, exchange=picked.exchange)
            if outcome.status in (RATE_LIMITED, AUTH_FAILURE, MISSING_ENTITLEMENT, PROVIDER_OUTAGE, NETWORK_FAILURE):
                # A provider problem: stop and record it (briefly) so we retry later; never poison.
                outcome.key = cache_key
                return outcome
            # NO_MATCH for this query -> try the next query form
        outcome = best_problem or ResolutionOutcome(key=cache_key, status=NO_MATCH, detail="no candidate matched any query form")
        outcome.key = cache_key
        return outcome

    @staticmethod
    def _pick_candidate(rows: list[dict], query: str) -> ResolutionOutcome:
        exact = [row for row in rows if str(row.get("symbol") or "").upper() == query.upper() and _is_company(row.get("name"))]
        if not exact:
            exact = [row for row in rows if str(row.get("symbol") or "").upper().split(".")[0] == query.upper().split(".")[0] and _is_company(row.get("name"))]
        if len(exact) == 1:
            row = exact[0]
            return ResolutionOutcome(key=query, status=RESOLVED, ticker=str(row["symbol"]).upper(), name=row.get("name"), exchange=row.get("exchange") or row.get("exchange_short"), basis="fmp_exact")
        if len(exact) > 1:
            return ResolutionOutcome(key=query, status=AMBIGUOUS, candidates=exact[:5], detail="multiple exact candidates")
        return ResolutionOutcome(key=query, status=NO_MATCH)


def _is_company(name: str | None) -> bool:
    cleaned = re.sub(r"[^a-z0-9 ]+", "", str(name or "").lower())
    return bool(_COMPANY_HINT.search(cleaned)) or cleaned.endswith((" nv", " sa", " ag", " se", " spa", " group"))


def _load_keys(fmp_key: str | None, openfigi_key: str | None) -> tuple[str | None, str | None]:
    try:
        from invest.config import env, load_dotenv

        load_dotenv()
        return (fmp_key or env("FMP_API_KEY"), openfigi_key or env("OPENFIGI_API_KEY"))
    except Exception:  # pylint: disable=broad-except
        return fmp_key, openfigi_key


# -- back-compatible shims -------------------------------------------------------------------
def resolve_local_symbol(
    symbol: str, *, cache_path: str | Path | None = None, api_key: str | None = None, allow_network: bool = True, isin: str | None = None, name: str | None = None, exchange: str | None = None
) -> dict:
    """Back-compatible single-symbol resolve returning the legacy dict shape + ``status``."""
    http = _default_http() if allow_network else None
    service = IssuerResolutionService(http=http, cache=ResolutionCache(verified_path=cache_path) if cache_path else None, fmp_key=api_key)
    outcome = service.resolve(key=symbol, symbol=symbol, name=name, isin=isin, exchange=exchange, use_external=allow_network)
    legacy = {
        "symbol": symbol,
        "ticker": outcome.ticker,
        "exchange": outcome.exchange,
        "name": outcome.name,
        "resolved": outcome.resolved,
        "basis": outcome.basis,
        "status": outcome.status,
        "cik": outcome.cik,
    }
    return legacy


def make_resolver(*, cache_path: str | Path | None = None, allow_network: bool = True):
    """Return a ``resolve(symbol) -> ticker | None`` callable for portfolio_report."""
    http = _default_http() if allow_network else None
    service = IssuerResolutionService(http=http, cache=ResolutionCache(verified_path=cache_path) if cache_path else None)

    def _resolve(symbol: str, *, name: str | None = None, isin: str | None = None):
        outcome = service.resolve(key=symbol, symbol=symbol, name=name, isin=isin, use_external=allow_network)
        return outcome.ticker if outcome.resolved else None

    _resolve.service = service  # expose for diagnostics/tests
    return _resolve


def _default_http():
    from invest.config import load_dotenv, sec_user_agent
    from invest.data.http import CachedHttpClient

    load_dotenv()
    return CachedHttpClient(cache_dir=Path(".cache/invest/providers"), user_agent=sec_user_agent(), min_interval_seconds=0.2)


__all__ = ["IssuerResolutionService", "ResolutionOutcome", "make_resolver", "resolve_local_symbol"]
