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
from datetime import UTC, datetime
from pathlib import Path

ANALYSIS_CACHE = Path(".cache/invest/analyze")
RESOLUTION_CACHE = Path(".cache/redflags/issuer_identifiers.json")

# Foreign private issuers file 20-F; the "annual" form set for SEC acquisition.
_ANNUAL_FORMS = ("10-K", "20-F", "40-F")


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
# issuer resolution — delegates to the classified service (single source of truth)
# --------------------------------------------------------------------------------------------
# Kept as a thin adapter so acquisition callers keep their ``resolve(...) -> dict`` shape while all
# outcome classification, TTL caching and provider routing live in ``issuer_resolution``.
class IssuerResolver:
    def __init__(self, *, http, cache_path: str | Path | None = None, external_resolver=None) -> None:
        from .issuer_resolution import IssuerResolutionService
        from .resolution_outcomes import ResolutionCache

        self._external = external_resolver
        cache = ResolutionCache(verified_path=cache_path) if cache_path else None
        self._service = IssuerResolutionService(http=http, cache=cache)

    def resolve(self, key: str, *, name: str | None = None, symbol: str | None = None, isin: str | None = None, exchange: str | None = None, wkn: str | None = None) -> dict:
        outcome = self._service.resolve(key=str(key or symbol or name or ""), symbol=symbol or key, name=name, isin=isin, exchange=exchange, wkn=wkn)
        return {
            "ticker": outcome.ticker,
            "cik": outcome.cik,
            "name": outcome.name or name,
            "resolved": outcome.resolved,
            "source": outcome.basis or outcome.status,
            "status": outcome.status,
            "exchange": outcome.exchange,
            "identifiers": outcome.identifiers,
            "evidence": outcome.evidence,
        }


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
