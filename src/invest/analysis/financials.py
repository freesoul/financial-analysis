# pylint: disable=unsupported-assignment-operation,unsubscriptable-object
"""Financial statement acquisition, annual/interim reconciliation, FX/ADR translation and claim completeness."""

# ruff: noqa: E501
# pylint: disable=line-too-long

from __future__ import annotations

import html
import re
from datetime import date, datetime

from ..config import env
from ..data.fred import FredClient
from ..data.http import CachedHttpClient
from ..data.providers import FmpClient
from ..data.sec import SecCompanySnapshot, SecEdgarClient
from ..errors import ProviderError, ValidationError
from ..valuation.data import METRIC_TAGS, _raw_fact_records, _to_millions, extract_annual_history, extract_sec_company_inputs, infer_reporting_currency

FX_SERIES = {
    ("EUR", "USD"): ("DEXUSEU", "multiply", "USD per EUR"),
    ("DKK", "USD"): ("DEXDNUS", "divide", "DKK per USD"),
    ("TWD", "USD"): ("DEXTAUS", "divide", "TWD per USD"),
    ("JPY", "USD"): ("DEXJPUS", "divide", "JPY per USD"),
    ("GBP", "USD"): ("DEXUSUK", "multiply", "USD per GBP"),
    ("CHF", "USD"): ("DEXSZUS", "divide", "CHF per USD"),
    ("CAD", "USD"): ("DEXCAUS", "divide", "CAD per USD"),
    ("CNY", "USD"): ("DEXCHUS", "divide", "CNY per USD"),
    ("AUD", "USD"): ("DEXUSAL", "multiply", "USD per AUD"),
}
SIMPLE_RATIOS = (1.0, 2.0, 3.0, 4.0, 5.0, 8.0, 10.0, 20.0)


def _m(value) -> float | None:
    if value is None:
        return None
    try:
        return float(value) / 1_000_000.0
    except (TypeError, ValueError):
        return None


def _ratio(a, b):
    try:
        a = float(a)
        b = float(b)
    except (TypeError, ValueError):
        return None
    return a / b if b else None


def _safe_call(fn, *args, **kwargs) -> tuple[dict | None, dict | None]:
    try:
        payload = fn(*args, **kwargs)
        return payload, None
    except (ProviderError, ValidationError, ValueError, KeyError, OSError) as exc:
        return None, {"error": f"{type(exc).__name__}: {exc}"}


def _fetch_fmp_statements(ticker: str, http: CachedHttpClient, _as_of: datetime, *, refresh: bool = False, allow_fmp: bool = True) -> dict:
    result = {"income_annual": None, "balance_annual": None, "cashflow_annual": None, "income_quarterly": None, "errors": {}}
    if not allow_fmp:
        result["errors"]["fmp_skipped"] = {"error": "FMP quota/access unavailable earlier in run; alternative SEC/EODHD acquisition used"}
        return result
    fmp = FmpClient(http, env("FMP_API_KEY"))
    del refresh  # cache bypass is handled by the HTTP client configuration; endpoint provenance is recorded.
    for key, fn, kwargs in (
        ("income_annual", fmp.income_statement, {"limit": 5}),
        ("balance_annual", fmp.balance_sheet, {"limit": 3}),
        ("cashflow_annual", fmp.cash_flow, {"limit": 5}),
        ("income_quarterly", fmp.income_statement, {"limit": 12, "period": "quarter"}),
    ):
        payload, error = _safe_call(fn, ticker, **kwargs)
        if error:
            result["errors"][key] = error
        else:
            result[key] = payload
    return result


def _latest_row(payload: dict | None, as_of: datetime) -> dict | None:
    if not payload or not payload.get("rows"):
        return None
    rows = [row for row in payload["rows"] if row.get("date") and str(row["date"]) <= as_of.date().isoformat()]
    rows.sort(key=lambda row: str(row.get("date")), reverse=True)
    return rows[0] if rows else None


def _quarters(payload: dict | None, as_of: datetime) -> list[dict]:
    if not payload or not payload.get("rows"):
        return []
    rows = [row for row in payload["rows"] if row.get("date") and str(row["date"]) <= as_of.date().isoformat()]
    rows.sort(key=lambda row: str(row.get("date")), reverse=True)
    return rows


def _apply_fmp_fallbacks(actuals: dict, balance: dict | None, cashflow: dict | None, income_annual: dict | None, market: dict) -> list[dict]:  # pylint: disable=too-many-branches
    """Attempt alternative source acquisition for missing/stale claims and anchors; returns provenance log."""
    log: list[dict] = []
    statuses = actuals.setdefault("claim_statuses", {})

    def _fill(actual_key: str, alt_value, *, source: str, status_key: str | None = None, zero_valid: bool = True) -> None:
        value = _m(alt_value)
        if value is None and not zero_valid:
            return
        if value is None:
            return
        status = "verified_fmp_alternative_zero" if value == 0 else "verified_fmp_alternative"
        actuals[actual_key] = value
        statuses[status_key or actual_key] = status
        log.append({"field": actual_key, "value_m": value, "source": source, "status": status})

    if balance:
        if actuals.get("cash_and_equivalents") is None:
            _fill("cash_and_equivalents", balance.get("cash_and_equivalents"), source="FMP balance sheet")
        if (actuals.get("short_term_investments") is None or statuses.get("short_term_investments") in {"missing_unresolved", "missing_immaterial"}) and balance.get(
            "short_term_investments"
        ) is not None:
            _fill("short_term_investments", balance.get("short_term_investments"), source="FMP balance sheet")
            if actuals.get("cash_and_equivalents") is not None:
                actuals["cash_and_investments"] = float(actuals["cash_and_equivalents"]) + float(actuals.get("short_term_investments", 0.0))
        if actuals.get("total_debt") is None:
            _fill("total_debt", balance.get("total_debt"), source="FMP balance sheet")
        if (actuals.get("preferred_stock") is None or statuses.get("preferred_stock") in {"missing_unresolved", "missing_immaterial"}) and balance.get("preferred_stock") is not None:
            _fill("preferred_stock", balance.get("preferred_stock"), source="FMP balance sheet")
        if (actuals.get("minority_interest") is None or statuses.get("minority_interest") in {"missing_unresolved", "missing_immaterial"}) and balance.get("minority_interest") is not None:
            _fill("minority_interest", balance.get("minority_interest"), source="FMP balance sheet")
        if (actuals.get("operating_lease_liabilities") is None or statuses.get("operating_lease_liabilities") in {"missing_unresolved", "missing_immaterial"}) and balance.get(
            "operating_lease_liabilities"
        ) is not None:
            _fill("operating_lease_liabilities", balance.get("operating_lease_liabilities"), source="FMP balance sheet")
        if (actuals.get("finance_lease_liabilities") is None or statuses.get("finance_lease_liabilities") in {"missing_unresolved", "missing_immaterial"}) and balance.get(
            "finance_lease_liabilities"
        ) is not None:
            _fill("finance_lease_liabilities", balance.get("finance_lease_liabilities"), source="FMP balance sheet")
        if actuals.get("stockholders_equity") is None:
            _fill("stockholders_equity", balance.get("total_stockholders_equity"), source="FMP balance sheet")
        long_term_investments = balance.get("long_term_investments")
        if long_term_investments is None:
            long_term_investments = balance.get("other_long_term_investments")
        if long_term_investments is not None and actuals.get("nonoperating_assets") is None:
            _fill("nonoperating_assets", long_term_investments, source="FMP balance sheet", status_key="nonoperating_assets")
    if cashflow:
        if actuals.get("depreciation_amortization") is None:
            _fill("depreciation_amortization", cashflow.get("depreciation_amortization"), source="FMP cash flow")
        if actuals.get("capex") is None:
            capex = cashflow.get("capital_expenditure")
            if capex is not None:
                _fill("capex", abs(float(capex)), source="FMP cash flow")
        if actuals.get("operating_cash_flow") is None:
            _fill("operating_cash_flow", cashflow.get("operating_cash_flow"), source="FMP cash flow")
        if actuals.get("sbc") is None:
            _fill("sbc", cashflow.get("stock_based_compensation"), source="FMP cash flow")
    if income_annual:
        if actuals.get("shares_outstanding") is None and actuals.get("diluted_shares") is None and income_annual.get("shares_diluted_m") is not None:
            actuals["diluted_shares"] = float(income_annual["shares_diluted_m"])
            actuals["share_basis"] = "fmp_income_statement_diluted"
            log.append({"field": "diluted_shares", "value_m": actuals["diluted_shares"], "source": "FMP income statement", "status": "verified_fmp_alternative"})
        if actuals.get("cash_tax_rate") is None:
            tax_rate = _ratio(income_annual.get("income_tax_expense"), income_annual.get("pretax_income"))
            if tax_rate is not None and 0 <= tax_rate <= 0.6:
                actuals["cash_tax_rate"] = tax_rate
                log.append({"field": "cash_tax_rate", "value_m": tax_rate, "source": "FMP income statement tax/pretax", "status": "derived_fmp_alternative"})
    if (actuals.get("diluted_shares") is None or actuals.get("shares_outstanding") is None) and market.get("market_cap") and market.get("price"):
        implied = float(market["market_cap"]) / 1_000_000.0 / float(market["price"])
        if implied > 0:
            actuals["diluted_shares"] = implied
            actuals["share_basis"] = "market_cap_over_price_fallback"
            log.append({"field": "diluted_shares", "value_m": implied, "source": "FMP market cap / price", "status": "derived_market_cap_fallback"})
    return log


def _reconcile_statements(actuals: dict, fmp: dict, as_of: datetime) -> dict:
    income = _latest_row(fmp.get("income_annual"), as_of)
    balance = _latest_row(fmp.get("balance_annual"), as_of)
    cashflow = _latest_row(fmp.get("cashflow_annual"), as_of)
    checks = []
    comparison = {
        "fmp_income_date": income.get("date") if income else None,
        "fmp_balance_date": balance.get("date") if balance else None,
        "fmp_cashflow_date": cashflow.get("date") if cashflow else None,
        "fmp_reported_currency": income.get("reported_currency") if income else None,
        "rows": [],
    }

    def _add(name, sec_value, fmp_value, tolerance=0.05):
        try:
            sec_f = float(sec_value) if sec_value is not None else None
            fmp_f = _m(fmp_value)
        except (TypeError, ValueError):
            sec_f = fmp_f = None
        diff = _ratio((sec_f - fmp_f), abs(sec_f)) if sec_f is not None and fmp_f is not None and sec_f != 0 else None
        status = "unavailable" if sec_f is None or fmp_f is None else ("pass" if abs(diff or 0.0) <= tolerance else "warning")
        comparison["rows"].append({"metric": name, "sec_m": sec_f, "fmp_m": fmp_f, "relative_difference": diff, "status": status})
        checks.append({"metric": name, "status": status, "relative_difference": diff})

    if income:
        _add("revenue", actuals.get("revenue"), income.get("revenue"))
        _add("operating_income", actuals.get("operating_income"), income.get("operating_income"))
        _add("net_income", actuals.get("net_income"), income.get("net_income"))
    if cashflow:
        capex = cashflow.get("capital_expenditure")
        _add("capex", actuals.get("capex"), abs(float(capex)) if capex is not None else None)
        _add("depreciation_amortization", actuals.get("depreciation_amortization"), cashflow.get("depreciation_amortization"))
    comparison["annual_period_compatible"] = bool(
        not income or not actuals.get("_annual_report_date") or abs((date.fromisoformat(str(income.get("date"))) - date.fromisoformat(str(actuals["_annual_report_date"]))).days) <= 45
    )
    comparison["checks"] = checks
    comparison["warnings"] = [row for row in checks if row["status"] == "warning"]
    return comparison


def _interim_ttm(fmp: dict, actuals: dict, as_of: datetime, annual_report_date: str | None) -> dict:
    quarters = _quarters(fmp.get("income_quarterly"), as_of)
    status: dict = {"available": False, "quarter_count": len(quarters), "latest_quarter": None, "ttm": None, "reconciliation": []}
    if not quarters:
        status["reason"] = "no_quarterly_income_statement_available"
        return status
    latest = quarters[0]
    status["available"] = True
    status["latest_quarter"] = {k: latest.get(k) for k in ("date", "fiscal_year", "period", "reported_currency", "revenue", "operating_income", "net_income", "shares_diluted_m")}
    status["latest_quarter"]["revenue_m"] = _m(latest.get("revenue"))
    status["latest_quarter"]["operating_income_m"] = _m(latest.get("operating_income"))
    status["latest_quarter"]["net_income_m"] = _m(latest.get("net_income"))
    yoy_base = quarters[4] if len(quarters) >= 5 else None
    if yoy_base:
        status["latest_quarter"]["revenue_yoy"] = _ratio((latest.get("revenue") or 0) - (yoy_base.get("revenue") or 0), yoy_base.get("revenue"))
        status["latest_quarter"]["operating_income_yoy"] = _ratio((latest.get("operating_income") or 0) - (yoy_base.get("operating_income") or 0), yoy_base.get("operating_income"))
    # Require four consecutive quarters (approx 365 days) without gaps.
    if len(quarters) >= 4:
        dates = [date.fromisoformat(str(row["date"])) for row in quarters[:4]]
        if 300 <= (dates[0] - dates[-1]).days <= 430:
            ttm = {}
            for field in ("revenue", "operating_income", "net_income", "pretax_income", "income_tax_expense", "interest_expense"):
                values = [row.get(field) for row in quarters[:4]]
                ttm[field] = sum(float(v) for v in values if v is not None) if all(v is not None for v in values) else None
                ttm[f"{field}_m"] = _m(ttm[field]) if ttm[field] is not None else None
            ttm["period_start"] = str(quarters[3]["date"])
            ttm["period_end"] = str(quarters[0]["date"])
            status["ttm"] = ttm
            for field in ("revenue", "operating_income", "net_income"):
                sec_val = actuals.get(field)
                ttm_val = ttm.get(f"{field}_m")
                diff = _ratio((ttm_val - float(sec_val)), abs(float(sec_val))) if sec_val is not None and ttm_val is not None and sec_val else None
                status["reconciliation"].append({"metric": field, "annual_anchor_m": sec_val, "ttm_m": ttm_val, "relative_difference": diff})
    # Decide whether TTM is newer than the annual anchor and should replace income anchors.
    if status.get("ttm") and annual_report_date and latest.get("date"):
        age = (date.fromisoformat(str(latest["date"])) - date.fromisoformat(str(annual_report_date))).days
        status["latest_quarter_days_after_annual"] = age
        status["ttm_supersedes_annual"] = age > 60
        status["ttm_days_after_annual"] = (date.fromisoformat(status["ttm"]["period_end"]) - date.fromisoformat(str(annual_report_date))).days
    return status


def _resolve_fx(reporting_currency: str, valuation_currency: str, http: CachedHttpClient, as_of: datetime) -> dict:
    if reporting_currency == valuation_currency:
        return {"rate": 1.0, "reporting_per_valuation": 1.0, "source": "same_currency", "status": "verified"}
    key = (reporting_currency, valuation_currency)
    if key not in FX_SERIES:
        raise ValidationError(f"unsupported FX translation {reporting_currency}->{valuation_currency}")
    series_id, operation, label = FX_SERIES[key]
    try:
        client = FredClient(http, env("FRED_API_KEY"))
        observed, meta = client.observations(
            series_id,
            observation_end=as_of.date().isoformat(),
            realtime_start=as_of.date().isoformat(),
            realtime_end=as_of.date().isoformat(),
            limit=5,
            sort_order="desc",
        )
        rows = observed.get("observations", [])
        if not rows or rows[0].get("value") is None:
            raise ProviderError("FRED FX series returned no observations")
        value = float(rows[0]["value"])
        reporting_per_valuation = 1.0 / value if operation == "multiply" else value
        return {
            "rate": value,
            "reporting_per_valuation": reporting_per_valuation,
            "operation": operation,
            "label": label,
            "series_id": series_id,
            "observation_date": rows[0].get("date"),
            "source_url": meta.get("source_url"),
            "retrieved_at": meta.get("retrieved_at"),
            "sha256": meta.get("sha256"),
            "source": f"FRED {series_id}",
            "status": "verified",
        }
    except (ProviderError, ValidationError, ValueError, KeyError, OSError) as exc:
        raise ValidationError(f"unable to obtain FX rate {reporting_currency}->{valuation_currency}: {exc}") from exc


def _extract_cover_share_info(sec: SecEdgarClient, cik: str, annual: dict) -> dict:  # pylint: disable=too-many-locals
    """Best-effort share-count and ADS-ratio extraction from the latest annual filing cover page."""
    result = {"shares_m": None, "shares_source": None, "ads_ratio": None, "ads_ratio_source": None, "warning": None}
    try:
        raw, response = sec.fetch_filing_document(cik, annual.get("accession") or "", annual.get("primary_document") or "")
        text = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else str(raw)

        text = re.sub(r"<[^>]+>", " ", text)
        text = html.unescape(text).replace("\xa0", " ")
        text = re.sub(r"\s+", " ", text)[:120000]
        class_values = [float(v.replace(",", "")) for v in re.findall(r"Class\s+(?:[A-Z][A-Za-z0-9-]*\s+)*common stock\s+([\d,]{6,})", text, flags=re.IGNORECASE)]
        class_values = [v for v in class_values if v >= 1_000]
        if class_values:
            result["shares_m"] = sum(class_values) / 1_000_000.0
            result["shares_source"] = "annual filing cover class share table"
        else:
            single = re.findall(r"(?:there were|were)\s+([\d,]{6,})\s+(?:shares of\s+)?(?:common stock|ordinary shares|shares)\s+(?:outstanding|issued)", text, flags=re.IGNORECASE)
            single_vals = [float(v.replace(",", "")) for v in single if float(v.replace(",", "")) >= 1_000_000]
            if single_vals:
                result["shares_m"] = max(single_vals) / 1_000_000.0
                result["shares_source"] = "annual filing cover sentence"
        ads_match = re.search(
            r"(?:ADS|American Depositary Shares?)[^.]{0,140}?(?:represents?|equal to|equals)\s+(one|two|three|four|five|six|seven|eight|nine|ten|\d+(?:\.\d+)?)\s+(?:ordinary shares?|shares?)",
            text,
            flags=re.IGNORECASE,
        )
        if ads_match:
            word_map = {"one": 1.0, "two": 2.0, "three": 3.0, "four": 4.0, "five": 5.0, "six": 6.0, "seven": 7.0, "eight": 8.0, "nine": 9.0, "ten": 10.0}
            token = ads_match.group(1).lower()
            result["ads_ratio"] = float(token) if token.replace(".", "", 1).isdigit() else word_map.get(token)
            result["ads_ratio_source"] = "annual filing ADS ratio disclosure"
        result["locator"] = f"{annual.get('form')} {annual.get('accession')} {annual.get('primary_document')} retrieved {getattr(response, 'retrieved_at', '')}"
    except (ProviderError, ValidationError, ValueError, KeyError, OSError) as exc:
        result["warning"] = f"cover share extraction failed: {type(exc).__name__}: {exc}"
    return result


def _resolve_ads_ratio(actuals: dict, market: dict, ads_hint: float | None = None) -> dict:
    if ads_hint and ads_hint > 0:
        return {"ratio": float(ads_hint), "status": "verified_from_annual_filing_cover_ads_disclosure", "confidence": "high", "source": "annual filing cover ADS ratio disclosure"}
    market_cap = market.get("market_cap")
    price = market.get("price")
    sec_shares = actuals.get("shares_outstanding") or actuals.get("diluted_shares")
    if not market_cap or not price or not sec_shares:
        return {"ratio": 1.0, "status": "fallback_one_no_market_cross_check", "confidence": "low"}
    implied_listed_shares_m = float(market_cap) / 1_000_000.0 / float(price)
    raw_ratio = float(sec_shares) / implied_listed_shares_m if implied_listed_shares_m else None
    if raw_ratio is None:
        return {"ratio": 1.0, "status": "fallback_one_no_market_cross_check", "confidence": "low"}
    best = min(SIMPLE_RATIOS, key=lambda r: abs(r - raw_ratio) / r)
    rel_error = abs(best - raw_ratio) / best
    if rel_error <= 0.12:
        return {
            "ratio": best,
            "raw_ratio_estimate": raw_ratio,
            "implied_listed_shares_m": implied_listed_shares_m,
            "relative_error_to_simple_ratio": rel_error,
            "status": "estimated_from_sec_shares_vs_market_cap_and_price",
            "confidence": "medium" if rel_error <= 0.05 else "low",
        }
    return {
        "ratio": 1.0,
        "raw_ratio_estimate": raw_ratio,
        "implied_listed_shares_m": implied_listed_shares_m,
        "status": "unresolved_ads_ratio_mismatch_default_one",
        "confidence": "low",
        "warning": "SEC share count and market-cap/price ratio did not reconcile to a simple ADS ratio; default 1:1 used and disclosed",
    }


def _subsequent_filings(submissions: dict, annual_report_date: str | None, as_of: datetime) -> list[dict]:
    snapshot = SecCompanySnapshot({"cik": submissions.get("cik") or "", "submissions": submissions})
    rows = []
    cutoff = annual_report_date or "0000-00-00"
    for filing in snapshot.filings:
        if filing.accepted_at > as_of or filing.filing_date <= date.fromisoformat(cutoff):
            continue
        if filing.form not in {"8-K", "6-K", "10-Q", "10-K", "20-F"}:
            continue
        rows.append(
            {
                "form": filing.form,
                "filing_date": filing.filing_date.isoformat(),
                "accepted_at": filing.accepted_at.isoformat().replace("+00:00", "Z"),
                "accession": filing.accession,
                "primary_document": filing.primary_document,
                "items": filing.items or "",
                "document": filing.primary_document or "",
            }
        )
    rows.sort(key=lambda item: (item["filing_date"], item["accepted_at"], item["accession"]), reverse=True)
    return rows[:20]


def _sec_period_record(facts: dict, metric: str, *, min_days: int, max_days: int, as_of: datetime, end_near: date | None = None, end_before: date | None = None) -> dict | None:

    best = None
    for taxonomy, tag in METRIC_TAGS.get(metric, []):
        for record in _raw_fact_records(facts, taxonomy, tag, "USD"):
            if record.get("form") != "10-Q" or not record.get("start") or not record.get("end"):
                continue
            try:
                filed = date.fromisoformat(str(record["filed"]))
                end = date.fromisoformat(str(record["end"]))
                start = date.fromisoformat(str(record["start"]))
            except ValueError:
                continue
            if filed > as_of.date() or end > as_of.date():
                continue
            days = (end - start).days
            if not min_days <= days <= max_days:
                continue
            if end_near is not None and abs((end - end_near).days) > 45:
                continue
            if end_before is not None and end <= end_before:
                continue
            key = (end, filed, tag)
            if best is None or key > best[0]:
                best = (key, record, days, start, end, filed)
    if best is None:
        return None
    _, record, days, start, end, filed = best
    return {"value": _to_millions(record, "USD", "flow"), "start": start, "end": end, "days": days, "filed": filed, "tag": record.get("unit")}


def _sec_interim_ttm(facts: dict, actuals: dict, annual_report_date: str | None, as_of: datetime, reporting_currency: str) -> dict:
    """Build latest 10-Q quarter/YTD and annual+YTD bridge TTM from SEC companyfacts (no FMP dependency)."""
    status: dict = {"available": False, "source": "SEC companyfacts 10-Q bridge", "quarter_count": None, "latest_quarter": None, "ttm": None, "reconciliation": []}
    if reporting_currency.upper() != "USD":
        status["reason"] = "SEC 10-Q XBRL bridge implemented for USD reporters; foreign private issuer uses 20-F/6-K evidence path"
        return status
    if not annual_report_date:
        status["reason"] = "annual report date unavailable"
        return status
    annual_end = date.fromisoformat(str(annual_report_date))
    # Latest quarterly or YTD current-year record must be after the annual period end.
    ytd = _sec_period_record(facts, "revenue", min_days=60, max_days=300, as_of=as_of, end_before=annual_end)
    if ytd is None:
        status["reason"] = "no 10-Q revenue record after latest annual period"
        return status
    current_end, current_days = ytd["end"], ytd["days"]
    prior_end = date(current_end.year - 1, current_end.month, min(current_end.day, 28))
    prior_ytd = _sec_period_record(facts, "revenue", min_days=max(30, current_days - 35), max_days=current_days + 35, as_of=as_of, end_near=prior_end)
    if prior_ytd is None:
        status["reason"] = "prior-year comparative 10-Q YTD record unavailable for annual+YTD TTM bridge"
        status["latest_ytd"] = {"period_end": current_end.isoformat(), "days": current_days, "revenue_m": ytd["value"]}
        return status
    ttm_metrics = {}
    reconciliation = []
    for metric in ("revenue", "operating_income", "net_income", "pretax_income", "income_tax_expense", "cash_taxes_paid"):
        cur = _sec_period_record(facts, metric, min_days=max(30, current_days - 35), max_days=current_days + 35, as_of=as_of, end_near=current_end)
        prev = _sec_period_record(facts, metric, min_days=max(30, current_days - 35), max_days=current_days + 35, as_of=as_of, end_near=prior_end)
        annual_value = actuals.get(metric)
        if cur is None or prev is None or annual_value is None:
            ttm_metrics[f"{metric}_m"] = None
            continue
        ttm_value = float(annual_value) + float(cur["value"]) - float(prev["value"])
        ttm_metrics[f"{metric}_m"] = ttm_value
        if metric in {"revenue", "operating_income", "net_income"}:
            diff = (ttm_value - float(annual_value)) / abs(float(annual_value)) if annual_value else None
            reconciliation.append({"metric": metric, "annual_anchor_m": annual_value, "ttm_m": ttm_value, "relative_difference": diff, "ytd_current_m": cur["value"], "ytd_prior_m": prev["value"]})
    if not ttm_metrics.get("revenue_m"):
        status["reason"] = "10-Q annual+YTD bridge incomplete"
        return status
    ttm_metrics["period_start"] = f"TTM ending {current_end.isoformat()}"
    ttm_metrics["period_end"] = current_end.isoformat()
    ttm_metrics["bridge_formula"] = "latest annual FY value + current-year YTD 10-Q - prior-year YTD 10-Q"
    latest_q = _sec_period_record(facts, "revenue", min_days=60, max_days=120, as_of=as_of, end_near=current_end) or _sec_period_record(
        facts, "revenue", min_days=60, max_days=120, as_of=as_of, end_before=annual_end
    )
    status.update(
        {
            "available": True,
            "latest_ytd": {"period_end": current_end.isoformat(), "days": current_days, "revenue_m": ytd["value"]},
            "latest_quarter": {"date": latest_q["end"].isoformat() if latest_q else None, "revenue_m": latest_q["value"] if latest_q else None, "days": latest_q["days"] if latest_q else None},
            "ttm": ttm_metrics,
            "reconciliation": reconciliation,
            "ttm_supersedes_annual": True,
            "ttm_days_after_annual": (current_end - annual_end).days,
            "note": "SEC 10-Q annual+YTD bridge used because FMP quarterly statements were unavailable/restricted; quarterly standalone YoY may be incomplete but TTM income anchors and balance-sheet facts are updated from latest 10-Q.",
        }
    )
    return status


def acquire_financial_package(
    *,
    ticker: str,
    cik: str,
    identity_name: str,
    market: dict,
    http: CachedHttpClient,
    as_of: datetime,
    exchange: str | None = None,
    reporting_currency_override: str | None = None,
    refresh: bool = False,
    allow_fmp: bool = True,
) -> dict:
    """Acquire annual/interim SEC and FMP financials, reconcile them, translate FX/ADS and assess claim gaps."""
    _ = identity_name
    sec = SecEdgarClient(http)
    facts, facts_response = sec.fetch_companyfacts(cik)
    submissions, submissions_response = sec.fetch_submissions(cik)
    inferred_currency = infer_reporting_currency(facts)
    reporting_currency = (reporting_currency_override or inferred_currency or (market.get("currency") or "USD")).upper()
    inputs = extract_sec_company_inputs(
        company_id=ticker.lower(),
        ticker=ticker.upper(),
        cik=cik,
        reporting_currency=reporting_currency,
        as_of=as_of,
        http=http,
    )
    actuals = inputs["actuals"]
    annual_report_date = inputs["annual_filing"]["report_date"]
    actuals["_annual_report_date"] = annual_report_date
    history = extract_annual_history({"facts": facts["facts"]} if "facts" in facts and isinstance(facts.get("facts"), dict) else facts, as_of=as_of, reporting_currency=reporting_currency)
    fmp = _fetch_fmp_statements(ticker, http, as_of, refresh=refresh, allow_fmp=allow_fmp)
    income_annual = _latest_row(fmp.get("income_annual"), as_of)
    balance = _latest_row(fmp.get("balance_annual"), as_of)
    cashflow = _latest_row(fmp.get("cashflow_annual"), as_of)
    # Long-term investments are useful non-operating asset candidates when disclosed by FMP.
    if balance is not None:
        raw_balance_payload = fmp.get("balance_annual") or {}
        raw_row = next((row for row in raw_balance_payload.get("rows", []) if row.get("date") == balance.get("date")), None)
        if raw_row:
            balance = {**balance, "long_term_investments": raw_row.get("long_term_investments")}
    fallback_log = _apply_fmp_fallbacks(actuals, balance, cashflow, income_annual, market)
    cover_info = {"shares_m": None, "ads_ratio": None}
    if actuals.get("diluted_shares") is None or actuals.get("shares_outstanding") is None or str((inputs.get("annual_filing") or {}).get("form") or "") == "20-F":
        cover_info = _extract_cover_share_info(sec, cik, inputs.get("annual_filing") or {})
        if cover_info.get("shares_m"):
            actuals.setdefault("shares_outstanding", cover_info["shares_m"])
            if actuals.get("diluted_shares") is None:
                actuals["diluted_shares"] = cover_info["shares_m"]
            actuals["share_basis"] = "sec_filing_cover_page"
            fallback_log.append({"field": "shares_outstanding", "value_m": cover_info["shares_m"], "source": cover_info.get("shares_source"), "status": "verified_filing_cover"})
    # Remove temporary marker before serialization.
    reconciliations = _reconcile_statements(actuals, fmp, as_of)
    annual_report_date = actuals.pop("_annual_report_date", annual_report_date)
    interim = _interim_ttm(fmp, actuals, as_of, annual_report_date)
    sec_interim = _sec_interim_ttm(facts, actuals, annual_report_date, as_of, reporting_currency)
    if not interim.get("available") and sec_interim.get("available"):
        interim = sec_interim
    elif interim.get("available") and sec_interim.get("available"):
        interim["alternative_sec_10q_bridge"] = sec_interim
    else:
        interim["sec_10q_bridge"] = sec_interim
    anchor_basis = "latest_annual_sec"
    if interim.get("ttm_supersedes_annual") and interim.get("ttm"):
        ttm = interim["ttm"]
        if ttm.get("revenue_m") and ttm.get("operating_income_m") is not None:
            actuals["revenue"] = ttm["revenue_m"]
            actuals["operating_income"] = ttm["operating_income_m"]
            if ttm.get("net_income_m") is not None:
                actuals["net_income"] = ttm["net_income_m"]
            if ttm.get("pretax_income_m") and ttm.get("income_tax_expense_m") is not None:
                actuals["cash_tax_rate"] = ttm["income_tax_expense_m"] / ttm["pretax_income_m"]
            anchor_basis = "ttm_income_from_fmp_quarterly" if str(interim.get("source") or "") != "SEC companyfacts 10-Q bridge" else "ttm_income_from_sec_10q_bridge"
            interim["valuation_anchor_applied"] = True
            interim["valuation_anchor_note"] = (
                "TTM revenue/operating income replace stale annual income anchors; annual cash-flow ratios continue to anchor capex/D&A until quarterly cash-flow data are acquired."
            )
        else:
            interim["valuation_anchor_applied"] = False
    else:
        interim["valuation_anchor_applied"] = False
    # Interim status for foreign private issuers or missing quarterly data.
    if not interim.get("available"):
        interim["foreign_or_missing_note"] = (
            "Quarterly FMP income statement is unavailable (often a foreign private issuer subscription restriction); latest 6-K/trading updates are acquired as qualitative evidence but no numeric interim replacement is applied."
        )
    fx = _resolve_fx(reporting_currency, str(market.get("price_currency") or "USD"), http, as_of)
    ads = _resolve_ads_ratio(actuals, market, ads_hint=cover_info.get("ads_ratio"))
    subsequent = _subsequent_filings(submissions, annual_report_date, as_of)
    data_quality = {
        "annual_filing": inputs["annual_filing"],
        "annual_report_date": annual_report_date,
        "reporting_currency": reporting_currency,
        "inferred_reporting_currency": inferred_currency,
        "reporting_currency_override_used": reporting_currency_override is not None,
        "exchange": exchange,
        "anchor_basis": anchor_basis,
        "missing_metric_count": len(inputs.get("missing_metrics", [])),
        "stale_metric_count": len(inputs.get("stale_metrics", {})),
        "alternative_sources": {
            "fmp_available": {
                "income_annual": bool(fmp.get("income_annual")),
                "balance_annual": bool(fmp.get("balance_annual")),
                "cashflow_annual": bool(fmp.get("cashflow_annual")),
                "income_quarterly": bool(fmp.get("income_quarterly")),
            },
            "fmp_errors": fmp.get("errors", {}),
            "fallback_fields": fallback_log,
        },
        "annual_reconciliation": reconciliations,
        "interim_reconciliation": interim,
        "subsequent_filings": subsequent,
        "fx_translation": fx,
        "listing_security": {"price_currency": market.get("price_currency"), "ads_ratio_estimate": ads, "filing_cover_extraction": cover_info},
        "claim_statuses": actuals.get("claim_statuses", {}),
    }
    warnings = []
    if reconciliations.get("warnings"):
        warnings.append(f"annual_reconciliation_warnings:{len(reconciliations['warnings'])}")
    if ads.get("warning"):
        warnings.append(ads["warning"])
    if fx.get("status") != "verified":
        warnings.append(f"fx_status:{fx.get('status')}")
    if not interim.get("available"):
        warnings.append("interim_quarterly_numeric_unavailable_qualitative_filings_used")
    elif interim.get("ttm_supersedes_annual"):
        warnings.append("valuation_anchor_uses_ttm_income_with_annual_cashflow_ratios")
    data_quality["warnings"] = warnings
    return {
        "company_inputs": {
            **inputs,
            "actuals": actuals,
            "history": history,
            "source_digests": {
                **inputs.get("source_digests", {}),
                "companyfacts_sha256": facts_response.sha256,
                "submissions_sha256": submissions_response.sha256,
            },
        },
        "reporting_currency": reporting_currency,
        "fx_translation": fx,
        "ads_ratio": ads,
        "financial_data_quality": data_quality,
        "fmp_statements": fmp,
    }
