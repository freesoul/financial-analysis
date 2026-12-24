"""Milestone 7.2E — international / partial company-statement acquisition for red flags.

The unified ``analyze_ticker`` pipeline requires an SEC-registered ticker and full valuation
completion before returning a rich result. Red-flag diagnostics, however, only need **financial
statements**. This module provides a lighter, statement-first acquisition that:

* resolves an issuer to a verified SEC filer (US 10-K *and* foreign-private-issuer 20-F, e.g.
  ASML N.V., Ferrari N.V., BNP Paribas via their SEC registration) using public identifiers,
  never a fuzzy ticker that could belong to an unrelated company;
* reuses any compatible cached analysis or financial package first (no re-fetch);
* otherwise acquires the annual/interim statements via the existing M2 ``acquire_financial_package``
  and returns a **statements-only analysis dict** that ``context_builder.build_payload_from_analysis``
  turns into a red-flag context — so deterministic diagnostics run even when valuation, peers and
  governance are incomplete (partial reuse);
* records accounting standard, currency, units, reporting period, availability (as-of) date and
  provenance, and reports explicit partial coverage when only statements are available.

Providers that are rate-limited (FMP/EODHD) are never required: the SEC path is keyless. Symbol
resolution reuses a persistent cache and negative cache and honours a caller-supplied resolver,
so a rate-limited provider cannot block analysis through the independent SEC source.
"""
# pylint: disable=missing-function-docstring, missing-class-docstring, import-outside-toplevel, too-many-arguments, too-few-public-methods, too-many-instance-attributes, invalid-name, redefined-outer-name, unused-argument, line-too-long

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path

ANALYSIS_CACHE = Path(".cache/invest/analyze")
RESOLUTION_CACHE = Path(".cache/redflags/issuer_identifiers.json")

# Foreign private issuers file 20-F; the "annual" form set for SEC acquisition.
_ANNUAL_FORMS = ("10-K", "20-F")


def _parse_as_of(as_of) -> datetime:
    if isinstance(as_of, datetime):
        return as_of if as_of.tzinfo else as_of.replace(tzinfo=UTC)
    raw = str(as_of or datetime.now(UTC).date().isoformat())[:10]
    try:
        return datetime.fromisoformat(raw).replace(tzinfo=UTC)
    except ValueError:
        return datetime.now(UTC)


def _load_json(path: Path) -> dict | None:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _save_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
    tmp.replace(path)


# --------------------------------------------------------------------------------------------
# identifier resolution (verified, cached, negative-cached, resumable)
# --------------------------------------------------------------------------------------------
_STOP_TOKENS = frozenset({"inc", "corp", "corporation", "plc", "nv", "sa", "ag", "se", "ltd", "limited", "company", "group", "holdings", "spa", "co", "the", "systems", "system", "de"})


def _normalise_name(name: str) -> str:
    text = re.sub(r"[^a-z0-9 ]+", " ", str(name or "").lower())
    return " ".join(tok for tok in text.split() if tok not in _STOP_TOKENS)


def _sec_registry(http) -> dict[str, list[dict]]:
    from invest.config import load_dotenv
    from invest.dependencies.cold_start import fetch_sec_ticker_registry

    load_dotenv()
    registry, _ = fetch_sec_ticker_registry(http)
    return registry


class IssuerResolver:
    """Resolve a broker issuer (symbol/name/isin) to a verified SEC filer, with caching.

    Positive and negative results are cached so a rate-limited or slow path is not retried
    repeatedly; progress is persisted for resumable acquisition.
    """

    def __init__(self, *, http, cache_path: str | Path | None = None, external_resolver=None) -> None:
        self.http = http
        self.cache_path = Path(cache_path) if cache_path else RESOLUTION_CACHE
        self._cache = _load_json(self.cache_path) or {}
        self._by_name: dict[str, list[dict]] | None = None
        self._external = external_resolver

    def _name_index(self) -> dict[str, list[dict]]:
        if self._by_name is None:
            registry = _sec_registry(self.http) if self.http is not None else {}
            index: dict[str, list[dict]] = {}
            for ticker, row in registry.items():
                index.setdefault(_normalise_name(row.get("company_name")), []).append({"ticker": ticker, "cik": str(row.get("cik") or "") or None, "name": row.get("company_name")})
            self._by_name = index
        return self._by_name

    def _cik_for_ticker(self, ticker: str) -> tuple[str, str, str] | None:
        found = _sec_cik_for_ticker(ticker, self._name_index())
        if not found:
            return None
        # find the company name from the index
        for hits in self._name_index().values():
            for hit in hits:
                if hit["ticker"].upper() == str(ticker).upper() and hit.get("cik"):
                    return hit["ticker"], hit["cik"], hit["name"]
        return None

    def resolve(self, key: str, *, name: str | None = None, symbol: str | None = None, isin: str | None = None) -> dict:
        """Return ``{"ticker","cik","name","resolved","source"}`` for an issuer, cached."""
        cache_key = str(key or symbol or name or "").strip()
        if cache_key in self._cache:
            return self._cache[cache_key]
        outcome = {"ticker": None, "cik": None, "name": name, "resolved": False, "source": None}
        # 1. direct N: name match against the SEC registry (deterministic, unambiguous only).
        for candidate in (name, symbol):
            normalised = _normalise_name(candidate or "")
            if not normalised:
                continue
            hits = self._name_index().get(normalised) or []
            ciks = {hit["cik"] for hit in hits if hit.get("cik")}
            if len(ciks) == 1:
                hit = min(hits, key=lambda h: len(h["ticker"]))
                outcome = {"ticker": hit["ticker"], "cik": hit["cik"], "name": hit["name"], "resolved": True, "source": "sec_name_match"}
                break
        # 2. reuse a previously persisted canonical symbol map (issuer_resolution cache) so a
        #    rate-limited provider is never re-queried for an identifier we already resolved.
        if not outcome["resolved"]:
            cached = _symbol_map_lookup(str(key or symbol or name or ""))
            if cached and cached.get("ticker"):
                # map the persisted ticker to a CIK through the SEC registry name index
                mapped = self._cik_for_ticker(cached["ticker"])
                if mapped:
                    return _record(self, cache_key, {"ticker": mapped[0], "cik": mapped[1], "name": mapped[2], "resolved": True, "source": "issuer_resolution_cache"})
        # 3. optional external resolver (FMP/EODHD), only when provided and not rate-limited.
        if not outcome["resolved"] and self._external is not None:
            try:
                external = self._external(symbol or key)
            except Exception:  # pylint: disable=broad-except
                external = None
            if external:
                cik = _sec_cik_for_ticker(external, self._name_index())
                if cik:
                    outcome = {"ticker": external, "cik": cik[0], "name": cik[1], "resolved": True, "source": "external->sec"}
        self._cache[cache_key] = outcome
        _save_json(self.cache_path, self._cache)
        return outcome


_SYMBOL_MAP_PATH = Path(".cache/redflags/issuer_tickers.json")


def _symbol_map_lookup(symbol: str) -> dict | None:
    data = _load_json(_SYMBOL_MAP_PATH) or {}
    entry = data.get(str(symbol).strip())
    if entry and entry.get("resolved") and entry.get("ticker"):
        # The symbol map stores a ticker; resolve it to a CIK via the SEC registry lazily.
        cik = entry.get("cik")
        if cik:
            return entry
        return {"ticker": entry["ticker"], "name": entry.get("name")}
    return None


def _record(resolver, cache_key: str, outcome: dict) -> dict:
    resolver._cache[cache_key] = outcome  # pylint: disable=protected-access
    _save_json(resolver.cache_path, resolver._cache)  # pylint: disable=protected-access
    return outcome


def _sec_cik_for_ticker(ticker: str, name_index: dict[str, list[dict]]) -> tuple[str, str] | None:
    for hits in name_index.values():
        for hit in hits:
            if hit["ticker"].upper() == str(ticker).upper() and hit.get("cik"):
                return hit["cik"], hit["name"]
    return None


# --------------------------------------------------------------------------------------------
# statement acquisition (statements-only analysis for partial reuse)
# --------------------------------------------------------------------------------------------
def _cached_analysis(ticker: str, cache_root: Path, as_of: datetime) -> dict | None:
    # ``cache_root`` is the per-issuer directory (already includes the ticker); also accept the
    # legacy ``<root>/<ticker>/analysis.json`` layout and the shared analysis caches.
    candidates = (
        cache_root / "analysis.json",
        cache_root / ticker.casefold() / "analysis.json",
        ANALYSIS_CACHE / ticker.casefold() / "analysis.json",
        Path(".cache/reports/research") / f"{ticker.casefold()}.json",
    )
    for candidate in candidates:
        document = _load_json(candidate)
        if not document:
            continue
        stamp = str(document.get("as_of") or "")[:10]
        if stamp and stamp > as_of.date().isoformat():
            continue  # point-in-time: refuse a later analysis
        return document
    return None


def acquire_statements_only(ticker: str, *, cik: str, identity_name: str, http, as_of, market: dict | None = None, cache_root: str | Path | None = None, allow_fmp: bool = False) -> dict:
    """Acquire a statements-only analysis dict for ``ticker`` (SEC 10-K/20-F), no valuation.

    Reuses a cached analysis first. The returned dict mimics the shape of ``analyze_ticker``'s
    ``financial_package``/``market``/``identity`` so ``build_payload_from_analysis`` can build a
    red-flag context. Valuation, peers and governance are absent by design (partial coverage).
    """
    as_of_dt = _parse_as_of(as_of)
    root = Path(cache_root) if cache_root else ANALYSIS_CACHE / ticker.casefold()
    cached = _cached_analysis(ticker, root, as_of_dt)
    if cached is not None:
        return {"analysis": cached, "source": "cached_analysis", "partial": False}
    from invest.analysis.financials import acquire_financial_package

    snapshot_market = market or {
        "ticker": ticker.upper(),
        "price_currency": "USD",
        "currency": "USD",
        "price": None,
        "company_name": identity_name,
        "sector": "unknown",
        "industry": "unknown",
        "country": None,
    }
    package = None
    last_error = None
    for _attempt in range(2):  # one retry for transient SEC/network hiccups
        try:
            package = acquire_financial_package(
                ticker=ticker,
                cik=cik,
                identity_name=identity_name,
                market=snapshot_market,
                http=http,
                as_of=as_of_dt,
                allow_fmp=allow_fmp,
            )
            break
        except Exception as exc:  # pylint: disable=broad-except
            last_error = f"{type(exc).__name__}: {exc}"
            package = None
    if package is None:
        return {"analysis": None, "source": None, "partial": False, "error": last_error or "acquisition failed"}
    company_inputs = package.get("company_inputs") or {}
    if not company_inputs.get("facts") and not company_inputs.get("history"):
        return {"analysis": None, "source": "sec", "partial": False, "error": "no financial statements available from SEC"}
    quality = package.get("financial_data_quality") or {}
    form = (quality.get("annual_filing") or {}).get("form")
    analysis = {
        "mode": "statements_only",
        "as_of": as_of_dt.isoformat(),
        "ticker": ticker.upper(),
        "identity": {"ticker": ticker.upper(), "cik": str(cik), "name": identity_name},
        "market": snapshot_market,
        "financial_package": {k: v for k, v in package.items() if k != "fmp_statements"},
        "financial_data_quality": quality,
        "research": {},
        "point_in_time": {"requested_as_of": as_of_dt.isoformat(), "basis": "SEC facts filtered by filing acceptance date <= cutoff"},
        "limitations": [
            "statements-only acquisition: deterministic financial diagnostics only; valuation, peers and governance are not acquired (partial coverage)",
            f"reporting form: {form or 'unknown'}",
        ],
    }
    # persist for reuse/resume
    _save_json(root / "analysis.json", analysis)
    return {"analysis": analysis, "source": "sec_statements", "partial": True}


__all__ = ["IssuerResolver", "acquire_statements_only"]
