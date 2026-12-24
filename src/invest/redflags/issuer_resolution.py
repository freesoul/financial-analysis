"""Milestone 7.2E — local symbol -> analyzable ticker resolution for portfolio issuers.

Broker syncs often expose local exchange symbols (e.g. XETRA ``NVD``, ``ABEC``) with no
ISIN or name, so the portfolio cannot tell which public company an instrument is. This module
resolves such symbols to the ticker used by the company-research pipeline using **public
instrument identifiers only** (an FMP symbol search, cached on disk). It never sees or sends
portfolio quantities, balances, account ids or tax lots — only the bare symbol string.

Resolution is conservative:

* The bare symbol is first tried as a US ticker via the SEC registry; a hit is used only when
  it resolves unambiguously.
* Otherwise ``SYMBOL.DE`` (XETRA) is preferred, then the bare symbol's exchange match; the
  result is used only when the search returns a single clear company name.
* Unresolved symbols are left unresolved (``None``) so the issuer stays *unassessed*, never
  guessed into the wrong company.
"""
# pylint: disable=missing-function-docstring, missing-class-docstring, import-outside-toplevel, too-many-arguments, too-few-public-methods, invalid-name, redefined-outer-name, unused-argument, line-too-long

from __future__ import annotations

import json
import re
from pathlib import Path

_DEFAULT_CACHE = Path(".cache/redflags/issuer_tickers.json")


def _load_cache(path: Path) -> dict:
    if path.is_file():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
    return {}


def _save_cache(path: Path, cache: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(cache, indent=2, sort_keys=True), encoding="utf-8")
    tmp.replace(path)


def _fmp_search(symbol: str, api_key: str) -> list[dict]:
    import urllib.parse
    import urllib.request

    query = urllib.parse.quote(symbol)
    url = f"https://financialmodelingprep.com/stable/search-symbol?query={query}&apikey={api_key}"
    try:
        with urllib.request.urlopen(url, timeout=20) as response:
            data = json.loads(response.read().decode("utf-8"))
        return data if isinstance(data, list) else []
    except Exception:  # pylint: disable=broad-except
        return []


def _sec_registry_lookup(symbol: str) -> dict | None:
    try:
        from invest.config import sec_user_agent
        from invest.data.http import CachedHttpClient
        from invest.dependencies.cold_start import fetch_sec_ticker_registry

        http = CachedHttpClient(cache_dir=Path(".cache/invest/registry"), user_agent=sec_user_agent(), min_interval_seconds=0.12)
        registry, _ = fetch_sec_ticker_registry(http)
        return registry.get(symbol.upper())
    except Exception:  # pylint: disable=broad-except
        return None


_COMPANY_HINT = re.compile(
    r"\b(inc|corp|corporation|plc|nv|sa|ag|se|ltd|limited|company|group|holdings?|spa|srl|bv|oyj|ab|asa|kgaa)\b",
    re.IGNORECASE,
)


_SEC_REGISTRY_CACHE: list[dict] | None = None


def _sec_registry_rows() -> list[dict]:
    global _SEC_REGISTRY_CACHE  # pylint: disable=global-statement
    if _SEC_REGISTRY_CACHE is None:
        try:
            from invest.config import load_dotenv, sec_user_agent
            from invest.data.http import CachedHttpClient
            from invest.dependencies.cold_start import fetch_sec_ticker_registry

            load_dotenv()
            http = CachedHttpClient(cache_dir=Path(".cache/invest/registry"), user_agent=sec_user_agent(), min_interval_seconds=0.12)
            registry, _ = fetch_sec_ticker_registry(http)
            _SEC_REGISTRY_CACHE = [{"ticker": t, "name": r.get("company_name") or ""} for t, r in registry.items()]
        except Exception:  # pylint: disable=broad-except
            _SEC_REGISTRY_CACHE = []
    return _SEC_REGISTRY_CACHE


def _normalise_name(name: str) -> str:
    cleaned = re.sub(r"[^a-z0-9 ]+", " ", str(name or "").lower())
    for token in ("inc", "corp", "corporation", "plc", "nv", "sa", "ag", "se", "ltd", "limited", "company", "group", "holdings", "spa", "n v", "s a"):
        cleaned = re.sub(rf"\b{token}\b", " ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _sec_ticker_for_name(name: str) -> str | None:
    target = _normalise_name(name)
    if not target:
        return None
    rows = _sec_registry_rows()
    exact = [row["ticker"] for row in rows if _normalise_name(row["name"]) == target]
    if exact:
        # prefer a primary share class (shortest ticker; e.g. GOOGL/GOOG style ties are fine)
        return min(exact, key=len)
    return None


def _looks_like_company(name: str) -> bool:
    cleaned = re.sub(r"[^a-z0-9 ]+", "", str(name or "").lower())
    return bool(_COMPANY_HINT.search(cleaned)) or cleaned.endswith((" nv", " sa", " ag", " se", " spa", " group"))


def resolve_local_symbol(symbol: str, *, cache_path: str | Path | None = None, api_key: str | None = None, allow_network: bool = True) -> dict:
    """Resolve a broker local symbol to ``{"ticker", "exchange", "name", "basis"}`` or ``{resolved: False}``."""
    symbol = str(symbol or "").strip()
    result = {"symbol": symbol, "ticker": None, "exchange": None, "name": None, "resolved": False, "basis": None}
    if not symbol:
        return result
    cache_file = Path(cache_path or _DEFAULT_CACHE)
    cache = _load_cache(cache_file)
    if symbol in cache:
        return cache[symbol]

    if not allow_network:
        return result
    key = api_key
    if key is None:
        try:
            from invest.config import env, load_dotenv

            load_dotenv()
            key = env("FMP_API_KEY")
        except Exception:  # pylint: disable=broad-except
            key = None
    if not key:
        return result

    # 1. European local listings first (XETRA, then Paris/Milan/Amsterdam/London), then the bare
    #    symbol. A single exact operating-company match wins; ambiguous matches are refused.
    for query in (f"{symbol.upper()}.DE", f"{symbol.upper()}.PA", f"{symbol.upper()}.MI", f"{symbol.upper()}.AS", f"{symbol.upper()}.L", symbol.upper()):
        rows = _fmp_search(query, key)
        exact = [row for row in rows if str(row.get("symbol") or "").upper() == query.upper() and _looks_like_company(row.get("name"))]
        if len(exact) == 1:
            row = exact[0]
            name = row.get("name")
            # Prefer the SEC-registered (analyzable) listing of the same company; the local
            # listing is only used when the issuer has no SEC-registered security.
            sec_ticker = _sec_ticker_for_name(name)
            if sec_ticker:
                result.update({"ticker": sec_ticker, "exchange": "US(SEC)", "name": name, "resolved": True, "basis": f"fmp_name->sec:{query}"})
            else:
                result.update({"ticker": str(row["symbol"]).upper(), "exchange": row.get("exchange"), "name": name, "resolved": True, "basis": "fmp_search"})
            cache[symbol] = result
            _save_cache(cache_file, cache)
            return result
    # 2. exact SEC US-ticker hit (only if the name looks like an operating company).
    sec = _sec_registry_lookup(symbol)
    if sec and _looks_like_company(sec.get("company_name")):
        result.update({"ticker": symbol.upper(), "exchange": "US", "name": sec.get("company_name"), "resolved": True, "basis": "sec_registry"})
        cache[symbol] = result
        _save_cache(cache_file, cache)
        return result
    cache[symbol] = result
    _save_cache(cache_file, cache)
    return result


def make_resolver(*, cache_path: str | Path | None = None, allow_network: bool = True):
    """Return a memoised ``resolve(symbol) -> ticker | None`` callable for portfolio_report."""

    def _resolve(symbol: str):
        outcome = resolve_local_symbol(symbol, cache_path=cache_path, allow_network=allow_network)
        return outcome.get("ticker") if outcome.get("resolved") else None

    return _resolve


__all__ = ["make_resolver", "resolve_local_symbol"]
