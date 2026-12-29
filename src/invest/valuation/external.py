"""Independent external cross-checks: frozen valuation, analyst targets/ratings, peer metrics and difference explanations."""

# ruff: noqa: E501
# pylint: disable=line-too-long

from __future__ import annotations

import json
import urllib.parse
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from ..data.http import CachedHttpClient, OfflineTransport, sanitize_url
from ..errors import ProviderError
from .decision import freeze_valuation, verify_frozen_valuation


def _clean_date(value) -> object:
    from datetime import date as _date

    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, _date):
        return value
    if not value:
        return None
    text = str(value).strip()
    try:
        return _date.fromisoformat(text[:10])
    except ValueError:
        return None


def _as_of_date(as_of) -> object:
    parsed = _clean_date(as_of)
    if parsed is not None:
        return parsed
    return datetime.now(UTC).date()


def _num(value) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


FMP_TARGET_URL = "https://financialmodelingprep.com/stable/price-target-consensus"
FMP_GRADES_URL = "https://financialmodelingprep.com/stable/grades-consensus"
FMP_ESTIMATES_URL = "https://financialmodelingprep.com/stable/analyst-estimates"
FINNHUB_RECOMMENDATION_URL = "https://finnhub.io/api/v1/stock/recommendation"


def normalise_equibles_valuation_multiples(
    payload: dict | None,
    provenance: dict | None = None,
    *,
    ticker: str,
    as_of: datetime | date | str | None = None,
) -> dict:
    """Normalize provider valuation multiples for post-freeze comparison only.

    ``None`` values and unknown claim statuses are preserved exactly: a missing
    multiple or a preferred-stock/minority-interest status of "None" is never
    converted to zero. Enterprise-value definition and claim statuses travel
    with the numbers so a consumer can see what the EV figure does and does
    not include. This structure must never enter the independent forecast or
    the frozen valuation.
    """
    cutoff = _as_of_date(as_of)
    prov = provenance if isinstance(provenance, dict) else {}
    body = payload if isinstance(payload, dict) else {}

    def _v(*names: str) -> Any:
        for name in names:
            if isinstance(body, dict) and body.get(name) is not None:
                return body.get(name)
        return None

    def _n(*names: str) -> float | None:
        return _num(_v(*names))

    claims_raw = body.get("enterpriseValueClaims") if isinstance(body.get("enterpriseValueClaims"), dict) else {}
    enterprise_value_claims = {
        "balance_sheet_date": claims_raw.get("balanceSheetDate"),
        "preferred_stock": claims_raw.get("preferredStock"),
        "preferred_stock_status": claims_raw.get("preferredStockStatus"),
        "minority_interest": claims_raw.get("minorityInterest"),
        "minority_interest_status": claims_raw.get("minorityInterestStatus"),
    }
    multiples = {
        "ev_to_revenue": _n("evToRevenue"),
        "ev_to_ebit": _n("evToEbit"),
        "ev_to_ebitda": _n("evToEbitda"),
        "ev_to_adjusted_ebitda": _n("evToAdjustedEbitda"),
        "pe_ratio": _n("peRatio"),
        "price_to_sales": _n("priceToSales"),
        "price_to_book": _n("priceToBook"),
        "price_to_ffo": _n("priceToFfo"),
        "price_to_affo": _n("priceToAffo"),
        "forward_pe": _n("forwardPe"),
        "estimated_ntm_pe": _n("estimatedNtmPe"),
    }
    ttm = {
        "revenue": _n("ttmRevenue"),
        "ebit": _n("ttmEbit"),
        "ebitda": _n("ttmEbitda"),
        "eps_diluted": _n("ttmEpsDiluted"),
        "common_shareholder_income": _n("ttmCommonShareholderIncome"),
        "revenue_window_end": _v("ttmRevenueWindowEnd"),
        "ebit_window_end": _v("ttmEbitWindowEnd"),
        "ebitda_window_end": _v("ttmEbitdaWindowEnd"),
        "eps_window_end": _v("ttmEpsWindowEnd"),
        "common_shareholder_income_window_end": _v("ttmCommonShareholderIncomeWindowEnd"),
    }
    limitations: list[str] = []
    missing_multiples = [name for name, value in multiples.items() if value is None]
    if missing_multiples:
        limitations.append(
            "multiples unavailable (provider None preserved, not zero): " + ", ".join(missing_multiples)
        )
    window_ends = {str(v)[:10] for v in (ttm["revenue_window_end"], ttm["ebit_window_end"], ttm["ebitda_window_end"], ttm["eps_window_end"]) if v}
    if len(window_ends) > 1:
        limitations.append("TTM component window ends differ across revenue/EBIT/EBITDA/EPS; multiples mix bases and dates")
    for label, raw_date in (
        ("market cap close date", _v("marketCapCloseDate")),
        ("enterprise-value balance-sheet date", _v("enterpriseValueBalanceSheetDate")),
        ("TTM revenue window end", ttm["revenue_window_end"]),
    ):
        parsed = _clean_date(raw_date)
        if parsed and (cutoff - parsed).days > 270:
            limitations.append(f"{label} {parsed.isoformat()} is more than 270 days before the cutoff; multiples may be stale")
    for claim, status in (
        ("preferred stock", enterprise_value_claims["preferred_stock_status"]),
        ("minority interest", enterprise_value_claims["minority_interest_status"]),
    ):
        status_text = str(status or "").strip().lower()
        if status_text in {"none", "unknown", "not_disclosed", "unavailable", ""}:
            limitations.append(
                f"enterprise-value {claim} claim status is {status!r} (preserved as unknown, not zero); the provider EV definition governs whether it is included"
            )
    ev_definition = _v("enterpriseValueDefinition")
    if not ev_definition:
        limitations.append("provider enterprise-value definition not disclosed; EV composition is unknown")
    available = bool(body) and any(value is not None for value in multiples.values())
    if not body:
        limitations.append("no Equibles valuation-multiples payload was acquired")
    return {
        "available": available,
        "provider": "Equibles",
        "endpoint": "/stocks/{ticker}/valuation-multiples",
        "ticker": ticker,
        "as_of": cutoff.isoformat(),
        "cutoff": cutoff.isoformat(),
        "industry": _v("industry"),
        "market_cap": _n("marketCap"),
        "market_cap_close_date": _v("marketCapCloseDate"),
        "enterprise_value": _n("enterpriseValue"),
        "enterprise_value_definition": ev_definition,
        "enterprise_value_claims": enterprise_value_claims,
        "enterprise_value_balance_sheet_date": _v("enterpriseValueBalanceSheetDate"),
        "ttm": ttm,
        "multiples": multiples,
        "forward": {
            "pe": _n("forwardPe"),
            "eps": _n("forwardEps"),
            "eps_currency": _v("forwardEpsCurrency"),
            "eps_fiscal_year_end": _v("forwardEpsFiscalYearEnd"),
            "analyst_count": _v("forwardEpsAnalystCount"),
            "captured_at": _v("forwardEpsCapturedAt"),
        },
        "estimated_ntm": {
            "pe": _n("estimatedNtmPe"),
            "eps": _n("estimatedNtmEps"),
            "basis": _v("estimatedNtmEpsBasis"),
            "currency": _v("estimatedNtmEpsCurrency"),
            "symbol": _v("estimatedNtmSymbol"),
            "captured_at": _v("estimatedNtmEpsCapturedAt"),
            "confirmed_at": _v("estimatedNtmEpsConfirmedAt"),
            "pe_as_of": _v("estimatedNtmPeAsOf"),
            "price_date": _v("estimatedNtmPriceDate"),
            "note": _v("estimatedNtmPeNote"),
        },
        "book_value": _n("bookValue"),
        "book_value_date": _v("bookValueDate"),
        "book_value_line": _v("bookValueLine"),
        "pe_basis": _v("peBasis"),
        "ffo": {"per_share": _n("ffoPerShare"), "basis": _v("ffoBasis"), "label": _v("ffoLabel")},
        "affo": {"per_share": _n("affoPerShare"), "basis": _v("affoBasis"), "label": _v("affoLabel")},
        "adjusted_ebitda": {
            "value": _n("adjustedEbitda"),
            "basis": _v("adjustedEbitdaBasis"),
            "period_end": _v("adjustedEbitdaPeriodEnd"),
            "label": _v("adjustedEbitdaLabel"),
        },
        "data_dates": {
            "market_cap_close_date": _v("marketCapCloseDate"),
            "enterprise_value_balance_sheet_date": _v("enterpriseValueBalanceSheetDate"),
            "ttm_revenue_window_end": ttm["revenue_window_end"],
            "ttm_ebit_window_end": ttm["ebit_window_end"],
            "ttm_ebitda_window_end": ttm["ebitda_window_end"],
            "ttm_eps_window_end": ttm["eps_window_end"],
            "book_value_date": _v("bookValueDate"),
            "forward_eps_fiscal_year_end": _v("forwardEpsFiscalYearEnd"),
            "estimated_ntm_pe_as_of": _v("estimatedNtmPeAsOf"),
        },
        "industry_context": body.get("industryContext"),
        "provenance": prov,
        "limitations": limitations,
        "scope": "post_freeze_comparison_only; never an input to the independent forecast or frozen valuation",
    }


def fetch_external_analyst_checks(  # pylint: disable=too-many-branches,too-many-statements
    http: CachedHttpClient,
    *,
    ticker: str,
    fmp_key: str,
    finnhub_key: str | None = None,
    skip_fmp: bool = False,
    as_of: datetime | None = None,
    equibles_client=None,
) -> dict:
    """Fetch available third-party analyst targets, ratings and forward estimates using existing provider keys."""
    warnings = []
    sources = []
    result: dict = {
        "ticker": ticker,
        "analyst_targets": None,
        "grades_consensus": None,
        "finnhub_recommendations": None,
        "analyst_estimates": None,
        "equibles_estimates": None,
        "equibles_valuation_multiples": None,
        "warnings": warnings,
        "sources": sources,
    }
    if skip_fmp:
        warnings.append("FMP plan quota/access unavailable during this run; FMP analyst targets/grades/estimates were skipped and not fabricated")
    try:
        if skip_fmp:
            raise ProviderError("skip_fmp requested")
        url = FMP_TARGET_URL + "?" + urllib.parse.urlencode({"symbol": ticker, "apikey": fmp_key})
        response = http.get(url)
        if response.status == 200:
            payload = response.json()
            item = payload[0] if isinstance(payload, list) and payload else {}
            result["analyst_targets"] = {
                "targetHigh": item.get("targetHigh"),
                "targetLow": item.get("targetLow"),
                "targetConsensus": item.get("targetConsensus"),
                "targetMedian": item.get("targetMedian"),
                "source_url": sanitize_url(response.url),
                "retrieved_at": response.retrieved_at.isoformat().replace("+00:00", "Z"),
                "sha256": response.sha256,
                "provider": "FMP",
            }
            sources.append(sanitize_url(response.url))
        else:
            warnings.append(f"FMP price-target status {response.status}")
    except (ProviderError, ValueError, KeyError, OSError) as exc:
        warnings.append(f"FMP price-target unavailable: {type(exc).__name__}: {exc}")
    try:
        if skip_fmp:
            raise ProviderError("skip_fmp requested")
        url = FMP_GRADES_URL + "?" + urllib.parse.urlencode({"symbol": ticker, "apikey": fmp_key})
        response = http.get(url)
        if response.status == 200:
            payload = response.json()
            item = payload[0] if isinstance(payload, list) and payload else {}
            result["grades_consensus"] = {
                "strongBuy": item.get("strongBuy"),
                "buy": item.get("buy"),
                "hold": item.get("hold"),
                "sell": item.get("sell"),
                "strongSell": item.get("strongSell"),
                "consensus": item.get("consensus"),
                "source_url": sanitize_url(response.url),
                "retrieved_at": response.retrieved_at.isoformat().replace("+00:00", "Z"),
                "sha256": response.sha256,
                "provider": "FMP",
            }
            sources.append(sanitize_url(response.url))
        else:
            warnings.append(f"FMP grades status {response.status}")
    except (ProviderError, ValueError, KeyError, OSError) as exc:
        warnings.append(f"FMP grades unavailable: {type(exc).__name__}: {exc}")
    try:
        if skip_fmp:
            raise ProviderError("skip_fmp requested")
        url = FMP_ESTIMATES_URL + "?" + urllib.parse.urlencode({"symbol": ticker, "period": "annual", "limit": 5, "apikey": fmp_key})
        response = http.get(url)
        if response.status == 200:
            payload = response.json()
            result["analyst_estimates"] = {
                "rows": payload[:5] if isinstance(payload, list) else [],
                "source_url": sanitize_url(response.url),
                "retrieved_at": response.retrieved_at.isoformat().replace("+00:00", "Z"),
                "sha256": response.sha256,
                "provider": "FMP",
            }
            sources.append(sanitize_url(response.url))
        else:
            warnings.append(f"FMP analyst estimates status {response.status}")
    except (ProviderError, ValueError, KeyError, OSError) as exc:
        warnings.append(f"FMP analyst estimates unavailable: {type(exc).__name__}: {exc}")
    if finnhub_key:
        try:
            url = FINNHUB_RECOMMENDATION_URL + "?" + urllib.parse.urlencode({"symbol": ticker, "token": finnhub_key})
            response = http.get(url)
            if response.status == 200:
                payload = response.json()
                result["finnhub_recommendations"] = {
                    "rows": payload[:3] if isinstance(payload, list) else [],
                    "source_url": sanitize_url(response.url),
                    "retrieved_at": response.retrieved_at.isoformat().replace("+00:00", "Z"),
                    "sha256": response.sha256,
                    "provider": "Finnhub",
                }
                sources.append(sanitize_url(response.url))
            else:
                warnings.append(f"Finnhub recommendation status {response.status}")
        except (ProviderError, ValueError, KeyError, OSError) as exc:
            warnings.append(f"Finnhub recommendation unavailable: {type(exc).__name__}: {exc}")
    else:
        warnings.append("Finnhub key not configured; recommendations not fetched")
    # Equibles analyst estimates: fetched only inside the post-freeze external comparison stage.
    try:
        from ..analysis.equibles import (  # pylint: disable=import-outside-toplevel
            build_external_analyst_checks_from_estimates,
            normalise_analyst_estimates,
            response_provenance,
        )
        from ..data.equibles import EquiblesClient  # pylint: disable=import-outside-toplevel

        client = equibles_client or EquiblesClient(http)
        offline_transport = isinstance(getattr(http, "transport", None), OfflineTransport)
        remaining = client.remaining_budget() if client.configured and not offline_transport else None
        if not client.configured:
            warnings.append("Equibles API key not configured or provider disabled; Equibles analyst estimates not fetched")
        elif remaining is not None and remaining <= 0:
            warnings.append("Equibles local daily budget exhausted; analyst estimates not fetched")
        else:
            response = client.analyst_estimates(ticker, as_of=as_of, limit=100)
            payload = response.json()
            provenance = response_provenance(response)
            estimates = normalise_analyst_estimates(payload, provenance, as_of=as_of or datetime.now(UTC))
            checks = build_external_analyst_checks_from_estimates(estimates, ticker=ticker)
            checks["provenance"] = provenance
            result["equibles_estimates"] = checks
            if checks.get("available"):
                sources.append(provenance.get("source_url") or sanitize_url(response.url))
                if result.get("analyst_estimates") is None:
                    rows = [{**row, "provider": "Equibles"} for row in (estimates.get("annual_revenue") or []) + (estimates.get("annual_eps") or [])]
                    result["analyst_estimates"] = {
                        "rows": rows,
                        "source_url": provenance.get("source_url"),
                        "retrieved_at": provenance.get("retrieved_at"),
                        "sha256": provenance.get("sha256"),
                        "provider": "Equibles",
                    }
            else:
                warnings.append("Equibles analyst estimates returned no eligible forward rows")
    except Exception as exc:  # pylint: disable=broad-except
        warnings.append(f"Equibles analyst estimates unavailable: {type(exc).__name__}: {str(exc)[:200]}")
    # Equibles valuation multiples: post-freeze comparison context only. This
    # fetch deliberately lives here (never in acquisition or forecast paths)
    # and obeys the same configured/budget/offline guards as the estimates.
    try:
        from ..analysis.equibles import response_provenance  # pylint: disable=import-outside-toplevel
        from ..data.equibles import EquiblesClient  # pylint: disable=import-outside-toplevel

        multiples_client = equibles_client or EquiblesClient(http)
        offline_transport = isinstance(getattr(http, "transport", None), OfflineTransport)
        multiples_remaining = multiples_client.remaining_budget() if multiples_client.configured and not offline_transport else None
        if not multiples_client.configured:
            warnings.append("Equibles valuation multiples unavailable: API key not configured")
        elif multiples_remaining is not None and multiples_remaining <= 0:
            warnings.append("Equibles valuation multiples skipped: local daily budget exhausted")
        else:
            multiples_response = multiples_client.valuation_multiples(ticker)
            result["equibles_valuation_multiples"] = normalise_equibles_valuation_multiples(
                multiples_response.json(),
                response_provenance(multiples_response),
                ticker=ticker,
                as_of=as_of,
            )
    except Exception as exc:  # pylint: disable=broad-except
        warnings.append(f"Equibles valuation multiples unavailable: {type(exc).__name__}: {str(exc)[:200]}")
    return result


def compare_frozen_to_external(*, frozen_valuation: dict, external: dict, currency: str = "USD") -> dict:
    """Compare external analyst conclusions against a frozen independent valuation without modifying it."""
    if not verify_frozen_valuation(frozen_valuation):
        raise ProviderError("frozen valuation fingerprint verification failed before external comparison")
    payload = frozen_valuation.get("payload", {})
    if payload.get("authoritative") is False:
        return {
            "frozen_fingerprint": frozen_valuation["fingerprint"],
            "frozen_verification": True,
            "currency": currency,
            "status": "withheld",
            "difference": {"external_target_consensus": (external.get("analyst_targets") or {}).get("targetConsensus")},
            "withhold_reasons": payload.get("withhold_reasons", []),
            "external_sources": external.get("sources", []),
        }
    internal_value = payload.get("base_value_per_share", payload.get("value_per_share"))
    if internal_value is None:
        raise ProviderError("frozen valuation payload lacks value_per_share/base_value_per_share")
    targets = external.get("analyst_targets") or {}
    consensus = targets.get("targetConsensus")
    median = targets.get("targetMedian")
    difference = None
    if consensus is not None and float(consensus) > 0:
        difference = {
            "external_target_consensus": float(consensus),
            "external_target_median": float(median) if median is not None else None,
            "internal_value_per_share": float(internal_value),
            "internal_vs_external_pct": (float(internal_value) / float(consensus) - 1.0) * 100.0,
            "difference_per_share": float(internal_value) - float(consensus),
            "direction": "internal_above_external" if float(internal_value) > float(consensus) else "internal_below_external",
        }
    else:
        difference = {
            "external_target_consensus": None,
            "internal_value_per_share": float(internal_value),
            "note": "External analyst target consensus unavailable; difference not computed.",
        }
    estimates = external.get("analyst_estimates") or {}
    estimate_rows = estimates.get("rows") if isinstance(estimates.get("rows"), list) else []
    grades = external.get("grades_consensus") or {}
    explanation = {
        "rule": "External targets/ratings are revealed only after the independent valuation is frozen; the frozen payload is not changed.",
        "observable_differences": [
            "External target methodology is not disclosed with this data feed; differences may reflect different revenue growth, margin, WACC, terminal growth, dilution or scenario assumptions.",
            "Internal valuation uses cited evidence, deterministic formulas, explicit scenario paths and disclosed limitations; external consensus is a market expectation snapshot, not a truth claim.",
            "If internal and external differ materially, inspect growth/margin/WACC/terminal assumptions and timing of data; no automatic adjustment is applied to the frozen valuation.",
        ],
        "external_grades_consensus": grades.get("consensus"),
        "external_estimate_rows": len(estimate_rows),
        "data_limitations": [*external.get("warnings", []), "Third-party target methodology/underlying models are not available; comparison is at the target/rating level only."],
    }
    return {
        "frozen_fingerprint": frozen_valuation["fingerprint"],
        "internal_value_preserved": True,
        "frozen_verification": True,
        "currency": currency,
        "difference": difference,
        "explanation": explanation,
        "external_sources": external.get("sources", []),
    }


def acquire_and_compare_crosschecks(
    *,
    internal_valuations: dict[str, dict],
    tickers: dict[str, str],
    http: CachedHttpClient,
    fmp_key: str,
    finnhub_key: str | None,
    as_of: datetime,
    save_path: Path | None = None,
) -> dict:
    """Freeze every internal valuation first, then fetch external analyst data and compare."""
    frozen = {}
    for company_id, internal in internal_valuations.items():
        frozen[company_id] = freeze_valuation(internal, as_of=as_of)
    comparisons = {}
    raw_external = {}
    for company_id, ticker in tickers.items():
        external = fetch_external_analyst_checks(http, ticker=ticker, fmp_key=fmp_key, finnhub_key=finnhub_key, as_of=as_of)
        raw_external[company_id] = external
        if company_id in frozen:
            comparisons[company_id] = compare_frozen_to_external(frozen_valuation=frozen[company_id], external=external)
    payload = {
        "snapshot_version": 1,
        "as_of": as_of.isoformat().replace("+00:00", "Z"),
        "freeze_order": "all internal valuations frozen before any external analyst data fetched/revealed",
        "frozen_valuations": frozen,
        "raw_external": raw_external,
        "comparisons": comparisons,
        "required_data_subscriptions_before_purchase": [
            "No new subscription purchased. Existing FMP/Finnhub configured keys used where endpoints permitted; Finnhub price-target endpoint returned access denial on current plan and was not purchased.",
            "Full analyst model transparency (detailed target methodology/estimates) is not available from current feeds; subscription only if budgeted and decision-critical.",
        ],
    }
    if save_path is not None:
        save_path.parent.mkdir(parents=True, exist_ok=True)
        save_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return payload
