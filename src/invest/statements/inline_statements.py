"""Primary-document statement extraction for non-SEC/ESEF inline XBRL (Milestone 7.5.2 WP6/WP8/WP9/WP11).

The existing SEC acquisition path uses Company Facts for core statements and inline XBRL for
specialized observations. Non-SEC issuers (ESEF / UKSEF / issuer-hosted Inline XBRL) have no SEC
Company Facts, so this module extracts canonical financial observations directly from the
normalized inline-XBRL facts (``invest.analysis.inline_xbrl``), reconciles basic accounting
identities and returns a statement package compatible with the rest of the financial pipeline.

Design rules:
- generic IFRS/ESEF concept mapping (no ticker/company branches);
- no invented values: conflicting same-period values are resolved by consensus only when one
  value clearly dominates and is retained with a conflict provenance note, otherwise rejected;
- instant (balance-sheet) and duration (income/cash-flow) observations stay explicitly typed;
- presentation/source locator, original concept, currency, scale and period are preserved;
- missing values stay missing (never zero), and completeness is assessed separately.
"""

# pylint: disable=too-many-locals,too-many-branches,too-many-statements,unused-argument

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import UTC, datetime
from typing import Any

from ..analysis.inline_xbrl import extract_inline_xbrl_facts

# Canonical metric ← IFRS/ESEF concept local-name candidates. Order is preference order.
_IFRS_CONCEPT_TO_METRIC: dict[str, tuple[str, ...]] = {
    "revenue": ("Revenue", "RevenueFromContractsWithCustomers", "SalesRevenueNet", "RevenuesFromContinuingActivities"),
    "cost_of_revenue": ("CostOfSales", "CostOfRevenue", "CostOfGoodsAndServicesSold"),
    "gross_profit": ("GrossProfit", "GrossProfitLoss"),
    "operating_income": ("ProfitLossFromOperatingActivities", "OperatingProfitLoss", "ProfitLossBeforeFinancingAndTaxation"),
    "interest_expense": ("FinanceCosts", "InterestExpense", "FinanceCostsExpense"),
    "pretax_income": ("ProfitLossBeforeTax",),
    "income_tax_expense": ("IncomeTaxExpenseContinuingOperations", "IncomeTaxExpenseBenefit", "TaxExpense"),
    "net_income": ("ProfitLoss",),
    "net_income_attributable": ("ProfitLossAttributableToOwnersOfParent",),
    "eps_basic": ("BasicEarningsLossPerShare", "BasicEarningsLossPerShareFromContinuingOperations"),
    "eps_diluted": ("DilutedEarningsLossPerShare", "DilutedEarningsLossPerShareFromContinuingOperations"),
    "diluted_shares": ("WeightedAverageNumberOfDilutedSharesOutstanding", "WeightedAverageNumberOfSharesOutstandingDiluted"),
    "shares_outstanding": ("NumberOfSharesOutstanding", "OrdinarySharesOutstanding", "NumberOfSharesIssued"),
    "cash_and_equivalents": ("CashAndCashEquivalents", "CashAndCashEquivalentsIfDifferentFromStatementOfFinancialPosition"),
    "short_term_investments": ("ShortTermInvestments", "OtherCurrentFinancialAssets", "CurrentFinancialAssetsAtFairValueThroughProfitOrLoss"),
    "receivables": ("TradeAndOtherCurrentReceivables", "CurrentTradeReceivables", "TradeReceivables"),
    "inventory": ("Inventories", "Inventory"),
    "current_assets": ("CurrentAssets",),
    "ppe": ("PropertyPlantAndEquipment",),
    "right_of_use_assets": ("RightofuseAssets", "RightOfUseAssets"),
    "intangible_assets": ("IntangibleAssetsOtherThanGoodwill", "IntangibleAssets"),
    "goodwill": ("Goodwill",),
    "assets": ("Assets",),
    "current_liabilities": ("CurrentLiabilities",),
    "current_debt_and_leases": ("CurrentBorrowingsAndLeaseLiabilities", "CurrentBorrowings", "ShortTermBorrowings"),
    "noncurrent_debt_and_leases": ("NoncurrentBorrowingsAndLeaseLiabilities", "NoncurrentBorrowings", "LongTermBorrowings"),
    "total_debt": ("Borrowings", "TotalBorrowings", "FinancialDebt"),
    "lease_liabilities": ("LeaseLiabilities",),
    "liabilities": ("Liabilities",),
    "minority_interest": ("NoncontrollingInterests", "MinorityInterests"),
    "equity": ("Equity", "EquityAndLiabilities"),
    "equity_attributable_to_parent": ("EquityAttributableToOwnersOfParent",),
    "operating_cash_flow": ("CashFlowsFromUsedInOperatingActivities",),
    "depreciation_amortization": (
        "DepreciationDepletionAndAmortization",
        "DepreciationAndAmortization",
        "DepreciationAndAmortisationExpense",
    ),
    "capex": (
        "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities",
        "PurchaseOfPropertyPlantAndEquipment",
        "AcquisitionOfPropertyPlantAndEquipment",
    ),
    "capitalized_intangibles": (
        "PurchaseOfIntangibleAssetsClassifiedAsInvestingActivities",
        "PurchaseOfIntangibleAssets",
    ),
    "share_repurchases": (
        "PaymentsToAcquireOrRedeemEntitysShares",
        "PurchaseOfTreasuryShares",
        "PaymentsToAcquireTreasuryShares",
    ),
    "share_issuance": ("ProceedsFromIssuingShares", "ProceedsFromIssueOfEquity"),
    "dividends_paid": ("DividendsPaidClassifiedAsFinancingActivities", "DividendsPaid"),
    "debt_issuance": ("ProceedsFromBorrowingsClassifiedAsFinancingActivities", "ProceedsFromBorrowings"),
    "debt_repayment": ("RepaymentsOfBorrowingsClassifiedAsFinancingActivities", "RepaymentsOfBorrowings"),
    "lease_principal_payments": ("PaymentsOfLeaseLiabilitiesClassifiedAsFinancingActivities",),
    "acquisitions": ("PaymentsToAcquireBusinessesNetOfCashAcquired", "PaymentsToAcquireBusinesses"),
    "divestitures": ("ProceedsFromDisposalOfBusinesses", "ProceedsFromDisposalOfNoncurrentAssets"),
    "working_capital_change": (
        "AdjustmentsForMovementInTradeReceivablesPayablesAndOtherAssetsLiabilities",
        "IncreaseDecreaseInWorkingCapital",
    ),
    "sbc": ("AdjustmentsForSharebasedPayments", "ShareBasedPaymentExpense"),
}

_CORE_CATEGORIES: dict[str, tuple[str, ...]] = {
    "income": ("revenue", "operating_income", "net_income"),
    "balance": ("cash_and_equivalents", "assets", "liabilities", "equity"),
    "cash_flow": ("operating_cash_flow", "capex"),
    "share_basis": ("shares_outstanding",),
}
_INSTANT_METRICS = {
    "shares_outstanding",
    "cash_and_equivalents",
    "short_term_investments",
    "receivables",
    "inventory",
    "current_assets",
    "ppe",
    "right_of_use_assets",
    "intangible_assets",
    "goodwill",
    "assets",
    "current_liabilities",
    "current_debt_and_leases",
    "noncurrent_debt_and_leases",
    "total_debt",
    "lease_liabilities",
    "liabilities",
    "minority_interest",
    "equity",
    "equity_attributable_to_parent",
}
_BANK_METRICS = {
    "net_interest_income": ("NetInterestIncome", "InterestRevenueNet", "NetInterestIncomeExpense"),
    "interest_income": ("RevenueFromInterest", "InterestRevenue", "InterestIncome"),
    "interest_expense": ("InterestExpense", "FinanceCosts"),
    "fee_commission_income": ("FeeAndCommissionIncome",),
    "fee_commission_expense": ("FeeAndCommissionExpense",),
    "revenues_from_continuing_activities": ("RevenuesFromContinuingActivities",),
    "gross_operating_income_from_continuing_activities": ("GrossOperatingIncomeFromContinuingActivities",),
    "customer_deposits": (
        "CustomerDeposits",
        "DepositsFromCustomers",
        "FinancialLiabilitiesAtAmortisedCostDepositsFromCustomersNoninsuranceActivities",
    ),
    "loans_and_advances_to_customers": (
        "LoansAndAdvancesToCustomers",
        "CustomerLoans",
        "LoansToCustomers",
        "FinancialAssetsAtAmortisedCostLoansAndAdvancesToCustomersNoninsuranceActivities",
    ),
    "debt_securities": (
        "FinancialLiabilitiesAtAmortisedCostDebtSecuritiesNoninsuranceActivities",
        "DebtSecuritiesIssued",
    ),
    "subordinated_debt": (
        "FinancialLiabilitiesAtAmortisedCostSubordinatedDebtNoninsuranceActivities",
        "SubordinatedDebt",
    ),
    "insurance_contract_liabilities": ("InsuranceContractsIssuedThatAreLiabilities",),
}


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)
        return dt.isoformat().replace("+00:00", "Z")
    text = str(value).strip()
    if not text:
        return None
    if text.endswith("Z"):
        return text
    try:
        datetime.fromisoformat(text)
        return text
    except ValueError:
        return text


def _parse_date(text: Any):
    value = str(text or "").strip()[:10]
    try:
        return datetime.fromisoformat(value).date()
    except ValueError:
        return None


def _metric_map(extra_bank: bool = True) -> dict[str, tuple[str, int]]:
    mapping: dict[str, tuple[str, int]] = {}
    for metric, concepts in _IFRS_CONCEPT_TO_METRIC.items():
        for rank, concept in enumerate(concepts):
            mapping.setdefault(concept, (metric, rank))
    if extra_bank:
        for metric, concepts in _BANK_METRICS.items():
            for rank, concept in enumerate(concepts):
                mapping.setdefault(concept, (metric, rank + 100))
    return mapping


def _local_name(concept: Any) -> str:
    return str(concept or "").rsplit(":", maxsplit=1)[-1].strip()


def _consensus_value(rows: list[dict]) -> tuple[float | None, dict | None, dict]:
    """Select a value for one period, rejecting genuinely conflicting observations."""
    if not rows:
        return None, None, {}
    # Concept preference order: a primary statement concept supersedes a secondary/alternative
    # disclosure concept for the same canonical metric; only conflicts within the same preferred
    # concept level are resolved by consensus/rejection.
    best_priority = min(int(row.get("priority") or 0) for row in rows)
    preferred = [row for row in rows if int(row.get("priority") or 0) == best_priority]
    secondary = [row for row in rows if int(row.get("priority") or 0) != best_priority]
    rows = preferred
    values = [float(row["value_m"]) for row in rows]
    counts = Counter(round(value, 6) for value in values)
    top_value = counts.most_common(1)[0][0]
    conflict = len(counts) > 1
    provenance = {"candidate_count": len(rows), "distinct_values": len(counts)}
    if secondary:
        provenance["secondary_concepts_discarded"] = sorted({row["concept"] for row in secondary})
        provenance["secondary_values_discarded_m"] = sorted({round(float(row["value_m"]), 6) for row in secondary})
    if not conflict:
        pick = rows[0]
        return pick["value_m"], pick, provenance
    # Prefer an unambiguous consensus (>=2 identical, strictly more frequent than any other).
    ordered = counts.most_common()
    if ordered[0][1] >= 2 and (len(ordered) == 1 or ordered[0][1] > ordered[1][1]):
        pick = next(row for row in rows if round(float(row["value_m"]), 6) == top_value)
        provenance.update(
            {
                "resolution": "consensus_value",
                "selected_value_m": top_value,
                "discarded_values_m": sorted({round(v, 6) for v in values if round(v, 6) != top_value}),
                "discarded_concepts": sorted({row["concept"] for row in rows if round(float(row["value_m"]), 6) != top_value}),
            }
        )
        return top_value, pick, provenance
    provenance.update(
        {
            "resolution": "rejected_conflict",
            "values_m": sorted({round(v, 6) for v in values}),
            "concepts": sorted({row["concept"] for row in rows}),
        }
    )
    return None, None, provenance


def extract_inline_statements(
    document,
    *,
    reporting_currency: str | None = None,
    period_end: str | None = None,
    as_of=None,
    entity_name: str | None = None,
    source_url: str = "",
    available_at=None,
    form: str = "ESEF",
    accession: str | None = None,
    accounting_basis: str = "IFRS",
    ticker: str | None = None,
) -> dict:
    """Extract canonical annual/interim statement observations from an Inline XBRL document."""
    raw = extract_inline_xbrl_facts(
        document,
        source_url=source_url,
        available_at=available_at,
        form=form,
        accession=accession,
    )
    facts = raw.get("facts") or []
    currencies = Counter(str(fact.get("currency")).upper() for fact in facts if fact.get("numeric") and fact.get("currency"))
    currency = (reporting_currency or (currencies.most_common(1)[0][0] if currencies else None) or "").upper() or None
    mapping = _metric_map()
    as_of_date = _parse_date(as_of) if as_of else None

    # Group undimensional canonical candidates by (metric, kind, start, end, currency).
    grouped: dict[tuple[str, str, str | None, str | None, str], list[dict]] = defaultdict(list)
    for fact in facts:
        if not fact.get("numeric") or fact.get("value") is None:
            continue
        if fact.get("dimensions"):
            continue
        fact_currency = str(fact.get("currency") or "").upper() or None
        if currency and fact_currency and fact_currency != currency:
            continue
        if not fact_currency and fact.get("unit") not in {"GBP_per_shares", "USD_per_shares", "EUR_per_shares", "shares", "pure"}:
            continue
        local = _local_name(fact.get("concept") or fact.get("tag"))
        mapped = mapping.get(local)
        if not mapped:
            continue
        metric, concept_priority = mapped
        period = fact.get("period") or {}
        start = period.get("start")
        end = period.get("end") or period.get("instant")
        if not end:
            continue
        if as_of_date and _parse_date(end) and _parse_date(end) > as_of_date:
            continue
        kind = "instant" if period.get("instant") or period.get("kind") == "instant" or metric in _INSTANT_METRICS else "duration"
        if metric in _INSTANT_METRICS:
            start = None
            end = period.get("instant") or end
        days = (period.get("days") or 0) if kind == "duration" else 0
        scale = float(fact.get("scale") or 0)
        raw_value = float(fact.get("value"))
        value_m = raw_value if str(fact.get("unit") or "").lower().endswith("per_shares") or local.startswith(("BasicEarnings", "DilutedEarnings")) else raw_value / 1_000_000.0
        grouped[(metric, kind, start, end, fact_currency or "")].append(
            {
                "metric": metric,
                "priority": concept_priority,
                "kind": kind,
                "period_start": start,
                "period_end": end,
                "days": days,
                "currency": fact_currency,
                "concept": fact.get("concept"),
                "taxonomy": fact.get("taxonomy"),
                "value_m": value_m,
                "raw_value": raw_value,
                "scale": scale,
                "locator": fact.get("locator"),
                "source_url": fact.get("source_url") or source_url,
                "available_at": _iso(fact.get("available_at")) or _iso(available_at),
                "form": fact.get("form") or form,
                "accounting_basis": accounting_basis,
            }
        )

    # Resolve consensus per period and select annual period (latest full-year <= as_of) per metric.
    observations: list[dict] = []
    unresolved_conflicts: list[dict] = []
    for (metric, kind, start, end, _ccy), rows in grouped.items():
        value_m, pick, provenance = _consensus_value(rows)
        if value_m is None:
            unresolved_conflicts.append({"metric": metric, "period_start": start, "period_end": end, **provenance})
            continue
        observations.append(
            {
                **pick,
                "metric": metric,
                "value_m": value_m,
                "period_start": start,
                "period_end": end,
                "days": pick.get("days") or 0,
                "kind": kind,
                "provenance": provenance,
            }
        )

    # Choose anchor period: explicit period_end, else latest annual duration/instant period.
    ends = sorted({obs["period_end"] for obs in observations if obs.get("period_end")})
    anchor = period_end or None
    if anchor is None:
        annual_durations = sorted({obs["period_end"] for obs in observations if obs["kind"] == "duration" and int(obs.get("days") or 0) >= 330})
        anchor = annual_durations[-1] if annual_durations else (ends[-1] if ends else None)

    actuals: dict[str, Any] = {}
    periods: dict[str, str] = {}
    observation_detail: dict[str, dict] = {}
    history: list[dict] = []
    # Candidate rows for anchor/stale selection.
    for obs in sorted(observations, key=lambda row: (row["period_end"] or "", row["metric"], row["kind"])):
        history.append(
            {
                "metric": obs["metric"],
                "value_m": obs["value_m"],
                "period_start": obs["period_start"],
                "period_end": obs["period_end"],
                "kind": obs["kind"],
                "currency": obs["currency"] or currency,
                "concept": obs["concept"],
                "locator": obs["locator"],
                "accounting_basis": obs["accounting_basis"],
                "available_at": obs["available_at"],
            }
        )

    for metric in sorted({obs["metric"] for obs in observations}):
        metric_obs = [obs for obs in observations if obs["metric"] == metric]
        anchor_obs = [obs for obs in metric_obs if obs["period_end"] == anchor]
        if not anchor_obs:
            # use latest observation before anchor as a stale historical observation
            prior = [obs for obs in metric_obs if obs["period_end"] and anchor and obs["period_end"] < anchor]
            if prior:
                latest = max(prior, key=lambda row: row["period_end"])
                periods[metric] = "stale_historical"
                observation_detail[metric] = {**_compact_obs(latest), "stale_observation": True}
            continue
        # Prefer annual duration for flow metrics, instant for balances.
        chosen = max(anchor_obs, key=lambda row: int(row.get("days") or 0))
        actuals[metric] = chosen["value_m"]
        periods[metric] = "annual" if chosen["kind"] == "duration" else "instant"
        observation_detail[metric] = _compact_obs(chosen)

    # Derived observations only when accounting definitions are compatible and both inputs exist.
    if "gross_profit" not in actuals and actuals.get("revenue") is not None and actuals.get("cost_of_revenue") is not None:
        actuals["gross_profit"] = actuals["revenue"] - abs(actuals["cost_of_revenue"])
        periods["gross_profit"] = periods.get("revenue", "annual")
        observation_detail["gross_profit"] = {"derived": "revenue - cost_of_revenue", "value_m": actuals["gross_profit"]}
    if actuals.get("total_debt") is None:
        parts = [actuals.get(key) for key in ("current_debt_and_leases", "noncurrent_debt_and_leases") if actuals.get(key) is not None]
        if parts:
            actuals["total_debt"] = sum(parts)
            periods["total_debt"] = "instant"
            observation_detail["total_debt"] = {"derived": "current_debt_and_leases + noncurrent_debt_and_leases", "value_m": actuals["total_debt"]}
        elif actuals.get("debt_securities") is not None:
            bank_debt_parts = [actuals.get("debt_securities") or 0.0, actuals.get("subordinated_debt") or 0.0]
            actuals["total_debt"] = sum(bank_debt_parts)
            periods["total_debt"] = "instant"
            observation_detail["total_debt"] = {"derived": "debt_securities + subordinated_debt (bank disclosure)", "value_m": actuals["total_debt"]}
    if actuals.get("current_financial_debt") is None and actuals.get("current_debt_and_leases") is not None:
        actuals["current_financial_debt"] = actuals["current_debt_and_leases"]
        periods["current_financial_debt"] = "instant"
    if actuals.get("long_term_financial_debt") is None and actuals.get("noncurrent_debt_and_leases") is not None:
        actuals["long_term_financial_debt"] = actuals["noncurrent_debt_and_leases"]
        periods["long_term_financial_debt"] = "instant"
    if actuals.get("shares_outstanding") is None and actuals.get("diluted_shares") is None:
        eps = actuals.get("eps_diluted") or actuals.get("eps_basic")
        attributable = actuals.get("net_income_attributable") if actuals.get("net_income_attributable") is not None else actuals.get("net_income")
        if eps and attributable and abs(float(eps)) > 1e-9:
            derived_shares = abs(float(attributable) / float(eps))
            if 1.0 <= derived_shares <= 100_000.0:
                actuals["diluted_shares"] = round(derived_shares, 4)
                periods["diluted_shares"] = "derived"
                observation_detail["diluted_shares"] = {
                    "derived": "net_income_attributable / diluted_eps (disclosed profit and EPS)",
                    "value_m": actuals["diluted_shares"],
                    "basis": "derived_from_disclosed_profit_and_eps",
                }

    # Annual history: count distinct full-year period ends with at least revenue or assets.
    annual_ends = sorted({obs["period_end"] for obs in observations if obs["period_end"] and (int(obs.get("days") or 0) >= 330 or obs["kind"] == "instant")})
    reconciliations = reconcile_inline_statements(actuals, observation_detail)
    missing_core = sorted({metric for keys in _CORE_CATEGORIES.values() for metric in keys if actuals.get(metric) is None})
    filing = {
        "form": form,
        "accession": accession,
        "primary_document": source_url.rsplit("/", 1)[-1] if source_url else None,
        "source_url": source_url,
        "available_at": _iso(available_at),
        "period_end": anchor,
        "reporting_currency": currency,
        "accounting_basis": accounting_basis,
        "entity_name": entity_name,
    }
    package = {
        "company_inputs": {
            "annual_filing": filing,
            "actuals": actuals,
            "history": history,
            "missing_metrics": missing_core,
            "stale_metrics": {},
            "source_digests": {"inline_xbrl_extraction": raw.get("diagnostics")},
            "statement_periods": periods,
            "observation_detail": observation_detail,
            "unresolved_conflicts": unresolved_conflicts,
        },
        "reporting_currency": currency,
        "fx_translation": {
            "status": "not_applied",
            "source": "statements_only_acquisition",
            "note": "No valuation currency applied at acquisition; translation is assessed when a valuation/listing currency is supplied.",
        },
        "ads_ratio": {"ratio": None, "confidence": "unresolved", "status": "not_resolved_for_statements_only"},
        "financial_data_quality": {
            "annual_filing": filing,
            "annual_report_date": anchor,
            "reporting_currency": currency,
            "accounting_basis": accounting_basis,
            "statement_source": "inline_xbrl_primary_document",
            "metric_periods": periods,
            "missing_metric_count": len(missing_core),
            "stale_metric_count": 0,
            "annual_reconciliation": reconciliations,
            "inline_xbrl_provenance": {
                "diagnostics": raw.get("diagnostics"),
                "conflicts": [{"metric": row.get("metric"), **row.get("provenance", {})} for row in observations if (row.get("provenance") or {}).get("resolution") == "consensus_value"],
                "unresolved_conflicts": unresolved_conflicts,
            },
            "listing_security": {
                "filing_cover_extraction": {
                    "instrument_kind": None,
                    "source": "inline_xbrl_document_requires_listing_metadata_for_instrument_identity",
                }
            },
            "warnings": [],
        },
        "financial_statement_history": {
            "period_ends": annual_ends,
            "annual_period_count": len([end for end in annual_ends if end and len(end) >= 10]),
            "history": history,
            "ttm": {"available": False, "reason": "TTM requires an interim filing plus comparable prior-year YTD; annual inline acquisition only"},
        },
    }
    package["completeness"] = assess_statement_completeness(package)
    return package


def _compact_obs(obs: dict) -> dict:
    return {
        "value_m": obs.get("value_m"),
        "period_start": obs.get("period_start"),
        "period_end": obs.get("period_end"),
        "kind": obs.get("kind"),
        "concept": obs.get("concept"),
        "currency": obs.get("currency"),
        "locator": obs.get("locator"),
        "provenance": obs.get("provenance"),
    }


def _normalized_actuals_view(actuals: dict) -> tuple[dict, list[dict]]:
    """Map SEC/IFRS statement aliases onto canonical completeness keys without inventing values."""
    view = dict(actuals or {})
    derived: list[dict] = []
    alias_groups = {
        "assets": ("assets", "total_assets"),
        "liabilities": ("liabilities", "total_liabilities"),
        "equity": ("equity", "stockholders_equity", "shareholders_equity", "total_equity"),
        "cash_and_equivalents": ("cash_and_equivalents", "cash_and_investments"),
        "capex": ("capex", "capital_expenditure"),
        "diluted_shares": ("diluted_shares", "shares_outstanding"),
    }
    for canonical, aliases in alias_groups.items():
        if view.get(canonical) is None:
            for alias in aliases:
                if actuals.get(alias) is not None:
                    view[canonical] = actuals[alias]
                    break
    if view.get("liabilities") is None and view.get("assets") is not None and view.get("equity") is not None:
        derived_liabilities = float(view["assets"]) - float(view["equity"])
        view["liabilities"] = derived_liabilities
        derived.append(
            {
                "metric": "liabilities",
                "value_m": derived_liabilities,
                "basis": "total_assets - equity (accounting identity; reported liabilities not present in extracted facts)",
            }
        )
    return view, derived


def _normalized_actuals_view_with_source(actuals: dict) -> tuple[dict, list[dict], str | None]:
    raw = dict(actuals or {})
    view, derived = _normalized_actuals_view(raw)
    source = (
        "equity"
        if raw.get("equity") is not None
        else ("stockholders_equity" if raw.get("stockholders_equity") is not None else ("shareholders_equity" if raw.get("shareholders_equity") is not None else None))
    )
    return view, derived, source


def reconcile_inline_statements(actuals: dict, detail: dict | None = None) -> dict:
    """Check basic accounting identities without unexplained balancing plugs."""
    raw_copy = dict(actuals or {})
    actuals, derived, equity_source = _normalized_actuals_view_with_source(raw_copy)
    checks: list[dict] = []

    def check(name: str, left: float | None, right: float | None, identity: str) -> None:
        if left is None or right is None:
            return
        diff = left - right
        rel = abs(diff) / max(abs(left), abs(right), 1.0)
        status = "reconciled" if abs(diff) <= max(1.0, rel * 0.005) else "material_difference"
        checks.append(
            {
                "identity": identity,
                "status": status,
                "left_m": left,
                "right_m": right,
                "difference_m": round(diff, 6),
                "relative_difference": round(rel, 8),
                "action": "no_plug_applied" if status != "reconciled" else None,
            }
        )

    if actuals.get("assets") is not None and actuals.get("liabilities") is not None and actuals.get("equity") is not None:
        right_side = actuals["liabilities"] + actuals["equity"]
        minority = actuals.get("minority_interest")
        # normalized view always has `equity`; inspect original raw keys through detail marker is unavailable here,
        # so add minority interest only when equity clearly excludes it (stockholders_equity was the source key).
        if minority is not None and equity_source in {"stockholders_equity", "shareholders_equity"}:
            right_side += float(minority)
        check("assets_equals_liabilities_plus_equity", actuals["assets"], right_side, "Assets = Liabilities + Equity (+ NCI where equity is parent-only)")
    if actuals.get("revenue") is not None and actuals.get("cost_of_revenue") is not None and actuals.get("gross_profit") is not None:
        check("gross_profit_equals_revenue_minus_cost", actuals["gross_profit"], actuals["revenue"] - abs(actuals["cost_of_revenue"]), "GrossProfit = Revenue - CostOfRevenue")
    if actuals.get("total_debt") is not None and actuals.get("current_debt_and_leases") is not None and actuals.get("noncurrent_debt_and_leases") is not None:
        check(
            "debt_total_equals_current_plus_noncurrent",
            actuals["total_debt"],
            actuals["current_debt_and_leases"] + actuals["noncurrent_debt_and_leases"],
            "TotalDebt = CurrentDebtAndLeases + NoncurrentDebtAndLeases",
        )
    material = [row for row in checks if row["status"] == "material_difference"]
    return {
        "checks": checks,
        "material_differences": material,
        "status": "reconciled" if checks and not material else ("material_difference" if material else "not_checked"),
        "warnings": [f"material_identity_difference:{row['identity']}" for row in material],
        "derived_observations": derived,
    }


def assess_statement_completeness(package: dict) -> dict:
    """Distinguish missing, partial, reconciled and usable financial statements.

    Presence of a ``financial_package`` object is never treated as completeness.
    """
    company_inputs = package.get("company_inputs") if isinstance(package.get("company_inputs"), dict) else {}
    raw_actuals = dict(company_inputs.get("actuals") if isinstance(company_inputs.get("actuals"), dict) else {})
    # Legacy statements-only packages may keep the latest period in ``history[].metrics`` and
    # supplementary observations in ``facts``; merge those as evidence without fabricating values.
    history = company_inputs.get("history") if isinstance(company_inputs.get("history"), list) else []
    latest_period = None
    latest_metrics: dict = {}
    for row in history:
        if not isinstance(row, dict) or not isinstance(row.get("metrics"), dict):
            continue
        period = str(row.get("period_end") or "")
        if latest_period is None or period >= latest_period:
            latest_period = period
            latest_metrics = row.get("metrics") or {}
    facts = company_inputs.get("facts") if isinstance(company_inputs.get("facts"), dict) else {}
    for source in (facts, latest_metrics):
        for key, value in source.items():
            if raw_actuals.get(key) is None and value is not None:
                raw_actuals[key] = value
    actuals, derived_observations = _normalized_actuals_view(raw_actuals)
    quality = package.get("financial_data_quality") if isinstance(package.get("financial_data_quality"), dict) else {}
    periods = company_inputs.get("statement_periods") or quality.get("metric_periods") or {}
    categories: dict[str, dict] = {}
    for category, metrics in _CORE_CATEGORIES.items():
        present = [metric for metric in metrics if actuals.get(metric) is not None]
        missing = [metric for metric in metrics if actuals.get(metric) is None]
        categories[category] = {
            "required": list(metrics),
            "present": present,
            "missing": missing,
            "complete": not missing,
            "status": "complete" if not missing else ("partial" if present else "missing"),
        }
    balance = actuals.get("assets") is not None and actuals.get("liabilities") is not None and actuals.get("equity") is not None
    has_cash_or_debt = actuals.get("cash_and_equivalents") is not None and (actuals.get("total_debt") is not None or actuals.get("liabilities") is not None)
    has_currency = bool(package.get("reporting_currency") or quality.get("reporting_currency"))
    has_period = bool(quality.get("annual_report_date") or (company_inputs.get("annual_filing") or {}).get("period_end"))
    has_shares = actuals.get("shares_outstanding") is not None or actuals.get("diluted_shares") is not None
    shares_basis = "reported_shares_outstanding" if actuals.get("shares_outstanding") is not None else ("derived_eps_profit" if actuals.get("diluted_shares") is not None else None)
    has_income = actuals.get("revenue") is not None and (actuals.get("operating_income") is not None or actuals.get("net_income") is not None)
    usable = bool(has_income and balance and has_cash_or_debt and has_currency and has_period and has_shares)
    missing_all = sorted({metric for row in categories.values() for metric in row["missing"] if not (metric == "shares_outstanding" and has_shares)})
    reconciliation = quality.get("statement_reconciliation") or quality.get("annual_reconciliation") or quality.get("reconciliations") or {}
    if isinstance(reconciliation, dict) and not reconciliation.get("checks"):
        reconciliation = quality.get("statement_reconciliation") or {}
    derived_inputs = bool(isinstance(reconciliation, dict) and any(row.get("metric") in {"liabilities", "total_liabilities"} for row in (reconciliation.get("derived_observations") or [])))
    reconciled = bool(isinstance(reconciliation, dict) and reconciliation.get("status") == "reconciled" and not reconciliation.get("material_differences"))
    if usable and reconciled:
        status = "sufficiently_complete_reconciled"
    elif usable:
        status = "usable_not_fully_reconciled"
    elif any(row["present"] for row in categories.values()):
        status = "partially_complete"
    else:
        status = "missing"
    return {
        "status": status,
        "usable_for_fundamental_analysis": usable,
        "reconciled": reconciled,
        "reconciliation_basis": (
            "independent_identities"
            if reconciled and not derived_inputs
            else (
                "reconciled_with_derived_liabilities" if reconciled else ("material_difference" if isinstance(reconciliation, dict) and reconciliation.get("material_differences") else "not_checked")
            )
        ),
        "categories": categories,
        "missing_observations": missing_all,
        "verified_currency_and_period": bool(has_currency and has_period),
        "verified_shares": has_shares,
        "shares_basis": shares_basis,
        "derived_observations": derived_observations,
        "verified_cash_and_debt": has_cash_or_debt,
        "income_statement_complete": categories["income"]["complete"],
        "balance_sheet_complete": categories["balance"]["complete"],
        "cash_flow_complete": categories["cash_flow"]["complete"],
        "statement_history": package.get("financial_statement_history") or {},
        "period_details": periods,
    }


__all__ = [
    "assess_statement_completeness",
    "extract_inline_statements",
    "reconcile_inline_statements",
]
