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
import time
from pathlib import Path

from .resolution_outcomes import (
    _STOP_TOKENS,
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

#: Gentle spacing between successive Finnhub queries in one resolution (free tier is 60/min; bulk
#: portfolio resolutions stay well under that while still resolving quickly).
FINNHUB_PACING_SECONDS = 1.4
#: One backoff before re-trying a 429 (free tier allows ~60/min).
FINNHUB_RETRY_BACKOFF_SECONDS = 3.0

#: ISO 10383 MIC codes for the venues this portfolio actually carries. Used to *label* a venue
#: precisely; a wrong/unknown venue is recorded as unverified rather than guessed.
VENUE_MICS = {
    "IBIS": "XETR",
    "IBIS2": "XETR",
    "XETRA": "XETR",
    "FWB": "XFRA",
    "FWB2": "XFRA",
    "FRANKFURT": "XFRA",
    "GETTEX": "XGAT",
    "GETTEX2": "XGAT",
    "MUNICH": "XMUN",
    "MU": "XMUN",
    "STUTTGART": "XSTU",
    "SBF": "XPAR",
    "PARIS": "XPAR",
    "PA": "XPAR",
    "AEB": "XAMS",
    "AS": "XAMS",
    "AMSTERDAM": "XAMS",
    "BVME": "XMIL",
    "MI": "XMIL",
    "MILAN": "XMIL",
    "LSE": "XLON",
    "L": "XLON",
    "LONDON": "XLON",
    "SIX": "XSWX",
    "SW": "XSWX",
    "EBS": "XSWX",
    "VIE": "XWBO",
    "VI": "XWBO",
    "OSL": "XOSL",
    "STO": "XSTO",
    "CPH": "XCSE",
    "HEL": "XHEL",
    "TSE": "XTKS",
    "T": "XTKS",
    "TOKYO": "XTKS",
    "JPX": "XTKS",
    "KRX": "XKRX",
    "KS": "XKRX",
    "KOSPI": "XKRX",
    "KOSDAQ": "XKOS",
    "KQ": "XKOS",
    "HKEX": "XHKG",
    "HK": "XHKG",
    "HONG KONG": "XHKG",
    "TWSE": "XTAI",
    "TW": "XTAI",
    "TAIPEI": "XTAI",
    "TPEX": "XTAI",
    "NYSE": "XNYS",
    "NASDAQ": "XNAS",
    "US": "XNAS",
    "TSX": "XTSE",
    "TO": "XTSE",
    "ASX": "XASX",
    "AX": "XASX",
    "NSE": "XNSE",
    "BSE": "XBOM",
    "GR": "XETR",
    "IM": "XMIL",
    "LN": "XLON",
}

#: Suffix → (country-hint, venue label, venue MIC). The suffix is a *trading venue* hint only.
_SUFFIX_VENUES = {
    ".DE": ("DE", "XETRA", "XETR"),
    ".F": ("DE", "Frankfurt", "XFRA"),
    ".SG": ("DE", "Stuttgart", "XSTU"),
    ".MU": ("DE", "Munich", "XMUN"),
    ".DU": ("DE", "Dusseldorf", "XDUS"),
    ".PA": ("FR", "Euronext Paris", "XPAR"),
    ".AS": ("NL", "Euronext Amsterdam", "XAMS"),
    ".BR": ("BE", "Euronext Brussels", "XBRU"),
    ".MI": ("IT", "Borsa Italiana", "XMIL"),
    ".L": ("GB", "London Stock Exchange", "XLON"),
    ".SW": ("CH", "SIX Swiss", "XSWX"),
    ".MC": ("ES", "BME Madrid", "XMAD"),
    ".ST": ("SE", "Nasdaq Stockholm", "XSTO"),
    ".HE": ("FI", "Nasdaq Helsinki", "XHEL"),
    ".OL": ("NO", "Oslo Bors", "XOSL"),
    ".CO": ("DK", "Nasdaq Copenhagen", "XCSE"),
    ".T": ("JP", "Tokyo Stock Exchange", "XTKS"),
    ".KS": ("KR", "KRX KOSPI", "XKRX"),
    ".KQ": ("KR", "KRX KOSDAQ", "XKOS"),
    ".HK": ("HK", "Hong Kong Exchange", "XHKG"),
    ".TW": ("TW", "Taiwan Stock Exchange", "XTAI"),
    ".TO": ("CA", "Toronto Stock Exchange", "XTSE"),
    ".AX": ("AU", "Australian Securities Exchange", "XASX"),
    ".NS": ("IN", "National Stock Exchange", "XNSE"),
    ".BO": ("IN", "BSE India", "XBOM"),
}

#: ISIN country prefix (first two letters) that is a *strong* domicile signal for US instruments.
_US_ISIN_PREFIX = "US"


def normalise_venue_to_mic(venue: str | None) -> str | None:
    """Return the MIC for a broker venue label, or ``None`` when it cannot be verified."""
    return VENUE_MICS.get(str(venue or "").strip().upper())


def venue_from_suffix(symbol: str | None) -> dict | None:
    """Return ``{country, venue, mic, suffix}`` for a dotted symbol suffix, else ``None``."""
    raw = str(symbol or "")
    if "." not in raw:
        return None
    suffix = "." + raw.rsplit(".", 1)[1].upper()
    info = _SUFFIX_VENUES.get(suffix)
    if info is None:
        return None
    country, venue, mic = info
    return {"country": country, "venue": venue, "mic": mic, "suffix": suffix}


def _brave_company_name(name: str | None) -> bool:
    return bool(_COMPANY_HINT.search(name or ""))


_COMPANY_HINT = re.compile(
    r"\b(inc|corp|corporation|plc|nv|sa|ag|se|ltd|limited|company|group|holdings?|spa|srl|bv|oyj|ab|asa|kgaa)\b",
    re.IGNORECASE,
)


class _Clients:
    """Lazily-built central clients (FMP, Finnhub, OpenFIGI) plus the SEC registry."""

    def __init__(self, *, http, fmp_key: str | None, openfigi_key: str | None, finnhub_key: str | None = None) -> None:
        self.http = http
        self.fmp_key = fmp_key
        self.openfigi_key = openfigi_key
        self.finnhub_key = finnhub_key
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

    def fuzzy_name_match(self, raw_name: str | None, *, min_overlap: float = 0.6) -> ResolutionOutcome | None:
        """Best SEC registry match for a possibly-truncated provider name (token-overlap rank).

        Finnhub descriptions are truncated (``ALPHABET INC-CL C`` stops before ``Inc``), so exact
        normalised matching misses them. Distinctive tokens (``ALPHABET``, ``TAIWAN``, ``BERKSHIRE``)
        must overlap; common suffixes/class tokens are ignored. Two different CIKs at the same top
        score are ``ambiguous`` — never guessed.

        A provider name that describes a *fund/ETF/ETC/note* (``... UCITS ETF``, ``... ETF``) is
        never fuzzy-matched to a fund manager's operating company: ``SPDR S&P 500 UCITS ETF`` must
        not resolve to ``SPDR S&P 500 ETF TRUST`` as if it were the same issuer, and a fund wrapper
        must never resolve to a *company* that merely shares a token.
        """
        if _is_fund_like_name(raw_name):
            return None
        index = self.name_index()
        if not index:
            return None
        tokens = _distinctive_tokens(raw_name)
        if not tokens:
            return None
        best: list[tuple[float, list[dict]]] = []
        for norm, entries in index.items():
            cand_tokens = set(norm.split())
            # Registry names were normalised with the same stop-token filter, which can drop a short
            # brand ("Nu Holdings Ltd." -> "holdings"). Add each entry's raw first token + distinctive
            # tokens so a two-letter brand still overlaps.
            for entry in entries:
                cand_tokens |= _distinctive_tokens(entry.get("name"))
            if not tokens & cand_tokens:
                continue
            overlap = len(tokens & cand_tokens) / len(tokens)
            if overlap < min_overlap:
                continue
            best.append((overlap, entries))
        if not best:
            return None
        top = max(score for score, _ in best)
        top_entries = [entry for score, entries in best if score == top for entry in entries]
        ciks = {entry["cik"] for entry in top_entries if entry.get("cik")}
        if len(ciks) > 1:
            # Tie-break only on an *exact* brand match (ticker equals the distinctive token, e.g.
            # NU -> "Nu Holdings" with ticker NU). Merge same-CIK share classes first.
            brand = sorted(tokens & {t.lower() for e in top_entries for t in [e.get("ticker") or ""]})
            exact = [e for e in top_entries if (e.get("ticker") or "").lower() in tokens]
            exact_ciks = {e["cik"] for e in exact if e.get("cik")}
            if len(exact_ciks) == 1:
                top_entries = exact
                ciks = exact_ciks
            if len(ciks) > 1:
                # Prefix preference: a registry name whose normalised form *starts with* the query
                # ("hermes international sca" ~ "hermes international") beats a name where the
                # token is only a trailing word ("federated hermes").
                query_norm = " ".join(_distinctive_tokens(raw_name))
                prefixed = [e for e in top_entries if normalise_name(e.get("name")).startswith(query_norm) and query_norm]
                prefix_ciks = {e["cik"] for e in prefixed if e.get("cik")}
                if len(prefix_ciks) == 1:
                    top_entries = prefixed
                    ciks = prefix_ciks
            if len(ciks) > 1:
                return ResolutionOutcome(
                    key=raw_name or "",
                    status=AMBIGUOUS,
                    candidates=top_entries[:5],
                    detail="multiple SEC filers share these name tokens",
                    evidence=[{"tie_break": "ambiguous", "candidates": [e.get("ticker") for e in top_entries], "brand": brand}],
                )
        entry = min(top_entries, key=lambda e: len(e["ticker"]))
        # Guard: a short/ambiguous token overlap (e.g. only "leonardo") is not enough to equate two
        # issuers — require strong overlap or multiple distinctive tokens in common.
        cand_tokens = set(normalise_name(entry["name"]).split())
        cand_tokens |= _distinctive_tokens(entry["name"])
        shared = tokens & cand_tokens
        if len(shared) < 2 and (overlap < 0.85 or len(shared) / max(1, len(cand_tokens)) < 0.6):
            return None
        return ResolutionOutcome(key=raw_name or "", status=RESOLVED, ticker=entry["ticker"], cik=entry["cik"], name=entry["name"], basis="sec_fuzzy_name")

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

    def finnhub_search(self, query: str) -> ResolutionOutcome:
        """Global Finnhub symbol search (free, any venue). Primary free identifier for EU/Asia."""
        from invest.data.providers import FinnhubClient

        if not self.finnhub_key:
            return ResolutionOutcome(key=query, status=MISSING_ENTITLEMENT, detail="no Finnhub API key configured")
        if self.http is None:
            return ResolutionOutcome(key=query, status=NETWORK_FAILURE, detail="no http client")
        try:
            result = FinnhubClient(self.http, self.finnhub_key).search(query, limit=15)
        except Exception as exc:  # pylint: disable=broad-except
            status, http_status = classify_provider_exception(exc)
            return ResolutionOutcome(key=query, status=status, provider_status=http_status, detail=type(exc).__name__)
        rows = result.get("items") or []
        return ResolutionOutcome(key=query, status=RESOLVED if rows else NO_MATCH, candidates=rows)

    def openfigi_id(self, id_type: str, value: str) -> ResolutionOutcome:
        """Map a verified identifier (ISIN/FIGI/WKN/CUSIP/ticker) via OpenFIGI."""
        from invest.data.providers import OpenFigiClient

        if self.http is None:
            return ResolutionOutcome(key=value, status=NETWORK_FAILURE, detail="no http client")
        try:
            result, _ = OpenFigiClient(self.http, api_key=self.openfigi_key).map_id(id_type, value)
        except Exception as exc:  # pylint: disable=broad-except
            status, http_status = classify_provider_exception(exc)
            return ResolutionOutcome(key=value, status=status, provider_status=http_status, detail=type(exc).__name__)
        if result.get("http_status") != 200:
            status, _ = classify_provider_exception(_FakeStatusError(result.get("http_status")))
            return ResolutionOutcome(key=value, status=status, provider_status=result.get("http_status"))
        candidates = result.get("candidates") or []
        if not candidates:
            return ResolutionOutcome(key=value, status=NO_MATCH, detail=f"OpenFIGI returned no instrument for {id_type}={value}")
        return ResolutionOutcome(key=value, status=RESOLVED, candidates=candidates, basis=f"openfigi_{id_type}")


class _FakeStatusError(Exception):
    def __init__(self, status):
        super().__init__(f"HTTP {status}")
        self.status = status


class IssuerResolutionService:
    """Classified, cached issuer resolution built on the central provider clients.

    Resolution precedence (deterministic before AI, free before paid):

    1. verified cache (separate store);
    2. broker-provided CIK → SEC submissions (authoritative);
    3. broker-provided ISIN → OpenFIGI (verified ISIN only);
    4. broker-provided name → SEC registry exact match;
    5. bare symbol that is itself an SEC ticker;
    6. verified WKN/FIGI → OpenFIGI (never a trading symbol — the WKN slot is format-verified);
    7. **Finnhub global search** (free, any venue) — the primary identifier for German exchange
       trading symbols and EU/Asia listings, whose returned symbol is then matched to the SEC
       registry by underlying name;
    8. FMP symbol search (rate-limited, last resort, only when provisioned).

    The free SEC + Finnhub path resolves the overwhelming majority of US/ADR issuers without FMP.
    """

    def __init__(self, *, http, cache: ResolutionCache | None = None, fmp_key: str | None = None, openfigi_key: str | None = None, finnhub_key: str | None = None) -> None:
        if fmp_key is None or openfigi_key is None or finnhub_key is None:
            fmp_key, openfigi_key, finnhub_key = _load_keys(fmp_key, openfigi_key, finnhub_key)
        self.cache = cache or ResolutionCache()
        self.clients = _Clients(http=http, fmp_key=fmp_key, openfigi_key=openfigi_key, finnhub_key=finnhub_key)

    # -- public ----------------------------------------------------------------------------
    def resolve(
        self,
        *,
        key: str,
        symbol: str | None = None,
        name: str | None = None,
        isin: str | None = None,
        cik: str | None = None,
        exchange: str | None = None,
        wkn: str | None = None,
        figi: str | None = None,
        share_class: str | None = None,
        use_external: bool = True,
    ) -> ResolutionOutcome:
        """Resolve an instrument to a verified issuer, cached and classified.

        Precedence: verified cache -> broker CIK/ISIN/name -> SEC ticker -> verified WKN/FIGI ->
        Finnhub global search -> FMP search (last resort). A transient provider outcome is cached
        briefly and retried later; it never masks a verified mapping.
        """
        cache_key = str(isin or cik or wkn or figi or key or symbol or name or "").strip()
        if not cache_key:
            return ResolutionOutcome(key="", status=INSUFFICIENT_EVIDENCE, detail="no identifier supplied")

        verified = self.cache.get_verified(cache_key)
        if verified is not None:
            return verified
        # Also honour a verified mapping keyed by isin/symbol/name even when this call passes a
        # different id, so a WKN-keyed and a symbol-keyed lookup converge on one verified mapping.
        for alt in (isin, symbol, name):
            if alt and str(alt).strip() and str(alt).strip() != cache_key:
                v = self.cache.get_verified(str(alt).strip())
                if v is not None:
                    return v
        attempt = self.cache.get_attempt(cache_key)
        if attempt is not None and attempt.transient:
            return attempt

        outcome = self._resolve_uncached(cache_key=cache_key, symbol=symbol, name=name, isin=isin, cik=cik, exchange=exchange, wkn=wkn, figi=figi, share_class=share_class, use_external=use_external)
        if outcome.status != INSUFFICIENT_EVIDENCE or outcome.detail:
            self.cache.store(outcome)
        return outcome

    # -- internals -------------------------------------------------------------------------
    def _resolve_uncached(self, *, cache_key, symbol, name, isin, cik, exchange, wkn, figi, share_class, use_external) -> ResolutionOutcome:  # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-branches,unused-argument
        evidence: list[dict] = []

        # 0. Format the verified broker identifiers once; a trading symbol is never a WKN.
        from .identifiers import HIGH, InstrumentIdentifiers, verify_figi, verify_isin, verify_wkn

        verified_isin = verify_isin(isin) if isin else {"valid": False, "normalised": None}
        verified_figi = verify_figi(figi) if figi else {"valid": False, "normalised": None}
        verified_wkn = verify_wkn(wkn) if wkn else {"valid": False, "normalised": None}

        def _typed(**kwargs) -> dict:
            record = InstrumentIdentifiers()
            for kind, value in kwargs.items():
                if value:
                    record.set(kind, value, source="resolution", confidence=HIGH)
            return record

        # 1. Broker-provided CIK (most reliable).
        if cik:
            direct = self._resolve_cik(cik, name=name)
            if direct is not None and direct.resolved:
                evidence.append({"source": "broker_cik", "match": "cik", "ticker": direct.ticker})
                return _with_evidence(
                    direct,
                    evidence,
                    typed=_typed(cik=direct.cik, ticker=direct.ticker, issuer=direct.name, isin=verified_isin["normalised"], wkn=None if not verified_wkn["valid"] else verified_wkn["normalised"]),
                )
        # 2. Verified broker ISIN via OpenFIGI.
        if verified_isin["valid"]:
            figi_out = self.clients.openfigi_id("isin", verified_isin["normalised"])
            if figi_out.resolved:
                equity = _pick_openfigi_equity(figi_out.candidates)
                evidence.append({"source": "openfigi_isin", "match": "isin", "ticker": equity.get("ticker"), "exchange": equity.get("exch_code")})
                return self._finalise_openfigi(
                    equity, basis="openfigi_isin", key=cache_key, isin=verified_isin["normalised"], exchange=equity.get("exch_code"), evidence=evidence, typed=_typed(isin=verified_isin["normalised"])
                )
            if figi_out.status in (RATE_LIMITED, AUTH_FAILURE, MISSING_ENTITLEMENT, PROVIDER_OUTAGE, NETWORK_FAILURE):
                figi_out.key = cache_key
                return _with_evidence(figi_out, evidence)
        # 3. Broker-provided name (deterministic against the SEC registry).
        if name:
            by_name = self.clients.ticker_for_name(name)
            if by_name is not None:
                by_name.key = cache_key
                by_name.isin = verified_isin["normalised"]
                evidence.append({"source": "sec_name_index", "match": by_name.basis, "ticker": by_name.ticker})
                return _with_evidence(by_name, evidence, typed=_typed(isin=verified_isin["normalised"], cik=by_name.cik, ticker=by_name.ticker, issuer=by_name.name))
        # 4. Bare symbol that is itself an SEC ticker (US listings).
        if symbol and self.clients.cik_for_ticker(symbol.upper()):
            match = self.clients.cik_for_ticker(symbol.upper())
            evidence.append({"source": "sec_ticker", "match": symbol.upper(), "ticker": match["ticker"]})
            outcome = ResolutionOutcome(key=cache_key, status=RESOLVED, ticker=symbol.upper(), cik=match["cik"], name=match["name"], isin=verified_isin["normalised"], basis="sec_ticker")
            return _with_evidence(outcome, evidence, typed=_typed(isin=verified_isin["normalised"], symbol=symbol.upper(), cik=match["cik"], ticker=symbol.upper(), issuer=match["name"]))
        # 5. Verified WKN via OpenFIGI (ID_WERTPAPIER). A trading symbol can never reach here.
        if verified_wkn["valid"]:
            wkn_out = self.clients.openfigi_id("wkn", verified_wkn["normalised"])
            if wkn_out.resolved:
                equity = _pick_openfigi_equity(wkn_out.candidates)
                evidence.append({"source": "openfigi_wkn", "match": verified_wkn["normalised"], "ticker": equity.get("ticker")})
                return self._finalise_openfigi(
                    equity,
                    basis="openfigi_wkn",
                    key=cache_key,
                    isin=verified_isin["normalised"],
                    exchange=equity.get("exch_code"),
                    evidence=evidence,
                    typed=_typed(wkn=verified_wkn["normalised"], isin=verified_isin["normalised"]),
                )
            if wkn_out.status in (RATE_LIMITED, AUTH_FAILURE, MISSING_ENTITLEMENT, PROVIDER_OUTAGE, NETWORK_FAILURE):
                wkn_out.key = cache_key
                return _with_evidence(wkn_out, evidence)
        # 6. Verified FIGI via OpenFIGI.
        if verified_figi["valid"]:
            figi_out = self.clients.openfigi_id("figi", verified_figi["normalised"])
            if figi_out.resolved:
                equity = _pick_openfigi_equity(figi_out.candidates)
                evidence.append({"source": "openfigi_figi", "match": verified_figi["normalised"], "ticker": equity.get("ticker")})
                return self._finalise_openfigi(
                    equity, basis="openfigi_figi", key=cache_key, isin=verified_isin["normalised"], exchange=equity.get("exch_code"), evidence=evidence, typed=_typed(figi=verified_figi["normalised"])
                )
        # 7. Finnhub global search (free) — the primary identifier for EU/Asia exchange symbols,
        #    then matched to the SEC registry by underlying issuer name.
        if use_external and (symbol or name):
            finnhub_outcome = self._finnhub_chain(cache_key=cache_key, symbol=symbol, name=name, exchange=exchange, isin=verified_isin["normalised"], evidence=evidence)
            if finnhub_outcome is not None:
                return finnhub_outcome
        # 8. FMP search (rate-limited, last resort).
        if use_external and self.clients.fmp_key and (symbol or name):
            return self._external_search(cache_key=cache_key, symbol=symbol, name=name, isin=verified_isin["normalised"], evidence=evidence)
        return ResolutionOutcome(key=cache_key, status=INSUFFICIENT_EVIDENCE, detail="no verified identifier (no CIK/ISIN/name match and external search unavailable)", evidence=evidence)

    def _finnhub_chain(self, *, cache_key, symbol, name, exchange, isin, evidence) -> ResolutionOutcome | None:  # pylint: disable=too-many-arguments,too-many-positional-arguments
        """Resolve via Finnhub global search, then bounce the match onto the SEC registry.

        Returns ``None`` when Finnhub yields neither a resolution nor a provider problem, so the
        caller can fall through to FMP. A provider problem (429/entitlement/outage) is returned so
        it is cached briefly and retried, and never poisons the verified store.
        """
        queries: list[str] = []
        sym = str(symbol or "").upper()
        if sym:
            queries.append(sym)
        # Add the issuer name only when it is genuinely different and descriptive (not a bare code):
        # repeating the symbol as a "name" doubles requests and trips the free-tier limit for no gain.
        nm = str(name or "").strip()
        if nm and nm.upper() != sym and not re.fullmatch(r"[A-Z0-9.]{2,8}", nm):
            # Trim a trailing legal suffix that pushes Finnhub's "q too long" limit and adds nothing.
            nm = re.sub(r"\s+(INC|CORP|PLC|LTD|AG|SE|NV|SA|SPA|GROUP|HOLDINGS|COMPANY)\.?$", "", nm, flags=re.IGNORECASE)
            if nm and nm.upper() != sym:
                queries.append(nm[:40])
                # Initials variant: "WP CAREY" -> "W. P. CAREY" (Finnhub indexes the dotted form).
                dotted = re.sub(r"\b([A-Z])([A-Z])\b", r"\1. \2.", nm)
                if dotted != nm and dotted.upper() != sym.upper():
                    queries.append(dotted[:40])
        provider_problem = None
        for index, query in enumerate(queries):
            if index:
                time.sleep(FINNHUB_PACING_SECONDS)
            outcome = self.clients.finnhub_search(query)
            if outcome.status == RATE_LIMITED:
                # One bounded backoff-retry so a brief 60/min burst does not lose a whole issuer.
                time.sleep(FINNHUB_RETRY_BACKOFF_SECONDS)
                outcome = self.clients.finnhub_search(query)
            if outcome.status in (RATE_LIMITED, AUTH_FAILURE, MISSING_ENTITLEMENT, PROVIDER_OUTAGE, NETWORK_FAILURE):
                # Finnhub is one source in a chain: a provider problem here does not end resolution —
                # remember it and let the FMP last resort try. Only when FMP also fails is the
                # problem surfaced (the cache stores it briefly and a later run retries).
                provider_problem = outcome
                continue
            if outcome.status != RESOLVED:
                continue
            picked = _pick_finnhub_candidate(outcome.candidates, query, exchange=exchange, name=name)
            if picked is None:
                continue
            item = picked["item"]
            listing_symbol = str(item.get("symbol") or "")
            description = item.get("description")
            item_type = str(item.get("type") or "")
            suffix_info = venue_from_suffix(listing_symbol)
            is_us_listing = "." not in listing_symbol
            evidence.append({"source": "finnhub_search", "query": query, "match": listing_symbol, "description": description, "venue": suffix_info})
            # Map the exchange symbol onto the SEC registry (10-K/20-F reachability). US listings are
            # tried directly by ticker; truncated descriptions use a fuzzy token-overlap match. A
            # fund/ETF description is never matched to an operating-company SEC filer.
            sec = None
            if not _is_fund_like_name(description) and is_us_listing and self.clients.cik_for_ticker(listing_symbol.upper()):
                match = self.clients.cik_for_ticker(listing_symbol.upper())
                sec = ResolutionOutcome(key=cache_key, status=RESOLVED, ticker=match["ticker"], cik=match["cik"], name=match["name"], basis="sec_ticker")
            if sec is None and not _is_fund_like_name(description):
                sec = self.clients.ticker_for_name(description) if description else None
            if (sec is None or not sec.resolved) and not _is_fund_like_name(description):
                fuzzy = self.clients.fuzzy_name_match(description) if description else None
                if fuzzy is not None:
                    sec = fuzzy
            if sec is not None and sec.resolved:
                sec.key = cache_key
                sec.isin = isin
                sec.exchange = (suffix_info or {}).get("venue") or sec.exchange
                sec.basis = f"finnhub_search->{sec.basis}"
                sec.detail = f"Finnhub {listing_symbol} ({description}) matched SEC issuer {sec.ticker}"
                # ADR identity: Finnhub type ADR, or a US listing with a German-listing wrapper.
                adr = item_type.upper() == "ADR"
                typed = _typed_finnhub(
                    isin=isin,
                    symbol=listing_symbol,
                    ticker=sec.ticker,
                    cik=sec.cik,
                    issuer=sec.name or description,
                    venue=(suffix_info or {}).get("venue"),
                    mic=(suffix_info or {}).get("mic"),
                    adr=adr,
                )
                return _with_evidence(sec, evidence, typed=typed)
            if sec is not None and sec.status == AMBIGUOUS:
                sec.key = cache_key
                return _with_evidence(sec, evidence)
            # No SEC filer: a non-SEC listing (a local EU/Asia company or a fund). Record it as
            # resolved to the listing so a jurisdiction-specific statement route can pick it up. This
            # stays ``listed_non_sec`` (NOT SEC-reachable) unless the fuzzy name match later succeeds.
            typed = _typed_finnhub(isin=isin, symbol=listing_symbol, issuer=description, venue=(suffix_info or {}).get("venue"), mic=(suffix_info or {}).get("mic"))
            return ResolutionOutcome(
                key=cache_key,
                status=RESOLVED,
                ticker=listing_symbol,
                name=description,
                isin=isin,
                exchange=(suffix_info or {}).get("venue") or exchange,
                basis="finnhub_fund_listed" if _is_fund_like_name(description) else "finnhub_listed_non_sec",
                detail=(
                    f"Finnhub {listing_symbol} ({description}); fund/ETF — look-through route"
                    if _is_fund_like_name(description)
                    else f"Finnhub {listing_symbol} ({description}); no SEC registration — local filing route required"
                ),
                evidence=list(evidence),
                identifiers=_identifiers_dict(typed),
            )
        if provider_problem is not None and not self.clients.fmp_key:
            # No other source to try: surface the provider problem (cached briefly, retried later).
            provider_problem.key = cache_key
            return _with_evidence(provider_problem, evidence)
        return None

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

    def _finalise_openfigi(self, candidate: dict, *, basis: str, key: str, isin: str | None, exchange: str | None, evidence: list, typed) -> ResolutionOutcome:
        ticker = candidate.get("ticker")
        name = candidate.get("name")
        exch = candidate.get("exch_code") or exchange
        if ticker and self.clients.cik_for_ticker(str(ticker).upper()):
            match = self.clients.cik_for_ticker(str(ticker).upper())
            typed.set("cik", match["cik"])
            typed.set("ticker", str(ticker).upper())
            if name:
                typed.set("issuer", name)
            return ResolutionOutcome(
                key=key,
                status=RESOLVED,
                ticker=str(ticker).upper(),
                cik=match["cik"],
                name=match["name"],
                isin=isin,
                exchange=exch,
                basis=basis,
                evidence=list(evidence),
                identifiers=_identifiers_dict(typed),
            )
        if name:
            by_name = self.clients.ticker_for_name(name)
            if by_name is not None and by_name.resolved:
                by_name.key = key
                by_name.isin = isin
                by_name.exchange = exch
                by_name.basis = f"{basis}->{by_name.basis}"
                typed.set("cik", by_name.cik)
                typed.set("ticker", by_name.ticker)
                if name:
                    typed.set("issuer", name)
                return _with_evidence(by_name, evidence, typed=typed)
        if ticker:
            typed.set("ticker", str(ticker).upper())
            if name:
                typed.set("issuer", name)
            return ResolutionOutcome(
                key=key, status=RESOLVED, ticker=str(ticker).upper(), name=name, isin=isin, exchange=exch, basis=basis, evidence=list(evidence), identifiers=_identifiers_dict(typed)
            )
        return ResolutionOutcome(key=key, status=NO_MATCH, isin=isin, detail="OpenFIGI candidate had no ticker", evidence=list(evidence), identifiers=_identifiers_dict(typed))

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

    def _external_search(self, *, cache_key, symbol, name, isin, evidence=None) -> ResolutionOutcome:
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


_NAME_NOISE = {
    "inc",
    "corp",
    "corporation",
    "plc",
    "nv",
    "sa",
    "ag",
    "se",
    "ltd",
    "limited",
    "company",
    "group",
    "holdings",
    "spa",
    "co",
    "the",
    "systems",
    "de",
    "n",
    "v",
    "s",
    "a",
    "cl",
    "class",
    "b",
    "c",
    "ads",
    "adr",
    "sp",
    "spons",
    "reg",
    "shs",
    "share",
    "stock",
    "common",
    # corporate-domicile / venue noise that would otherwise dilute the brand-token overlap
    "cayman",
    "isl",
    "islands",
    "lux",
    "luxembourg",
    "ireland",
    "irish",
    "jersey",
    "guernsey",
    "bermuda",
    "delaware",
    "swiss",
    "intl",
    "international",
    "global",
}


def _distinctive_tokens(name: str | None) -> set[str]:
    """Return the meaningful name tokens used for fuzzy SEC matching.

    Strips legal/class/ADR noise (``INC``, ``CL``, ``ADR`` ...) and 1-2 character tokens so that a
    truncated provider description (``TAIWAN SEMICONDUCTOR-SP AD``) still contributes
    ``taiwan``/``semiconductor``.
    """
    raw = re.sub(r"[^a-z0-9 ]+", " ", str(name or "").lower())
    words = raw.split()
    kept: list[str] = []
    for tok in words:
        if tok in _NAME_NOISE or tok in _STOP_TOKENS:
            continue
        kept.append(tok)
    # Always retain the first substantive token (the brand: "NU", "ALPHABET", "TAIWAN"), even at
    # length 2, so a company whose only token is short ("NU HOLDINGS") still matches.
    result = {tok for tok in kept if len(tok) >= 3}
    if kept:
        result.add(kept[0])
    # Re-admit a known two-letter brand that would otherwise be stripped as a suffix token.
    for tok in words:
        if _BRAND_OVERRIDES.get(tok):
            result.add(tok)
    return result


_FUND_NAME_RE = re.compile(r"(\bUCITS\b|\bETF\b|\bETC\b|\bETP\b|\bUETF\b|\bSICAV\b|\bFUND\b|\bISHRS?\b|\bISHA\b|\bXTRACKERS\b|\bWISDOMTREE\b|\bSPDR\b|\bAMUNDI\b|\bVANGUARD\b)", re.IGNORECASE)


def _is_fund_like_name(name: str | None) -> bool:
    """Return whether a provider name describes a fund/ETF/ETC/ETP (not an operating company)."""
    return bool(_FUND_NAME_RE.search(str(name or "")))


#: Two-letter brand tokens that collide with legal-suffix stop tokens (``NU`` = Nu Holdings). These
#: are re-admitted to the distinctive-token set so a truncated "NU HOLDINGS LTD" still matches.
_BRAND_OVERRIDES = {"nu": "nu", "bn": "bn", "hk": None}


def _is_company(name: str | None) -> bool:
    cleaned = re.sub(r"[^a-z0-9 ]+", "", str(name or "").lower())
    return bool(_COMPANY_HINT.search(cleaned)) or cleaned.endswith((" nv", " sa", " ag", " se", " spa", " group"))


def _identifiers_dict(record) -> dict:
    try:
        return record.as_dict()
    except Exception:  # pylint: disable=broad-except
        return {}


def _typed_finnhub(**kwargs):
    """Build an ``InstrumentIdentifiers`` record from a Finnhub match (never a WKN)."""
    from .identifiers import HIGH, MIC, VENUE, InstrumentIdentifiers

    record = InstrumentIdentifiers()
    if kwargs.get("isin"):
        record.set("isin", kwargs["isin"], source="resolution", confidence=HIGH)
    if kwargs.get("symbol"):
        record.set("symbol", kwargs["symbol"], source="finnhub", confidence=HIGH)
    if kwargs.get("ticker"):
        record.set("ticker", kwargs["ticker"], source="sec", confidence=HIGH)
    if kwargs.get("cik"):
        record.set("cik", kwargs["cik"], source="sec", confidence=HIGH)
    if kwargs.get("issuer"):
        record.set("issuer", kwargs["issuer"], source="finnhub", confidence=HIGH)
    if kwargs.get("venue"):
        record.set(VENUE, kwargs["venue"], source="finnhub", confidence=HIGH)
    if kwargs.get("mic"):
        record.set(MIC, kwargs["mic"], source="suffix", confidence=HIGH)
    if kwargs.get("adr"):
        record.adr = True
    return record


def _with_evidence(outcome: ResolutionOutcome, evidence: list, *, typed=None) -> ResolutionOutcome:
    """Attach the accumulated evidence trail and (optionally) typed identifiers to an outcome."""
    outcome.evidence = list(evidence)
    if typed is not None and not outcome.identifiers:
        outcome.identifiers = _identifiers_dict(typed)
    # Reflect resolved typed identifiers back onto the flat, back-compatible fields.
    if outcome.identifiers:
        resolution = outcome.identifiers.get("resolution_identifiers") or {}
        outcome.isin = outcome.isin or resolution.get("isin")
        outcome.cik = outcome.cik or resolution.get("cik")
        outcome.exchange = outcome.exchange or resolution.get("venue") or resolution.get("mic")
    return outcome


def _pick_openfigi_equity(candidates: list[dict]) -> dict:
    """Choose the equity candidate a listed ticker can be read from (never a fund/derivative)."""
    equities = [c for c in candidates if c.get("market_sector") in (None, "Equity") and c.get("ticker")]
    return (equities or candidates or [{}])[0]


def _suffix_of(symbol: str) -> str:
    raw = str(symbol or "").upper()
    return "." + raw.rsplit(".", 1)[1] if "." in raw else ""


def _pick_finnhub_candidate(items: list[dict], query: str, *, exchange: str | None, name: str | None) -> dict | None:
    """Pick the Finnhub instrument that best matches a broker trading symbol + venue.

    The broker venue (IBIS/FWB → XETR/XFRA → German ``.DE``/``.F``) is the strongest signal: the
    instrument on the broker's own venue names the actual company (``BRYN.DE`` → *BERKSHIRE
    HATHAWAY*, not the unrelated US shell ``BRYN`` / *BRYN RESOURCES*). A description that clearly
    names a different security on a different venue is never substituted. Among same-venue listings,
    a US share class / ADR is preferred only when it names the *same company* as the venue listing
    (so ``TSFA.F`` can map to the ``TSM`` ADR but ``NVD`` cannot become a leveraged NVDA ETP).
    """
    if not items:
        return None
    query_upper = str(query or "").upper()
    query_base = query_upper.split(".")[0]
    # When the broker "symbol" is really a company name (``MCDONALD'S``, ``WP CAREY INC``), no
    # candidate shares its "base"; match on the name tokens instead so the query still resolves.
    if not re.fullmatch(r"[A-Z0-9.\-]{1,8}", query_upper):
        query_base = None
    wanted_mic = normalise_venue_to_mic(exchange)
    want_name_tokens = _distinctive_tokens(name)

    # Company identity: choose the description carried by the broker's *own venue* listing, which
    # is authoritative for what the broker actually holds.
    venue_descriptions: dict[str, str] = {}
    for item in items:
        symbol = str(item.get("symbol") or "").upper()
        info = venue_from_suffix(symbol)
        if wanted_mic and info and info.get("mic") == wanted_mic and item.get("description"):
            venue_descriptions.setdefault(str(item.get("description")), symbol)
    authoritative_desc = None
    if len(venue_descriptions) == 1:
        authoritative_desc = next(iter(venue_descriptions))
    authoritative_tokens = _distinctive_tokens(authoritative_desc) if authoritative_desc else set()

    scored = []
    for item in items:
        symbol = str(item.get("symbol") or "").upper()
        base = symbol.split(".")[0]
        info = venue_from_suffix(symbol)
        mic = (info or {}).get("mic")
        desc = item.get("description")
        desc_tokens = _distinctive_tokens(desc)
        score = 0
        if query_base is not None and base != query_base:
            # Wrong base symbol (e.g. a leveraged ETP keyed on NVDA): only admissible if the name matches.
            if want_name_tokens and (want_name_tokens & desc_tokens):
                score += 1
            else:
                scored.append((score, item))
                continue
        if query_base is None:
            # Name-like query: require a name-token overlap to accept the candidate at all, and rank
            # by the *number* of shared distinctive tokens so "McDonald's Corp" beats
            # "McDonald's Holdings Company Japan". A US primary listing breaks any remaining tie.
            shared = want_name_tokens & desc_tokens
            if not shared:
                scored.append((score, item))
                continue
            score += 2 + len(shared)
            if "." not in symbol:
                score += 1
        if wanted_mic and mic == wanted_mic:
            score += 4
        if authoritative_tokens:
            # Same company as the authoritative venue listing (e.g. the TSM ADR for TSFA).
            if authoritative_tokens & desc_tokens:
                score += 3
            else:
                scored.append((score, item))
                continue
        if want_name_tokens and (want_name_tokens & desc_tokens):
            score += 2
        scored.append((score, item))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    if not scored or scored[0][0] <= 0:
        return None
    top_score, top_item = scored[0]
    tied = [item for score, item in scored if score == top_score]
    # Ambiguity guard: equal-scoring *different companies* are not guessed.
    if len({str(t.get("description")) for t in tied}) > 1:
        return None
    return {"item": top_item, "score": top_score}


def _load_keys(fmp_key: str | None, openfigi_key: str | None, finnhub_key: str | None = None) -> tuple[str | None, str | None, str | None]:
    try:
        from invest.config import env, load_dotenv

        load_dotenv()
        return (fmp_key or env("FMP_API_KEY"), openfigi_key or env("OPENFIGI_API_KEY"), finnhub_key or env("FINNHUB_API_KEY"))
    except Exception:  # pylint: disable=broad-except
        return fmp_key, openfigi_key, finnhub_key


# -- back-compatible shims -------------------------------------------------------------------
def resolve_local_symbol(
    symbol: str,
    *,
    cache_path: str | Path | None = None,
    api_key: str | None = None,
    allow_network: bool = True,
    isin: str | None = None,
    name: str | None = None,
    exchange: str | None = None,
    wkn: str | None = None,
) -> dict:
    """Back-compatible single-symbol resolve returning the legacy dict shape + ``status``."""
    http = _default_http() if allow_network else None
    service = IssuerResolutionService(http=http, cache=ResolutionCache(verified_path=cache_path) if cache_path else None, fmp_key=api_key)
    outcome = service.resolve(key=symbol, symbol=symbol, name=name, isin=isin, exchange=exchange, wkn=wkn, use_external=allow_network)
    legacy = {
        "symbol": symbol,
        "ticker": outcome.ticker,
        "exchange": outcome.exchange,
        "name": outcome.name,
        "resolved": outcome.resolved,
        "basis": outcome.basis,
        "status": outcome.status,
        "cik": outcome.cik,
        "identifiers": outcome.identifiers,
        "evidence": outcome.evidence,
    }
    return legacy


def make_resolver(*, cache_path: str | Path | None = None, allow_network: bool = True):
    """Return a ``resolve(symbol) -> ticker | None`` callable for portfolio_report."""
    http = _default_http() if allow_network else None
    service = IssuerResolutionService(http=http, cache=ResolutionCache(verified_path=cache_path) if cache_path else None)

    def _resolve(symbol: str, *, name: str | None = None, isin: str | None = None, exchange: str | None = None, wkn: str | None = None):
        outcome = service.resolve(key=symbol, symbol=symbol, name=name, isin=isin, exchange=exchange, wkn=wkn, use_external=allow_network)
        return outcome.ticker if outcome.resolved else None

    _resolve.service = service  # expose for diagnostics/tests
    return _resolve


def _default_http():
    from invest.config import load_dotenv, sec_user_agent
    from invest.data.http import CachedHttpClient

    load_dotenv()
    return CachedHttpClient(cache_dir=Path(".cache/invest/providers"), user_agent=sec_user_agent(), min_interval_seconds=0.2)


__all__ = ["IssuerResolutionService", "ResolutionOutcome", "make_resolver", "resolve_local_symbol"]
