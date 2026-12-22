"""Real-evidence valuation input extraction from SEC company facts, statements and market profiles."""

from __future__ import annotations

from datetime import date, datetime

from ..config import env
from ..data.http import CachedHttpClient, sanitize_url
from ..data.providers import EodhdClient, FmpClient
from ..data.sec import SecCompanySnapshot, SecEdgarClient
from ..errors import EvidenceError, ProviderError

METRIC_TAGS = {
    "revenue": [
        ("us-gaap", "RevenueFromContractWithCustomerExcludingAssessedTax"),
        ("us-gaap", "Revenues"),
        ("us-gaap", "RevenueFromContractWithCustomerIncludingAssessedTax"),
        ("us-gaap", "SalesRevenueNet"),
        ("us-gaap", "RevenuesNetOfInterestExpense"),
        ("ifrs-full", "Revenue"),
    ],
    "operating_income": [
        ("us-gaap", "OperatingIncomeLoss"),
        ("ifrs-full", "ProfitLossFromOperatingActivities"),
    ],
    "pretax_income": [
        ("us-gaap", "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest"),
        ("us-gaap", "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments"),
        ("ifrs-full", "ProfitLossBeforeTax"),
    ],
    "net_income": [
        ("us-gaap", "NetIncomeLoss"),
        ("us-gaap", "ProfitLoss"),
        ("ifrs-full", "ProfitLossAttributableToOwnersOfParent"),
        ("ifrs-full", "ProfitLoss"),
    ],
    "cash_taxes_paid": [
        ("us-gaap", "IncomeTaxesPaidNet"),
        ("us-gaap", "IncomeTaxesPaid"),
        ("ifrs-full", "IncomeTaxesPaidRefundClassifiedAsOperatingActivities"),
        ("ifrs-full", "IncomeTaxesPaidClassifiedAsOperatingActivities"),
    ],
    "income_tax_expense": [
        ("us-gaap", "IncomeTaxExpenseBenefit"),
        ("ifrs-full", "IncomeTaxExpenseContinuingOperations"),
    ],
    "depreciation_amortization": [
        ("us-gaap", "DepreciationDepletionAndAmortization"),
        ("us-gaap", "DepreciationAndAmortization"),
        ("us-gaap", "DepreciationAmortizationAndAccretionNet"),
        ("ifrs-full", "AdjustmentsForDepreciationAndAmortisationExpense"),
        ("ifrs-full", "DepreciationExpense"),
        ("us-gaap", "Depreciation"),
    ],
    "capex": [
        ("us-gaap", "PaymentsToAcquirePropertyPlantAndEquipment"),
        ("us-gaap", "PaymentsToAcquireProductiveAssets"),
        ("ifrs-full", "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities"),
        ("ifrs-full", "PurchaseOfPropertyPlantAndEquipment"),
    ],
    "operating_cash_flow": [
        ("us-gaap", "NetCashProvidedByUsedInOperatingActivities"),
        ("us-gaap", "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"),
        ("ifrs-full", "CashFlowsFromUsedInOperatingActivities"),
    ],
    "cash_and_equivalents": [
        ("us-gaap", "CashAndCashEquivalentsAtCarryingValue"),
        ("ifrs-full", "CashAndCashEquivalents"),
    ],
    "short_term_investments": [
        ("us-gaap", "ShortTermInvestments"),
        ("us-gaap", "MarketableSecuritiesCurrent"),
        ("us-gaap", "AvailableForSaleSecuritiesDebtSecuritiesCurrent"),
    ],
    "total_debt": [
        ("us-gaap", "LongTermDebt"),
        ("us-gaap", "LongTermDebtAndCapitalLeaseObligations"),
        ("us-gaap", "LongTermDebtNoncurrent"),
        ("ifrs-full", "LongtermBorrowings"),
        ("ifrs-full", "Borrowings"),
    ],
    "short_term_debt": [
        ("us-gaap", "LongTermDebtCurrent"),
        ("us-gaap", "ShortTermBorrowings"),
        ("us-gaap", "CommercialPaper"),
        ("ifrs-full", "CurrentPortionOfLongtermBorrowings"),
        ("ifrs-full", "ShorttermBorrowings"),
    ],
    "stockholders_equity": [
        ("us-gaap", "StockholdersEquity"),
        ("us-gaap", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"),
        ("ifrs-full", "EquityAttributableToOwnersOfParent"),
        ("ifrs-full", "Equity"),
    ],
    "preferred_stock": [
        ("us-gaap", "PreferredStockValue"),
        ("us-gaap", "PreferredStockValueOutstanding"),
    ],
    "total_assets": [
        ("us-gaap", "Assets"),
        ("ifrs-full", "Assets"),
    ],
    "interest_expense": [
        ("us-gaap", "InterestExpense"),
        ("us-gaap", "InterestExpenseNonoperating"),
        ("ifrs-full", "InterestExpense"),
        ("ifrs-full", "InterestExpenseOnBorrowings"),
    ],
    "sbc": [
        ("us-gaap", "ShareBasedCompensation"),
        ("us-gaap", "AllocatedShareBasedCompensationExpense"),
        ("ifrs-full", "AdjustmentsForSharebasedPayments"),
        ("ifrs-full", "ExpenseFromSharebasedPaymentTransactionsWithEmployees"),
    ],
    "receivables": [
        ("us-gaap", "AccountsReceivableNetCurrent"),
        ("us-gaap", "ReceivablesNetCurrent"),
        ("ifrs-full", "CurrentTradeReceivables"),
    ],
    "inventory": [
        ("us-gaap", "InventoryNet"),
        ("ifrs-full", "Inventories"),
    ],
    "payables": [
        ("us-gaap", "AccountsPayableCurrent"),
        ("ifrs-full", "TradeAndOtherCurrentPayables"),
    ],
    "diluted_shares": [
        ("us-gaap", "WeightedAverageNumberOfDilutedSharesOutstanding"),
        ("ifrs-full", "WeightedAverageNumberOfDilutedSharesOutstanding"),
    ],
    "shares_outstanding": [
        ("dei", "EntityCommonStockSharesOutstanding"),
        ("us-gaap", "CommonStockSharesOutstanding"),
    ],
    "dividends_paid": [
        ("us-gaap", "PaymentsOfDividendsCommonStock"),
        ("us-gaap", "PaymentsOfDividends"),
        ("ifrs-full", "DividendsPaidClassifiedAsFinancingActivities"),
    ],
    "buybacks": [
        ("us-gaap", "PaymentsForRepurchaseOfCommonStock"),
        ("ifrs-full", "PaymentsForRepurchaseOfEquity"),
    ],
    "lease_liabilities": [
        ("us-gaap", "OperatingLeaseLiability"),
        ("ifrs-full", "LeaseLiabilities"),
    ],
}


def _raw_fact_records(facts: dict, taxonomy: str, tag: str, unit: str | None) -> list[dict]:
    payload = facts.get("facts", {}).get(taxonomy, {}).get(tag)
    if not payload:
        return []
    units = payload.get("units", {})
    selected_units = [unit] if unit and unit in units else list(units)
    rows = []
    for selected_unit in selected_units:
        for record in units.get(selected_unit, []):
            if "val" in record and "end" in record and "form" in record and "filed" in record:
                rows.append({**record, "unit": selected_unit})
    return rows


def _select_metric(
    facts: dict,
    candidates: list[tuple[str, str]],
    *,
    forms: tuple[str, ...],
    as_of: datetime,
    local_unit: str,
    kind: str,
) -> dict | None:
    as_of_date = as_of.date()
    best_candidate = None
    for candidate_index, (taxonomy, tag) in enumerate(candidates):
        records = _raw_fact_records(facts, taxonomy, tag, local_unit)
        selected = None
        for record in records:
            if record.get("form") not in forms:
                continue
            try:
                filed_date = date.fromisoformat(str(record["filed"]))
                end_date = date.fromisoformat(str(record["end"]))
            except ValueError:
                continue
            if filed_date > as_of_date or end_date > as_of_date:
                continue
            if kind == "flow":
                if "start" not in record:
                    continue
                try:
                    start_date = date.fromisoformat(str(record["start"]))
                except ValueError:
                    continue
                days = (end_date - start_date).days
                if not 300 <= days <= 400:
                    continue
            else:
                if "start" in record:
                    continue
            key = (end_date, filed_date, -candidate_index, record.get("accn", ""))
            if selected is None or key > selected[0]:
                selected = (key, record)
        if selected is None:
            continue
        key, record = selected
        if best_candidate is None or key > best_candidate[0]:
            best_candidate = (key, taxonomy, tag, record, candidate_index)
    if best_candidate is None:
        return None
    key, taxonomy, tag, record, candidate_index = best_candidate
    scaled = float(record["val"])
    # Convert raw currency/shares to millions; preserve ratios.
    if record.get("unit") in (local_unit, "USD") and kind in ("flow", "instant"):
        scaled = scaled / 1_000_000.0 if record.get("unit") in (local_unit, "USD", "shares") else scaled
    return {
        "metric": tag,
        "taxonomy": taxonomy,
        "original_tag": f"{taxonomy}:{tag}",
        "raw_value": float(record["val"]),
        "value_m": scaled,
        "unit": record.get("unit"),
        "period_end": str(record["end"]),
        "period_start": str(record.get("start")) if record.get("start") else None,
        "filed": str(record["filed"]),
        "form": record.get("form"),
        "accession": record.get("accn"),
        "priority_index": candidate_index,
    }


def extract_sec_company_inputs(
    *,
    company_id: str,
    ticker: str,
    cik: str,
    reporting_currency: str,
    as_of: datetime,
    http: CachedHttpClient,
    forms: tuple[str, ...] = ("10-K", "20-F"),
) -> dict:
    """Fetch SEC facts/submissions and select latest annual valuation inputs with provenance."""
    sec = SecEdgarClient(http)
    facts, facts_response = sec.fetch_companyfacts(cik)
    submissions, submissions_response = sec.fetch_submissions(cik)
    snapshot = SecCompanySnapshot({"cik": cik, "submissions": submissions, "companyfacts": facts})
    annual = snapshot.latest_filing(as_of, forms=forms)
    if annual is None:
        raise EvidenceError(f"no annual filing found for {ticker} CIK {cik} before {as_of.isoformat()}")
    local_unit = {"USD": "USD", "EUR": "EUR", "TWD": "TWD"}.get(reporting_currency.upper(), reporting_currency.upper())
    metrics = {}
    for metric, candidates in METRIC_TAGS.items():
        if metric in {"diluted_shares", "shares_outstanding"}:
            local_unit_for_metric = "shares"
        elif metric == "preferred_stock":
            local_unit_for_metric = local_unit
        else:
            local_unit_for_metric = local_unit
        kind = (
            "instant"
            if metric
            in {
                "cash_and_equivalents",
                "short_term_investments",
                "total_debt",
                "short_term_debt",
                "stockholders_equity",
                "preferred_stock",
                "total_assets",
                "receivables",
                "inventory",
                "payables",
                "shares_outstanding",
                "lease_liabilities",
            }
            else "flow"
        )
        selected = _select_metric(facts, candidates, forms=forms, as_of=as_of, local_unit=local_unit_for_metric, kind=kind)
        if selected is not None:
            metrics[metric] = selected
    # Combine short-term + long-term debt where separate.
    actuals = {}
    for metric, selected in metrics.items():
        actuals[metric] = selected["value_m"]
    # If total_debt selected is only non-current and short-term debt is available, add.
    if "total_debt" in metrics and metrics["total_debt"]["original_tag"].endswith("LongTermDebtNoncurrent") and "short_term_debt" in metrics:
        actuals["total_debt"] = actuals["total_debt"] + actuals["short_term_debt"]
    # Add short-term investments to cash when available.
    if "cash_and_equivalents" in actuals and "short_term_investments" in actuals:
        actuals["cash_and_investments"] = actuals["cash_and_equivalents"] + actuals["short_term_investments"]
    elif "cash_and_equivalents" in actuals:
        actuals["cash_and_investments"] = actuals["cash_and_equivalents"]
    if "short_term_debt" in actuals:
        actuals.pop("short_term_debt", None)
    # Derived tax rate and NWC change (if current/prior balance data unavailable mark as explicit gap).
    pretax = metrics.get("pretax_income", {}).get("value_m")
    if pretax and pretax > 0:
        if "cash_taxes_paid" in actuals:
            actuals["cash_tax_rate"] = actuals["cash_taxes_paid"] / pretax
        elif "income_tax_expense" in actuals:
            actuals["cash_tax_rate"] = actuals["income_tax_expense"] / pretax
    elif "income_tax_expense" in actuals and pretax:
        actuals["cash_tax_rate"] = 0.0
    # Prefer the most recent share count; tie-break to diluted weighted average shares.
    share_candidates = [metrics[name] for name in ("diluted_shares", "shares_outstanding") if name in metrics]
    if share_candidates:
        shares_metric = max(
            share_candidates,
            key=lambda row: (row["period_end"], row["filed"], 1 if row.get("metric") == "WeightedAverageNumberOfDilutedSharesOutstanding" else 0),
        )
        actuals["diluted_shares"] = shares_metric["value_m"]
    return {
        "company_id": company_id,
        "ticker": ticker,
        "cik": cik,
        "entity_name": snapshot.entity_name,
        "reporting_currency": reporting_currency,
        "unit": f"{reporting_currency}_m",
        "annual_filing": annual.to_dict(),
        "actuals": actuals,
        "facts": metrics,
        "missing_metrics": sorted(set(METRIC_TAGS) - set(metrics)),
        "source_urls": {
            "companyfacts": sanitize_url(facts_response.url),
            "submissions": sanitize_url(submissions_response.url),
        },
        "source_digests": {
            "companyfacts_sha256": facts_response.sha256,
            "submissions_sha256": submissions_response.sha256,
        },
        "retrieved_at": max(facts_response.retrieved_at, submissions_response.retrieved_at).isoformat().replace("+00:00", "Z"),
        "notes": "Annual facts selected from companyfacts by metric tag priority, annual duration (~300-400 days) or instant, "
        "latest period_end/filed before as_of, restricted to annual form types. Values converted to reporting-currency millions; shares in millions.",
    }


def fetch_market_snapshot(
    ticker: str,
    *,
    http: CachedHttpClient,
    currency: str = "USD",
) -> dict:
    """Fetch profile/price/market cap from configured FMP provider."""
    fmp = FmpClient(http, env("FMP_API_KEY"))
    profile = fmp.profile(ticker)
    if profile.get("price") is None:
        raise ProviderError(f"FMP profile missing price for {ticker}")
    return {
        "ticker": ticker,
        "company_name": profile.get("company_name"),
        "price": float(profile["price"]),
        "price_currency": profile.get("currency") or "USD",
        "market_cap": float(profile["market_cap"]) if profile.get("market_cap") is not None else None,
        "cik": profile.get("cik"),
        "exchange": profile.get("exchange"),
        "industry": profile.get("industry"),
        "currency": currency,
        "source_url": sanitize_url(profile.get("source_url", "")),
        "retrieved_at": profile.get("retrieved_at"),
        "sha256": profile.get("sha256"),
        "provider": "FMP",
    }


def fetch_price_history_snapshot(ticker: str, *, http: CachedHttpClient, from_date: str, to_date: str) -> dict:
    """Fetch recent EOD price history from configured EODHD provider."""
    client = EodhdClient(http, env("EODHD_API_KEY"))
    payload = client.eod(ticker, from_date, to_date)
    return {
        "ticker": ticker,
        "latest": payload.get("latest"),
        "rows": payload.get("rows", []),
        "source_url": sanitize_url(payload.get("source_url", "")),
        "retrieved_at": payload.get("retrieved_at"),
        "sha256": payload.get("sha256"),
        "provider": "EODHD",
    }
