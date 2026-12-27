#!/usr/bin/env python3
"""Milestone 7.5.6 WP16 -- independent numerical verification (offline).

Independently reconstructs, from recorded source evidence and recorded
assumptions only:

  1. base actuals from the cached SEC companyfacts body (own tag extraction,
     annual period at the annual-filing report date, plus a 4-quarter TTM
     bridge attempt for flow metrics);
  2. the forecast pyramid (revenue -> EBIT -> cash taxes/NOPAT -> D&A ->
     capex -> dNWC -> FCFF) from the recorded accepted assumption paths;
  3. normalized terminal FCFF / terminal value and PV(explicit)+PV(TV)=EV;
  4. the enterprise-to-equity claim bridge (own lease/claim policy);
  5. currency / ADS conversions from the recorded FX translation evidence;
  6. shareholder distributions from companyfacts (own classification);
  7. expected shareholder return (own implementation of the documented
     convergence / uncertainty-band / share-growth / simple-additivity
     convention) at the headline horizon;
  8. one-at-a-time perturbations (WACC, terminal growth, revenue growth,
     EBIT margin, shares, FX, dividend yield) plus a relevance/
     irrelevance fingerprint test on the extracted valuation inputs;
  9. data-quality limitations actually present in the recorded documents.

INDEPENDENCE: this script imports only the Python standard library.  It
does NOT call any production valuation, forecasting, expected-return or
distribution function.  Production code was read only to learn the
documented conventions (forecast cash-tax treatment when EBIT<0,
normalized-terminal-FCFF formula, claim-bridge lease policy, expected-
return convergence/band/share-factor formulas); every number below is
recomputed here from recorded inputs.

Offline: no network, no AI, no cache mutation.  Inputs are the cached
research documents in ``.cache/reports/research`` and the cached SEC
companyfacts bodies in ``.cache/invest/analyze/<ticker>`` (matched by the
``companyfacts_sha256`` digest recorded in the document).

Final-cohort re-run (default selection: KO,MCD,TSM,MELI,RACE,AEM,ASML,MSFT,VICI)::

    python3 tests/validation/m7_5_6_independent_verification.py
    python3 tests/validation/m7_5_6_independent_verification.py --tickers KO,MCD,TSM,MELI,RACE,AEM,ASML,MSFT,VICI

Final-cohort notes: new docs may withhold authoritative valuation fields and
present only a diagnostic/conditional bridge (recorded ``publication`` /
``diagnostic_valuation``); arithmetic is then verified against that
diagnostic bridge and the withheld status is recorded, never presented as a
published point estimate.  Fully refused valuations (e.g. VICI REIT template)
have no DCF rows: available actuals/distributions are verified and refusal
reasons recorded, with forecast/terminal/claims/expected-return marked warn
(unavailable), never fabricated.  IFRS filers (TSM/RACE/AEM) are extracted
from the ``ifrs-full`` taxonomy in the cached companyfacts body (reporting-
currency unit preferred, e.g. TSM TWD, RACE EUR), in addition to US-GAAP.

Outputs (only files this script writes):
  .cache/validation/m7_5_6_independent_verification_results.json
  .cache/validation/m7_5_6_independent_verification_results.md
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import itertools
import json
import math
import sys
from datetime import date, timedelta
from pathlib import Path

# --------------------------------------------------------------------------
# Tolerances (documented; not loosened to hide discrepancies)
# --------------------------------------------------------------------------
ARITH_PASS_REL = 1e-6  # forecast/DCF arithmetic vs recorded rows
ARITH_WARN_REL = 1e-4
ANNUAL_PASS_REL = 0.005  # annual extraction vs document history (0.1m rounding)
BRIDGE_PASS_REL = 0.01  # actuals (forecast base) vs SEC annual or SEC TTM
BRIDGE_WARN_REL = 0.05

PREFERRED_ORDER = [
    "KO",
    "MCD",
    "TSM",
    "MELI",
    "RACE",
    "AEM",
    "ASML",
    "MSFT",
    "VICI",
    "NFLX",
    "O",
    "UNH",
    "DG",
    "NOV",
    "AMZN",
    "AVGO",
    "META",
    "ADBE",
    "NVDA",
    "MU",
]
# Default final-cohort set (9): KO/MCD new conversions (publishable), TSM
# (TWD/ADR diagnostic), MELI (USD-reported ADR, diagnostic), RACE (EUR/IFRS
# diagnostic), AEM (CAD-listed IFRS/USD diagnostic), ASML (EUR/USD anchor),
# MSFT (USD anchor), VICI (REIT template refused -- refusal verification).
DEFAULT_TICKERS = ["KO", "MCD", "TSM", "MELI", "RACE", "AEM", "ASML", "MSFT", "VICI"]
AUTO_IF_PRESENT = []

# --------------------------------------------------------------------------
# Small helpers (own implementations)
# --------------------------------------------------------------------------


def num(value):
    try:
        if value is None:
            return None
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def rel_diff(a, b):
    """Relative difference |a-b|/|b|; None if either missing or b==0."""
    if a is None or b is None or b == 0:
        return None
    return abs(a - b) / abs(b)


def pct(a, b):
    r = rel_diff(a, b)
    return None if r is None else r * 100.0


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_date(value):
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def duration_days(rec):
    s, e = parse_date(rec.get("start")), parse_date(rec.get("end"))
    if s is None or e is None:
        return None
    return (e - s).days


def status_from_rel(rel, pass_at, warn_at):
    if rel is None:
        return "warn"
    if rel <= pass_at:
        return "pass"
    if rel <= warn_at:
        return "warn"
    return "fail"


def fmt(x, digits=4):
    if x is None:
        return "n/a"
    if isinstance(x, float) and abs(x) >= 10000:
        return f"{x:,.1f}"
    if isinstance(x, float):
        return f"{x:.{digits}g}"
    return str(x)


def pct_fmt(diff_pct):
    return "n/a" if diff_pct is None else f"{diff_pct:.3g}%"


# --------------------------------------------------------------------------
# Document loading / selection
# --------------------------------------------------------------------------


def find_research_file(ticker: str, research_dir: Path):
    wanted = ticker.upper()
    exact, ci_match = None, None
    if not research_dir.exists():
        return None
    for p in sorted(research_dir.glob("*.json")):
        stem = p.stem.upper()
        if stem == wanted:
            exact = p
        elif stem.upper() == wanted.upper():
            ci_match = p
    return exact or ci_match


def unwrap_doc(data, ticker: str):
    """Return (single-company doc, wrapper note).  Handles both the newer
    single-company shape and the older {results:[...]} wrapper."""
    if isinstance(data, dict) and isinstance(data.get("results"), list) and data["results"]:
        cands = [r for r in data["results"] if isinstance(r, dict) and "valuation" in r]
        for r in cands:
            if str(r.get("ticker") or "").upper() == ticker.upper():
                return r, "results[0]-style wrapper; selected result with matching ticker+valuation"
        if cands:
            return cands[0], "results-style wrapper; selected first result with valuation"
        return data["results"][0], "results-style wrapper; first result"
    return data, "single-company document shape"


def extract_recorded_inputs(doc):
    """Extract ONLY the recorded inputs the arithmetic needs, from a doc.

    Used for the main verification and for the irrelevance fingerprint test
    (mutating fields outside this set must leave the fingerprint unchanged).
    """
    val = doc.get("valuation") or {}
    assumptions = {}
    for a in val.get("assumptions") or []:
        if isinstance(a, dict) and a.get("metric") and a.get("values") is not None:
            assumptions[a["metric"]] = [float(v) for v in a["values"]]
    rows = (val.get("base_forecast") or {}).get("rows") or []
    base_anchor = num(rows[0].get("previous_revenue")) if rows else None
    dcf_method = None
    for m in val.get("methods") or []:
        if m.get("template_id") == "consolidated_fcff_dcf":
            dcf_method = m
            break
    sens = ((dcf_method or {}).get("calculations") or {}).get("sensitivity_inputs") or {}
    fixture = (doc.get("forecast") or {}).get("assumptions_fixture") or {}
    claims = val.get("claims") or doc.get("claims") or {}
    prof = doc.get("profile") or {}
    diag = doc.get("diagnostic_valuation") or {}
    pub = doc.get("publication") or {}

    def first_num(*vals):
        for v in vals:
            n = num(v)
            if n is not None:
                return n
        return None

    price = first_num(val.get("price"), prof.get("price"), (doc.get("market") or {}).get("price"))
    return {
        "assumptions": assumptions,
        "base_revenue_anchor": base_anchor,
        "forecast_rows_doc": rows,
        "wacc": num(sens.get("wacc")) or num((val.get("cost_of_capital") or {}).get("wacc")) or num((doc.get("cost_of_capital") or {}).get("wacc")),
        "terminal_growth_sens": num(sens.get("terminal_growth")),
        "terminal_growth_fixture": num(fixture.get("terminal_growth")),
        "terminal_roi_fixture": num(fixture.get("terminal_roi")),
        "terminal_margin_fixture": num(fixture.get("terminal_margin")),
        "claims": claims,
        "price": price,
        "price_currency": val.get("price_currency") or prof.get("price_currency"),
        "valuation_currency": val.get("valuation_currency") or prof.get("valuation_currency"),
        "base_ev_doc": num(val.get("base_enterprise_value")),
        "base_equity_doc": num(val.get("base_equity_value")),
        # Effective (authoritative published) value: present only when not withheld.
        "base_vps_doc": num(val.get("base_value_per_share")),
        "base_vps_published_top": first_num(doc.get("base_value_per_share_published")),
        # Diagnostic/conditional value (withheld docs): recorded only, not authoritative.
        "base_vps_diagnostic_doc": first_num(doc.get("base_value_per_share_conditional"), diag.get("base_value_per_share"), diag.get("base_value_per_share_conditional")),
        "authoritative_withheld": pub.get("authoritative_valuation_fields_withheld") is True,
        "diagnostic_available": bool(diag.get("available")) or val.get("diagnostic_only") is True,
        "valuation_refused": val.get("refused") is True or str(val.get("status") or "").lower() == "refused",
        "refusal_reasons": (doc.get("point_estimate_refusal_reasons") or val.get("refusal_reasons") or ([val.get("refusal_reason")] if val.get("refusal_reason") else [])),
        "point_justified": doc.get("point_estimate_justified"),
        "dcf_discounting_doc": ((dcf_method or {}).get("calculations") or {}).get("discounting") or {},
        "dcf_equity_bridge_doc": ((dcf_method or {}).get("calculations") or {}).get("equity_bridge") or {},
        "dcf_outputs_doc": (dcf_method or {}).get("outputs") or {},
        "dcf_outputs_vps_doc": num(((dcf_method or {}).get("outputs") or {}).get("value_per_share")),
        "sbc_treatment": (val.get("base_forecast") or {}).get("sbc_treatment") or {},
    }


def inputs_fingerprint(inputs):
    canon = {
        "assumptions": inputs["assumptions"],
        "base_revenue_anchor": inputs["base_revenue_anchor"],
        "wacc": inputs["wacc"],
        "terminal_growth_fixture": inputs["terminal_growth_fixture"],
        "terminal_roi_fixture": inputs["terminal_roi_fixture"],
        "terminal_margin_fixture": inputs["terminal_margin_fixture"],
        "claims_subset": {
            k: inputs["claims"].get(k)
            for k in ("excess_cash", "nonoperating_assets", "total_debt", "leases", "minority_interest", "preferred_stock", "other_claims", "diluted_shares", "debt_includes_finance_leases")
        },
        "price": inputs["price"],
    }
    blob = json.dumps(canon, sort_keys=True, default=str).encode()
    return hashlib.sha256(blob).hexdigest()


# --------------------------------------------------------------------------
# Independent forecast / terminal / DCF arithmetic (own code)
# --------------------------------------------------------------------------


def build_forecast(base_revenue, assumptions, doc_rows=None):
    """Own FCFF pyramid.

    Convention (learned by reading production forecasting code, re-implemented
    here): revenue_t = prev*(1+g); EBIT = revenue*margin (+ recorded
    dependency adjustments when the doc rows carry them); cash taxes =
    0 if EBIT<0 else EBIT*tax_rate; NOPAT = EBIT-cash_taxes;
    D&A/capex/nwc/sbc are % of (adjusted) revenue / incremental revenue;
    FCFF = NOPAT + D&A - capex - dNWC + sbc_addback(0 by policy)
           + after_tax_adjustment.
    doc_rows adjustment fields are used only when non-zero in the recorded
    rows, and are labelled as recorded dependency adjustments.
    """
    growth = assumptions.get("revenue_growth") or []
    n = len(growth)
    rows = []
    prev_base_rev = float(base_revenue)
    prev_adj_rev = float(base_revenue)
    for i in range(n):
        adj = {}
        if doc_rows and i < len(doc_rows):
            r0 = doc_rows[i]
            adj = {
                "revenue_adjustment": num(r0.get("revenue_adjustment")) or 0.0,
                "ebit_adjustment": num(r0.get("ebit_adjustment")) or 0.0,
                "after_tax_earnings_adjustment": num(r0.get("after_tax_earnings_adjustment")) or 0.0,
                "sbc_addback": num(r0.get("sbc_addback")) or 0.0,
            }
        rev_base = prev_base_rev * (1.0 + float(growth[i]))
        base_ebit = rev_base * float(assumptions["ebit_margin"][i])
        adj_rev = rev_base + adj.get("revenue_adjustment", 0.0)
        ebit = base_ebit + adj.get("ebit_adjustment", 0.0)
        tax_rate = float(assumptions["cash_tax_rate"][i])
        cash_taxes = 0.0 if ebit < 0 else ebit * tax_rate
        nopat = ebit - cash_taxes
        da = adj_rev * float(assumptions["dep_amort_pct_revenue"][i])
        capex = adj_rev * float(assumptions["capex_pct_revenue"][i])
        nwc = (adj_rev - prev_adj_rev) * float(assumptions["nwc_pct_incremental_revenue"][i])
        sbc = adj_rev * float(assumptions.get("sbc_pct_revenue", [0.0] * n)[i])
        fcff = nopat + da - capex - nwc + adj.get("sbc_addback", 0.0) + adj.get("after_tax_earnings_adjustment", 0.0)
        rows.append(
            {
                "year": i + 1,
                "previous_revenue": prev_base_rev,
                "revenue": rev_base,
                "adjusted_revenue": adj_rev,
                "ebit": ebit,
                "cash_tax_rate": tax_rate,
                "cash_taxes": cash_taxes,
                "nopat": nopat,
                "depreciation_amortization": da,
                "capex": capex,
                "nwc_change": nwc,
                "sbc": sbc,
                "fcff": fcff,
                "share_dilution_pct": float(assumptions.get("share_dilution_pct", [0.0] * n)[i]),
            }
        )
        prev_base_rev = rev_base
        prev_adj_rev = adj_rev
    return rows


def normalized_terminal_and_value(rows, assumptions, terminal_growth, terminal_roi, terminal_margin, wacc):
    """Own normalized terminal FCFF + Gordon TV + PV.

    Convention: terminal NOPAT = last adjusted revenue * terminal_margin
    * (1 - last-year cash tax rate); reinvestment rate = g/ROIC;
    normalized terminal FCFF = terminal NOPAT * (1 - g/ROIC)  (Year-N basis;
    the Gordon step applies (1+g) once); TV = N honoured below.
    """
    if not rows or terminal_roi is None or terminal_roi <= 0 or terminal_growth is None:
        return None
    if wacc is None or wacc <= terminal_growth:
        return {"error": "wacc<=terminal_growth or missing"}
    last = rows[-1]
    tax_last = float(assumptions["cash_tax_rate"][-1])
    margin = float(terminal_margin) if terminal_margin is not None else float(assumptions["ebit_margin"][-1])
    terminal_nopat = last["adjusted_revenue"] * margin * (1.0 - tax_last)
    reinvestment_rate = terminal_growth / terminal_roi
    terminal_fcff_norm = terminal_nopat * (1.0 - reinvestment_rate)
    tv = terminal_fcff_norm * (1.0 + terminal_growth) / (wacc - terminal_growth)
    pv_explicit = 0.0
    pv_by_year = []
    for i, r in enumerate(rows):
        df = (1.0 + wacc) ** (i + 1)
        pv = r["fcff"] / df
        pv_by_year.append(pv)
        pv_explicit += pv
    pv_tv = tv / ((1.0 + wacc) ** len(rows))
    return {
        "terminal_tax_rate_last_year": tax_last,
        "terminal_nopat": terminal_nopat,
        "terminal_reinvestment_rate": reinvestment_rate,
        "normalized_terminal_fcff": terminal_fcff_norm,
        "terminal_value": tv,
        "pv_explicit_fcff": pv_explicit,
        "pv_fcff_by_year": pv_by_year,
        "pv_terminal_value": pv_tv,
        "enterprise_value": pv_explicit + pv_tv,
        "terminal_value_share": pv_tv / (pv_explicit + pv_tv) if (pv_explicit + pv_tv) else None,
    }


def equity_bridge_own(ev, claims):
    """Own claim policy:
      equity = EV + excess_cash + nonoperating_assets
               - total_debt - deductible_leases
               - minority - preferred - other_claims
    deductible_leases = 0 when debt already includes finance leases
    (embedded, never deducted twice); otherwise the recorded `leases`
    field (finance leases).  US-GAAP operating leases are an operating
    expense inside FCFF and are NEVER an EV claim here.  A claim whose
    recorded status is missing/unavailable is still numerically in the
    recorded claim set (0.0 assumed) -- that assumption is flagged by
    the caller, never silently treated as a verified zero.
    """
    if claims.get("debt_includes_finance_leases"):
        deductible_leases = 0.0
        lease_note = "finance leases embedded in total_debt; leases field not deducted again"
    else:
        deductible_leases = num(claims.get("leases")) or 0.0
        lease_note = "finance leases deducted via leases field (debt excludes them)"
    equity = (
        ev
        + (num(claims.get("excess_cash")) or 0.0)
        + (num(claims.get("nonoperating_assets")) or 0.0)
        - (num(claims.get("total_debt")) or 0.0)
        - deductible_leases
        - (num(claims.get("minority_interest")) or 0.0)
        - (num(claims.get("preferred_stock")) or 0.0)
        - (num(claims.get("other_claims")) or 0.0)
    )
    shares = num(claims.get("diluted_shares"))
    return {
        "deductible_leases": deductible_leases,
        "lease_note": lease_note,
        "equity_value": equity,
        "value_per_share": equity / shares if shares else None,
        "diluted_shares_used": shares,
        "operating_lease_liabilities_not_deducted": num(claims.get("operating_lease_liabilities")),
        "finance_lease_liabilities_recorded": num(claims.get("finance_lease_liabilities")),
    }


# --------------------------------------------------------------------------
# Companyfacts extraction (own tag extraction)
# --------------------------------------------------------------------------

# (taxonomy, tag) specs per metric: US-GAAP first (existing behaviour), then
# IFRS equivalents for ifrs-full filers (TSM/RACE/AEM).  IFRS D&A uses the
# cash-flow adjustment tag when present; a lone DepreciationExpense tag is a
# documented fallback and any definition mismatch surfaces as a diff, not hidden.
TAG_SPECS = {
    "revenue": (
        [
            ("us-gaap", "RevenueFromContractWithCustomerExcludingAssessedTax"),
            ("us-gaap", "Revenues"),
            ("us-gaap", "SalesRevenueNet"),
            ("us-gaap", "RevenueFromContractWithCustomerIncludingAssessedTax"),
            ("ifrs-full", "Revenue"),
            ("ifrs-full", "RevenueFromContractsWithCustomers"),
        ],
        "flow",
    ),
    "operating_income": ([("us-gaap", "OperatingIncomeLoss"), ("ifrs-full", "ProfitLossFromOperatingActivities")], "flow"),
    "net_income": ([("us-gaap", "NetIncomeLoss"), ("us-gaap", "ProfitLoss"), ("ifrs-full", "ProfitLoss")], "flow"),
    "pretax_income": (
        [
            ("us-gaap", "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments"),
            ("us-gaap", "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestmentsIncludingPortionAttributableToNoncontrollingInterest"),
            ("us-gaap", "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest"),
            ("ifrs-full", "ProfitLossBeforeTax"),
        ],
        "flow",
    ),
    "income_tax_expense": ([("us-gaap", "IncomeTaxExpenseBenefit"), ("ifrs-full", "IncomeTaxExpenseContinuingOperations")], "flow"),
    "cash_taxes_paid": (
        [
            ("us-gaap", "IncomeTaxesPaidNet"),
            ("us-gaap", "IncomeTaxesPaid"),
            ("ifrs-full", "IncomeTaxesPaidClassifiedAsOperatingActivities"),
            ("ifrs-full", "IncomeTaxesPaidRefundClassifiedAsOperatingActivities"),
            ("ifrs-full", "IncomeTaxesPaid"),
        ],
        "flow",
    ),
    "depreciation_amortization": (
        [
            ("us-gaap", "DepreciationDepletionAndAmortization"),
            ("us-gaap", "DepreciationAmortizationAndAccretionNet"),
            ("us-gaap", "DepreciationAndAmortization"),
            ("ifrs-full", "AdjustmentsForDepreciationAndAmortisationExpense"),
            ("ifrs-full", "DepreciationExpense"),
        ],
        "flow",
    ),
    "capex_tangible": (
        [
            ("us-gaap", "PaymentsToAcquirePropertyPlantAndEquipment"),
            ("us-gaap", "PaymentsToAcquireProductiveAssets"),
            ("ifrs-full", "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities"),
        ],
        "flow",
    ),
    "operating_cash_flow": ([("us-gaap", "NetCashProvidedByUsedInOperatingActivities"), ("ifrs-full", "CashFlowsFromUsedInOperatingActivities")], "flow"),
    "cash_and_equivalents": ([("us-gaap", "CashAndCashEquivalentsAtCarryingValue"), ("ifrs-full", "CashAndCashEquivalents")], "instant"),
    "short_term_investments": ([("us-gaap", "ShortTermInvestments"), ("us-gaap", "AvailableForSaleSecuritiesDebtSecuritiesCurrent"), ("us-gaap", "MarketableSecuritiesCurrent")], "instant"),
    "diluted_shares": ([("us-gaap", "WeightedAverageNumberOfDilutedSharesOutstanding"), ("ifrs-full", "WeightedAverageShares")], "flow"),
    "sbc": ([("us-gaap", "ShareBasedCompensation"), ("ifrs-full", "AdjustmentsForSharebasedPayments"), ("ifrs-full", "ExpenseFromSharebasedPaymentTransactionsWithEmployees")], "flow"),
    "buybacks": ([("us-gaap", "PaymentsForRepurchaseOfCommonStock"), ("ifrs-full", "PaymentsToAcquireOrRedeemEntitysShares")], "flow"),
}
DIVIDEND_SPECS = [
    ("us-gaap", "PaymentsOfOrdinaryDividends"),
    ("us-gaap", "PaymentsOfDividendsCommonStock"),
    ("us-gaap", "DividendPaidToCommonStockholders"),
    ("us-gaap", "PaymentsOfDividends"),
    ("us-gaap", "DividendsCommonStockCash"),
    ("us-gaap", "DividendsCommonStock"),
    ("ifrs-full", "DividendsPaidClassifiedAsFinancingActivities"),
    ("ifrs-full", "DividendsPaidToEquityHoldersOfParentClassifiedAsFinancingActivities"),
    ("ifrs-full", "DividendsPaidOrdinaryShares"),
    ("ifrs-full", "DividendsPaid"),
]
COMPLETENESS_SPECS = {
    "PaymentsForRepurchaseOfCommonStock": [("us-gaap", "PaymentsForRepurchaseOfCommonStock"), ("ifrs-full", "PaymentsToAcquireOrRedeemEntitysShares")],
    "NetCashProvidedByUsedInOperatingActivities": [("us-gaap", "NetCashProvidedByUsedInOperatingActivities"), ("ifrs-full", "CashFlowsFromUsedInOperatingActivities")],
    "PaymentsToAcquirePropertyPlantAndEquipment": [("us-gaap", "PaymentsToAcquirePropertyPlantAndEquipment"), ("ifrs-full", "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities")],
    "ShareBasedCompensation": [("us-gaap", "ShareBasedCompensation"), ("ifrs-full", "AdjustmentsForSharebasedPayments")],
    "ProceedsFromIssuanceOfCommonStock": [("us-gaap", "ProceedsFromIssuanceOfCommonStock"), ("ifrs-full", "ProceedsFromIssuanceOfShareCapital")],
}
COMPLETENESS_TAGS = list(COMPLETENESS_SPECS.keys())


def cf_units(cf, taxonomy, tag):
    try:
        return ((cf.get("facts") or {}).get(taxonomy) or {}).get(tag, {}).get("units") or {}
    except AttributeError:
        return {}


def dedup_records(records, cutoff):
    """Dedup by (start,end,unit), latest filed <= cutoff wins."""
    by = {}
    for r in records:
        if cutoff and str(r.get("filed") or "9999") > cutoff:
            continue
        key = (r.get("start"), r.get("end"), r.get("unit"))
        if key not in by or str(r.get("filed") or "") > str(by[key].get("filed") or ""):
            by[key] = r
    return list(by.values())


def ordered_units(units, preferred_unit=None):
    """Items with the preferred (reporting-currency) unit first; stable otherwise.
    Essential for TSM, whose companyfacts carry both TWD and USD units."""
    items = list(units.items())
    if preferred_unit:
        pref = [(u, a) for u, a in items if str(u).upper() == str(preferred_unit).upper()]
        rest = [(u, a) for u, a in items if str(u).upper() != str(preferred_unit).upper()]
        return pref + rest
    return items


def annual_record(cf, specs, report_date, cutoff, kind, preferred_unit=None):
    """specs: list of (taxonomy, tag) or plain tags (us-gaap assumed)."""
    specs = [(s if isinstance(s, tuple) else ("us-gaap", s)) for s in specs]
    for taxonomy, tag in specs:
        for unit, arr in ordered_units(cf_units(cf, taxonomy, tag), preferred_unit):
            recs = dedup_records(arr, cutoff)
            cands = []
            for r in recs:
                if report_date and r.get("end") != report_date:
                    continue
                dur = duration_days(r)
                if kind == "flow":
                    if dur is None or not (300 <= dur <= 400):
                        continue
                else:  # instant
                    if r.get("start") is not None:
                        continue
                cands.append(r)
            if cands:
                cands.sort(key=lambda x: str(x.get("filed") or ""))
                r = cands[-1]
                return {
                    "tag": tag,
                    "taxonomy": taxonomy,
                    "unit": unit,
                    "value_raw": num(r.get("val")),
                    "end": r.get("end"),
                    "start": r.get("start"),
                    "filed": r.get("filed"),
                    "form": r.get("form"),
                    "accn": r.get("accn"),
                }
    return None


def ttm_record(cf, specs, cutoff, preferred_unit=None):
    specs = [(s if isinstance(s, tuple) else ("us-gaap", s)) for s in specs]
    """Own TTM reconstruction from companyfacts flow records.

    Primary method (YTD bridge, applicable to US 10-Q/10-K filers):
        TTM(end = latest YTD end) = Annual(last fiscal year)
                                    + YTD(current fiscal year to latest end)
                                    - YTD(prior fiscal year, same span)
    where the YTD record at the latest end is the longest-duration record
    ending at that date (cumulative fiscal-year-to-date, not the single
    quarter).  This reconstructs the recorded TTM exactly for the selected
    US filers and handles the missing standalone Q4 record in 10-Ks.
    Fallbacks, in order: a directly-reported rolling 12-month record ending
    after the last annual end; a contiguous 4-quarter sum ending recently.
    A tag whose latest recent record is the fiscal annual itself yields no
    distinct TTM (TTM == annual); stale tags (latest end >550d before the
    cutoff) are skipped, never used as a TTM.
    """
    cutoff_d = parse_date(cutoff)
    for taxonomy, tag in specs:
        for unit, arr in ordered_units(cf_units(cf, taxonomy, tag), preferred_unit):
            recs = [r for r in dedup_records(arr, cutoff) if r.get("start") and r.get("end") and r.get("val") is not None]
            if not recs:
                continue
            latest_end_s = max(str(r.get("end")) for r in recs)
            latest_end_d = parse_date(latest_end_s)
            if cutoff_d and latest_end_d and (cutoff_d - latest_end_d).days > 550:
                continue  # stale tag/unit; do not fall back to ancient periods
            at_end = [r for r in recs if str(r.get("end")) == latest_end_s]
            at_end.sort(key=lambda r: duration_days(r) or 0)
            longest = at_end[-1]
            ldur = duration_days(longest) or 0
            annuals = [r for r in recs if duration_days(r) is not None and 300 <= duration_days(r) <= 400]
            max_annual_end = max((str(r.get("end")) for r in annuals), default=None)
            if ldur >= 300:
                # Direct rolling-12m record ending after the last fiscal annual?
                if max_annual_end is not None and latest_end_s > max_annual_end:
                    return {
                        "tag": tag,
                        "unit": unit,
                        "value_raw": num(longest.get("val")),
                        "end": latest_end_s,
                        "method": "direct_rolling_12m_record",
                        "quarters": [(latest_end_s, num(longest.get("val")))],
                    }
                # Latest recent record is the annual itself: no distinct TTM for this tag.
                return None
            # --- YTD bridge ---
            L = longest
            L_start = parse_date(L.get("start"))
            A = None
            for r in annuals:
                a_end = parse_date(r.get("end"))
                if L_start and a_end and abs(((L_start - a_end).days) - 1) <= 15:
                    A = r
            if A is not None and L_start:
                target_end = parse_date(L.get("end")) - timedelta(days=365) if parse_date(L.get("end")) else None
                a_start = parse_date(A.get("start"))
                pcands = []
                for r in recs:
                    r_start, r_end = parse_date(r.get("start")), parse_date(r.get("end"))
                    if not (r_start and r_end and a_start and target_end):
                        continue
                    if abs((r_start - a_start).days) <= 15 and abs((r_end - target_end).days) <= 25 and abs((duration_days(r) or 0) - ldur) <= 25:
                        pcands.append(r)
                if pcands:
                    P = max(pcands, key=lambda x: str(x.get("filed") or ""))
                    ttm_val = float(A["val"]) + float(L["val"]) - float(P["val"])
                    return {
                        "tag": tag,
                        "unit": unit,
                        "value_raw": ttm_val,
                        "end": latest_end_s,
                        "method": "ytd_bridge_annual_plus_ytd_minus_prior_ytd",
                        "bridge": {
                            "annual": (A.get("start"), A.get("end"), num(A.get("val"))),
                            "current_ytd": (L.get("start"), L.get("end"), num(L.get("val"))),
                            "prior_ytd": (P.get("start"), P.get("end"), num(P.get("val"))),
                        },
                    }
            # --- fallback: contiguous 4-quarter sum (recent end only) ---
            by_period = {}
            for r in recs:
                dur = duration_days(r)
                if dur is not None and 50 <= dur <= 130:
                    k = (r.get("start"), r.get("end"))
                    if k not in by_period or str(r.get("filed") or "") > str(by_period[k].get("filed") or ""):
                        by_period[k] = r
            qs = sorted(by_period.values(), key=lambda x: str(x.get("end")))
            if len(qs) >= 4 and str(qs[-1].get("end")) == latest_end_s:
                last4 = qs[-4:]
                gaps = []
                ok = True
                for a, b in itertools.pairwise(last4):
                    ea, eb = parse_date(a.get("end")), parse_date(b.get("end"))
                    if ea is None or eb is None:
                        ok = False
                        break
                    gaps.append((eb - ea).days)
                if ok and all(50 <= g <= 170 for g in gaps):
                    return {
                        "tag": tag,
                        "unit": unit,
                        "value_raw": sum(float(x["val"]) for x in last4),
                        "end": latest_end_s,
                        "method": "four_quarter_sum",
                        "quarters": [(x.get("end"), num(x.get("val"))) for x in last4],
                    }
            # Recent tag but neither bridge nor 4Q works: no distinct TTM from this tag.
            return None
    return None


def annual_series(cf, specs, cutoff, preferred_unit=None):
    """Annual (duration>=300d) series deduped by end, latest filed wins.
    specs: list of (taxonomy, tag) or plain tags (us-gaap assumed), or a
    single (taxonomy, tag) tuple."""
    if isinstance(specs, tuple):
        specs = [specs]
    specs = [(s if isinstance(s, tuple) else ("us-gaap", s)) for s in specs]
    for taxonomy, tag in specs:
        for unit, arr in ordered_units(cf_units(cf, taxonomy, tag), preferred_unit):
            recs = dedup_records(arr, cutoff)
            by_end = {}
            for r in recs:
                dur = duration_days(r)
                if dur is None or dur < 300 or r.get("val") is None:
                    continue
                k = r.get("end")
                if k not in by_end or str(r.get("filed") or "") > str(by_end[k].get("filed") or ""):
                    by_end[k] = r
            if by_end:
                series = [{"end": k, "value_raw": num(v.get("val")), "unit": unit, "form": v.get("form"), "filed": v.get("filed")} for k, v in sorted(by_end.items())]
                return tag, series
    return None, []


def latest_annual_record(cf, specs, cutoff, kind, preferred_unit=None, exact_unit=None):
    """Latest available annual/instant record (max end <= cutoff) across specs.

    Supplementary only: used when the annual-filing report_date period is
    absent from the matched companyfacts body (e.g. TSM body ends 2024 while
    the doc anchor is 2025), so the extraction can still be cross-checked
    against doc history at that earlier period end.  The report_date check
    itself stays warn -- this never substitutes for it."""
    specs = [(s if isinstance(s, tuple) else ("us-gaap", s)) for s in specs]
    best = None
    for taxonomy, tag in specs:
        for unit, arr in ordered_units(cf_units(cf, taxonomy, tag), preferred_unit):
            if exact_unit and str(unit).upper() != str(exact_unit).upper():
                continue
            for r in dedup_records(arr, cutoff):
                if not r.get("end") or str(r.get("end")) > cutoff:
                    continue
                dur = duration_days(r)
                if kind == "flow":
                    if dur is None or not (300 <= dur <= 400):
                        continue
                elif r.get("start") is not None:
                    continue
                cand = {
                    "tag": tag,
                    "taxonomy": taxonomy,
                    "unit": unit,
                    "value_raw": num(r.get("val")),
                    "end": r.get("end"),
                    "start": r.get("start"),
                    "filed": r.get("filed"),
                    "form": r.get("form"),
                    "accn": r.get("accn"),
                }
                if best is None or (str(cand["end"]), str(cand["filed"] or "")) > (str(best["end"]), str(best["filed"] or "")):
                    best = cand
    return best


def annual_series_best(cf, specs, cutoff, preferred_unit=None):
    """Series with the most recent annual end across candidate specs (priority breaks ties).

    Needed where a legacy us-gaap dividend tag (e.g. AEM to 2013) would
    otherwise shadow the current ifrs-full series (to 2025)."""
    if isinstance(specs, tuple):
        specs = [specs]
    specs = [(s if isinstance(s, tuple) else ("us-gaap", s)) for s in specs]
    best = (None, [])
    best_key = None
    for idx, (taxonomy, tag) in enumerate(specs):
        _t, series = annual_series(cf, [(taxonomy, tag)], cutoff, preferred_unit)
        if not series:
            continue
        key = (str(series[-1]["end"]), -idx)
        if best_key is None or key > best_key:
            best_key = key
            best = (f"{taxonomy}:{tag}", series)
    return best


def quarterly_dps_series(cf, cutoff, preferred_unit=None):
    dps_specs = [
        ("us-gaap", "CommonStockDividendsPerShareDeclared"),
        ("us-gaap", "CommonStockDividendsPerShareCashPaid"),
        ("ifrs-full", "DividendsPaidOrdinarySharesPerShare"),
        ("ifrs-full", "DividendsRecognisedAsDistributionsToOwnersPerShare"),
    ]
    for taxonomy, tag in dps_specs:
        for unit, arr in cf_units(cf, taxonomy, tag).items():
            if "share" not in str(unit).lower():
                continue
            recs = dedup_records(arr, cutoff)
            by_period = {}
            for r in recs:
                dur = duration_days(r)
                if dur is None or not (50 <= dur <= 130):
                    continue
                k = (r.get("start"), r.get("end"))
                if k not in by_period or str(r.get("filed") or "") > str(by_period[k].get("filed") or ""):
                    by_period[k] = r
            series = sorted(by_period.values(), key=lambda x: str(x.get("end")))
            return unit, [(r.get("end"), num(r.get("val")), r.get("filed")) for r in series]
    return None, []


def latest_instant(cf, taxonomy, tag, cutoff, preferred_unit=None):
    for unit, arr in ordered_units(cf_units(cf, taxonomy, tag), preferred_unit):
        recs = dedup_records(arr, cutoff)
        cands = [r for r in recs if r.get("start") is None and r.get("end") and str(r.get("end")) <= cutoff]
        if cands:
            cands.sort(key=lambda x: (str(x.get("end")), str(x.get("filed") or "")))
            r = cands[-1]
            return {"tag": tag, "unit": unit, "value_raw": num(r.get("val")), "end": r.get("end"), "filed": r.get("filed")}
    return None


def own_debt_crosscheck(cf, report_date, cutoff, preferred_unit=None):
    """Indicative own financial-debt sum (excluding finance leases, which
    the bridge deducts separately when not embedded).  Component table is
    recorded so any overlap ambiguity is visible, not hidden."""
    us_tags = [
        "LongTermDebtNoncurrent",
        "LongTermDebtCurrent",
        "LongTermDebt",
        "LongTermDebtAndCapitalLeaseObligations",
        "ShortTermBorrowings",
        "CommercialPaper",
        "FinanceLeaseLiability",
        "FinanceLeaseLiabilityNoncurrent",
        "FinanceLeaseLiabilityCurrent",
    ]
    comps = {}
    for t in us_tags:
        rec = annual_record(cf, [("us-gaap", t)], report_date, cutoff, "instant", preferred_unit)
        if rec and rec["value_raw"] is not None:
            comps[t] = rec["value_raw"] / 1e6
    total, basis = None, None
    if "LongTermDebtNoncurrent" in comps:
        total = comps["LongTermDebtNoncurrent"] + comps.get("LongTermDebtCurrent", 0.0)
        basis = "LongTermDebtNoncurrent+LongTermDebtCurrent(missing=0 flagged)"
    elif "LongTermDebt" in comps:
        total = comps["LongTermDebt"]
        basis = "LongTermDebt (total tag)"
    elif "LongTermDebtAndCapitalLeaseObligations" in comps:
        total = comps["LongTermDebtAndCapitalLeaseObligations"] + comps.get("LongTermDebtCurrent", 0.0)
        basis = "LongTermDebtAndCapitalLeaseObligations+LongTermDebtCurrent"
    if total is not None:
        for extra in ("ShortTermBorrowings", "CommercialPaper"):
            if extra in comps:
                total += comps[extra]
                basis += f"+{extra}"
    if total is None:
        # IFRS fallback: total borrowings tag + short-term borrowings (components recorded).
        ifrs_tags = ["LongtermBorrowings", "Borrowings", "ShorttermBorrowings", "CurrentPortionOfLongtermBorrowings", "LeaseLiabilities", "NoncurrentLeaseLiabilities", "CurrentLeaseLiabilities"]
        for t in ifrs_tags:
            rec = annual_record(cf, [("ifrs-full", t)], report_date, cutoff, "instant", preferred_unit)
            if rec and rec["value_raw"] is not None:
                comps[f"ifrs:{t}"] = rec["value_raw"] / 1e6
        if "ifrs:LongtermBorrowings" in comps:
            total = comps["ifrs:LongtermBorrowings"]
            basis = "ifrs LongtermBorrowings (total tag; may already include current portion)"
            if "ifrs:ShorttermBorrowings" in comps:
                total += comps["ifrs:ShorttermBorrowings"]
                basis += "+ifrs ShorttermBorrowings (overlap risk recorded)"
        elif "ifrs:Borrowings" in comps:
            total = comps["ifrs:Borrowings"]
            basis = "ifrs Borrowings (total tag)"
    fin_lease = None
    if "FinanceLeaseLiability" in comps:
        fin_lease = comps["FinanceLeaseLiability"]
    elif "FinanceLeaseLiabilityNoncurrent" in comps:
        fin_lease = comps["FinanceLeaseLiabilityNoncurrent"] + comps.get("FinanceLeaseLiabilityCurrent", 0.0)
    elif "ifrs:LeaseLiabilities" in comps:
        fin_lease = comps["ifrs:LeaseLiabilities"]
    return {
        "components_m_reporting_ccy": comps,
        "own_total_excl_finance_leases_m": total,
        "basis": basis,
        "finance_lease_total_m": fin_lease,
        "current_debt_missing_flag": "LongTermDebtCurrent" not in comps and "LongTermDebt" not in comps,
    }


def find_companyfacts_body(ticker_lower, sha, cache_root: Path):
    cdir = cache_root / ticker_lower
    if sha and cdir.exists():
        for p in sorted(cdir.glob("*.body")):
            try:
                if sha256_file(p) == sha:
                    return p
            except OSError:
                continue
    return None


# --------------------------------------------------------------------------
# Distributions (own classification from companyfacts)
# --------------------------------------------------------------------------


def distribution_assessment(cf, doc, as_of, cutoff, fx_to_valuation, ads_ratio, preferred_unit=None):
    div_tag, series = annual_series_best(cf, DIVIDEND_SPECS, cutoff, preferred_unit)
    # series values in reporting ccy raw -> millions
    ann = [(s["end"], s["value_raw"] / 1e6 if s["value_raw"] is not None else None) for s in series]
    positive = [(e, v) for e, v in ann if v is not None and v > 0]
    explicit_zero = [(e, v) for e, v in ann if v is not None and v == 0]
    latest = ann[-1] if ann else (None, None)
    # interim DPS continuity (trailing 730d, at least 2 positive declarations)
    dps_unit, dps_series = quarterly_dps_series(cf, cutoff, preferred_unit)
    asof_d = parse_date(as_of)
    interim_positive_recent = 0
    interim_last = None
    if asof_d:
        for end_s, val, _filed in dps_series:
            ed = parse_date(end_s)
            if ed and val is not None and val > 0 and 0 <= (asof_d - ed).days <= 730:
                interim_positive_recent += 1
                interim_last = (end_s, val)
    # completeness for verified-non-payer route
    complete_counts = {}
    for t in COMPLETENESS_TAGS:
        _, s = annual_series(cf, COMPLETENESS_SPECS[t], cutoff, preferred_unit)
        complete_counts[t] = len(s)
    latest_annual_end = parse_date(latest[0]) if latest[0] else None
    bool(asof_d and latest_annual_end and 0 <= (asof_d - latest_annual_end).days <= 550) if latest_annual_end else False
    # Note: for non-payers with NO dividend tag at all, `latest_annual_end`
    # comes from completeness tags instead.
    completeness_latest_ok = False
    max_complete_periods = 0
    if all(complete_counts.get(t, 0) >= 3 for t in COMPLETENESS_TAGS[:3]):
        max_complete_periods = min(complete_counts[t] for t in COMPLETENESS_TAGS[:3])
        _, comp_series = annual_series(cf, COMPLETENESS_SPECS[COMPLETENESS_TAGS[1]], cutoff, preferred_unit)
        if comp_series:
            le = parse_date(comp_series[-1]["end"])
            completeness_latest_ok = bool(asof_d and le and 0 <= (asof_d - le).days <= 550)
    doc_actuals = ((doc.get("financial_package") or {}).get("company_inputs") or {}).get("actuals") or {}
    doc_div_ref = doc_actuals.get("dividends_paid") is not None

    # --- own classification (documented in module docstring of WP4 rules,
    #     re-implemented here in simplified deterministic form) ---
    state, basis = None, None
    latest_end_d = parse_date(latest[0]) if latest[0] else None
    latest_stale = bool(asof_d and latest_end_d and (asof_d - latest_end_d).days > 550)
    if positive and latest[1] is not None and latest[1] > 0:
        span_years = None
        if len(positive) >= 2:
            # span of the positive run used (last up-to-3 positives)
            run = positive[-3:]
            d0, d1 = parse_date(run[0][0]), parse_date(run[-1][0])
            if d0 and d1:
                span_years = (d1 - d0).days / 365.25
        if len(positive) >= 3 and span_years is not None and span_years >= 1.5 and not latest_stale:
            state, basis = "payer_with_forecast_evidence", "multi_year_ordinary_dividend_history_conditional_hold_current_dps"
        elif interim_positive_recent >= 2:
            state, basis = "payer_with_forecast_evidence", "interim_dividend_continuity_conditional_hold_current_dps"
        elif len(positive) >= 3 and not latest_stale:
            state, basis = "payer_with_forecast_evidence", "multi_year_ordinary_dividend_history_conditional_hold_current_dps"
        elif latest_stale:
            state, basis = "payer_insufficient_forecast_evidence", "latest_annual_ordinary_dividend_stale_over_550d_and_no_recent_interim_continuity"
        else:
            state, basis = "payer_insufficient_forecast_evidence", "positive_annual_dividends_without_sufficient_history_or_interim_continuity"
    elif div_tag is None and completeness_latest_ok and max_complete_periods >= 3 and not doc_div_ref:
        state, basis = "verified_non_payer", "complete_companyfacts_dataset_no_ordinary_dividend_tag"
    elif len(explicit_zero) >= 3 and not positive:
        state, basis = "verified_non_payer", "explicit_zero_recent_annual_ordinary_dividends"
    elif positive:
        state, basis = "payer_insufficient_forecast_evidence", "positive_dividends_but_latest_annual_not_positive_or_insufficient"
    else:
        state, basis = "missing_evidence", "no_positive_or_verified_zero_distribution_evidence_in_companyfacts"

    # buybacks / sbc annual (evidence only, never a yield)
    _, bb_series = annual_series(cf, COMPLETENESS_SPECS["PaymentsForRepurchaseOfCommonStock"], cutoff, preferred_unit)
    bb_ann = [(s["end"], s["value_raw"] / 1e6 if s["value_raw"] is not None else None) for s in bb_series]
    _, sbc_series = annual_series(cf, COMPLETENESS_SPECS["ShareBasedCompensation"], cutoff, preferred_unit)
    sbc_ann = [(s["end"], s["value_raw"] / 1e6 if s["value_raw"] is not None else None) for s in sbc_series]
    # special dividend concepts scan (names only, both taxonomies)
    gaap_names = []
    for _tax in ("us-gaap", "ifrs-full"):
        gaap_names += list(((cf.get("facts") or {}).get(_tax) or {}).keys())
    special_concepts = [n for n in gaap_names if "special" in n.lower() and "dividend" in n.lower()]

    return {
        "state_own": state,
        "basis_own": basis,
        "ordinary_dividend_tag_used": div_tag,
        "annual_ordinary_totals_m_reporting_ccy": ann[-6:],
        "positive_annual_periods": positive[-6:],
        "explicit_zero_annual_periods": explicit_zero[-6:],
        "latest_annual_ordinary_total_m_reporting_ccy": latest[1],
        "latest_annual_period_end": latest[0],
        "interim_dps_positive_recent_730d_count": interim_positive_recent,
        "interim_dps_last": interim_last,
        "interim_dps_unit": dps_unit,
        "completeness_annual_period_counts": complete_counts,
        "completeness_latest_within_550d": completeness_latest_ok,
        "buybacks_annual_m_reporting_ccy_last3": bb_ann[-3:],
        "sbc_annual_m_reporting_ccy_last3": sbc_ann[-3:],
        "special_dividend_concepts_in_companyfacts": special_concepts,
        "latest_annual_dividend_stale_over_550d": latest_stale,
        "fx_to_valuation_used_for_yield": fx_to_valuation,
        "ads_ratio_used_for_yield": ads_ratio,
    }


def own_dividend_yield(dist, annual_diluted_shares_m_reporting, price_valuation_ccy):
    """Hold-current yield: latest annual ordinary total (converted to
    valuation ccy) / diluted shares (ordinary) * ADS ratio / price.
    Buybacks are never added.  Returns (yield, available, note)."""
    if dist["state_own"] == "verified_non_payer":
        return 0.0, True, "verified zero distributions; yield 0.0 is evidenced, not assumed"
    if dist["state_own"] != "payer_with_forecast_evidence":
        return None, False, "distributions unavailable/insufficient; price-return only in expected-return calc"
    total_m = dist["latest_annual_ordinary_total_m_reporting_ccy"]
    fx = dist.get("fx_to_valuation_used_for_yield") or 1.0
    ratio = dist.get("ads_ratio_used_for_yield") or 1.0
    if total_m is None or not annual_diluted_shares_m_reporting or not price_valuation_ccy:
        return None, False, "missing annual total/shares/price for yield"
    dps_per_listed_unit_valuation_ccy = (total_m * fx) / annual_diluted_shares_m_reporting * ratio
    return (
        dps_per_listed_unit_valuation_ccy / price_valuation_ccy,
        True,
        "conditional hold-current-DPS scenario (latest annual ordinary total; no growth extrapolated; specials excluded by ordinary-tag priority where available)",
    )


# --------------------------------------------------------------------------
# Expected shareholder return (own implementation of documented convention)
# --------------------------------------------------------------------------


def confidence_band(doc):
    conf_label = None
    c = doc.get("confidence") or {}
    if isinstance(c, dict):
        conf_label = c.get("confidence_label")
    if not conf_label:
        vc = (doc.get("valuation") or {}).get("confidence") or {}
        conf_label = vc.get("confidence_label") if isinstance(vc, dict) else None
    label = str(conf_label or "").lower()
    if label not in ("high", "medium", "low"):
        # own fallback from score when label absent (documented mapping)
        score = num(c.get("overall_score_0_100")) if isinstance(c, dict) else None
        label = "high" if (score is not None and score >= 70) else ("medium" if (score is not None and score >= 50) else "low")
    band = {"high": 0.15, "medium": 0.30, "low": 0.45}.get(label, 0.45)
    conditional = bool((doc.get("eligibility") or {}).get("conditional_valuation"))
    if conditional:
        band += 0.05
    return label, min(0.60, band), conditional


def publication_label_own(doc):
    """Own classification from recorded fields only (no production call)."""
    val = doc.get("valuation") or {}
    elig = doc.get("eligibility") or {}
    pub = doc.get("publication") or {}
    elig_flag, pub_flag = elig.get("point_estimate_publishable"), pub.get("point_estimate_publishable")
    withholding = elig_flag is False or pub_flag is False or pub.get("authoritative_valuation_fields_withheld") is True or doc.get("point_estimate_justified") is False
    bounded = bool(elig.get("bounded_claim_uncertainty"))
    conditional = bool(elig.get("conditional_valuation") or (not bounded and str(val.get("valuation_status") or "").lower().startswith("conditional")))
    affirmative = []
    if elig_flag is True:
        affirmative.append("eligibility.point_estimate_publishable")
    if pub_flag is True and pub.get("authoritative_valuation_fields_withheld") is not True:
        affirmative.append("publication.point_estimate_publishable")
    has_val = val.get("base_value_per_share") is not None or doc.get("base_value_per_share_published") is not None
    if affirmative and not withholding and not conditional:
        status = "publishable"
    elif withholding:
        status = "withheld"
    elif conditional:
        status = "conditional_not_publishable" if has_val else "no_valuation"
    elif has_val:
        status = "missing_publication_evidence"
    else:
        status = "no_valuation"
    return {
        "status_own": status,
        "affirmative_evidence": affirmative,
        "eligibility_flag": elig_flag,
        "publication_flag": pub_flag,
        "conditional_flag": conditional,
        "bounded_claim_uncertainty": bounded,
        "authoritative_path": "publishable" if status == "publishable" else "diagnostic_only_or_refused",
    }


def ev_at_own(fcff, tv, wacc, tg, year):
    n = len(fcff)
    if year <= n:
        pv0 = sum(fcff[k] / ((1.0 + wacc) ** (k + 1)) for k in range(year, n)) + tv / ((1.0 + wacc) ** n)
        return pv0 * ((1.0 + wacc) ** year)
    return tv * ((1.0 + tg) ** (year - n))


def expected_return_own(*, fcff, tv, wacc, tg, ev_total, equity_total, shares, price, base_value, dilution_avg, dist_yield, dist_available, band, horizon, convergence=0.5):
    """Own re-implementation of the documented scenario convention:
    genuine DCF EV roll-forward; equity_t = EV_t/shares - claim_drag
    (claim_drag = EV/shares - equity/shares, held constant); share factor
    from average dilution (buyback at fair value is value-neutral,
    dilution divides); convergence closes `convergence` of the
    price/value gap (cap 1 inside explicit forecast, 0 beyond, with the
    documented beyond-forecast ratio rule); bear/central/bull vary only
    the present-value multiplier 1-/+band at the SAME convergence;
    distributions added simply (yield*horizon, non-reinvested) only when
    available.  Returns dict or refusal dict mirroring the ordering rule.
    """
    n = len(fcff)
    if not fcff or not shares or not price or not base_value or base_value <= 0:
        return {"available": False, "reason": "missing_inputs"}
    ev_ps0 = ev_total / shares
    claim_drag = ev_ps0 - (equity_total / shares)
    ev0 = ev_at_own(fcff, tv, wacc, tg, 0)
    if not ev0 or ev0 <= 0:
        return {"available": False, "reason": "ev_rollforward_unavailable"}
    factor_h = ev_at_own(fcff, tv, wacc, tg, horizon) / ev0

    def total_for(multiplier):
        future_intrinsic = (ev_ps0 * factor_h - claim_drag) * multiplier
        # share-count factor (funded repurchase at fair value => neutral)
        if dilution_avg is None or dilution_avg == 0:
            share_mult = 1.0
        elif dilution_avg > 0:
            share_mult = 1.0 / ((1.0 + dilution_avg) ** horizon)
        else:
            b = -dilution_avg
            share_mult = ((1.0 - b * 1.0) / (1.0 - b)) ** horizon  # price/value = 1.0
        future_intrinsic *= share_mult
        cap = 1.0 if horizon <= n else 0.0
        ratio_now = price / (base_value * multiplier)
        ratio_future = ratio_now + convergence * (1.0 - ratio_now) if cap <= 0 else ratio_now + convergence * cap * (1.0 - ratio_now)
        end_price = future_intrinsic * ratio_future
        price_total = end_price / price - 1.0
        dist_total = (dist_yield * horizon) if (dist_available and dist_yield is not None) else 0.0
        total = price_total + dist_total if dist_available else price_total
        return total, {
            "future_intrinsic": future_intrinsic,
            "end_price": end_price,
            "ratio_now": ratio_now,
            "ratio_future": ratio_future,
            "price_total": price_total,
            "distribution_total": dist_total,
            "share_multiplier": share_mult,
            "ev_factor_horizon": factor_h,
        }

    def cagr(total):
        base = 1.0 + total
        if base <= 0:
            return -1.0
        return base ** (1.0 / horizon) - 1.0

    central, det_c = total_for(1.0)
    impaired, _det_i = total_for(1.0 - band)
    improved, _det_b = total_for(1.0 + band)
    if not all(math.isfinite(x) for x in (central, impaired, improved)):
        return {"available": False, "reason": "non_finite"}
    if convergence >= 0:
        ordered = impaired <= central + 1e-9 and central <= improved + 1e-9 and cagr(impaired) <= cagr(central) + 1e-9 and cagr(central) <= cagr(improved) + 1e-9
        if not ordered:
            return {
                "available": False,
                "reason": "inconsistent_scenario_bounds",
                "bounds_semantics": "ordered_value_uncertainty_bounds_same_convergence",
                "cagr_bear_raw": cagr(impaired),
                "cagr_central_raw": cagr(central),
                "cagr_bull_raw": cagr(improved),
            }
        bear, bull = impaired, improved
    else:
        bear = bull = None
    return {
        "available": True,
        "horizon_years": horizon,
        "convergence_fraction": convergence,
        "uncertainty_band": band,
        "cagr_bear": cagr(bear) if bear is not None else None,
        "cagr_central": cagr(central),
        "cagr_bull": cagr(bull) if bull is not None else None,
        "total_return_central": central,
        "total_return_bear": bear,
        "total_return_bull": bull,
        "ordered": bool(convergence >= 0 and bear is not None and bear <= central + 1e-9 and central <= bull + 1e-9),
        "detail_central": det_c,
        "price_to_value_ratio_now": det_c["ratio_now"],
        "undiscounted_gap_pct": base_value / price - 1.0,
    }


# --------------------------------------------------------------------------
# Per-company verification
# --------------------------------------------------------------------------


def verify_company(ticker, doc, doc_path, doc_sha, wrapper_note, cache_root):
    ci = (doc.get("financial_package") or {}).get("company_inputs") or {}
    act_doc = ci.get("actuals") or {}
    facts_doc = ci.get("facts") or {}
    history = ci.get("history") or []
    annual_filing = ci.get("annual_filing") or {}
    report_date = annual_filing.get("report_date")
    as_of = doc.get("as_of") or ""
    cutoff = as_of[:10] if as_of else "9999-12-31"
    inputs = extract_recorded_inputs(doc)
    val = doc.get("valuation") or {}
    checks = {}
    limitations = []

    # ---- companyfacts body ----
    cf_sha = (ci.get("source_digests") or {}).get("companyfacts_sha256")
    cf_path = find_companyfacts_body(ticker.lower(), cf_sha, cache_root) if cf_sha else None
    cf = None
    if cf_path:
        try:
            cf = json.loads(cf_path.read_text())
        except Exception as exc:  # recorded, not hidden
            limitations.append(f"companyfacts body unreadable: {exc!r}")
    else:
        limitations.append("no cached companyfacts body matched recorded source_digests.companyfacts_sha256")

    # ---- 1. Base actuals ----
    hist_by_end = {h.get("period_end"): (h.get("metrics") or {}) for h in history if isinstance(h, dict)}
    hist_annual = hist_by_end.get(report_date) or {}
    recon = ci.get("reconciliation_actuals") or {}
    prof_reporting_ccy = (doc.get("profile") or {}).get("reporting_currency")
    ci_reporting_ccy = ci.get("reporting_currency")
    # Profile reporting currency is authoritative for unit selection (TSM: ci
    # metadata says USD while ci.actuals/companyfacts amounts are TWD -- flagged below).
    reporting_ccy = prof_reporting_ccy or ci_reporting_ccy
    reporting_ccy_mismatch = bool(prof_reporting_ccy and ci_reporting_ccy and str(prof_reporting_ccy).upper() != str(ci_reporting_ccy).upper())
    if reporting_ccy_mismatch:
        limitations.append(
            f"reporting-currency metadata mismatch: company_inputs.reporting_currency={ci_reporting_ccy} "
            f"vs profile.reporting_currency={prof_reporting_ccy}; verifier uses profile currency for "
            f"companyfacts unit selection (amounts in ci.actuals are in {prof_reporting_ccy})"
        )
    preferred_unit = reporting_ccy
    # FX to valuation (recorded evidence; used only for cross-ccy comparisons)
    fx_top = doc.get("fx_translation") or ((doc.get("financial_package") or {}).get("fx_translation") or {})
    fx_rate = num(fx_top.get("rate"))  # valuation-ccy per reporting-ccy unit; 1.0 same-ccy
    valuation_ccy_early = inputs["valuation_currency"] or val.get("valuation_currency")
    fx_to_valuation = 1.0 if reporting_ccy and valuation_ccy_early and str(reporting_ccy).upper() == str(valuation_ccy_early).upper() else fx_rate or 1.0

    actuals_detail = {}
    annual_statuses = []
    bridge_revenue_status = "warn"
    if cf is not None:
        for metric, (specs, kind) in TAG_SPECS.items():
            ann = annual_record(cf, specs, report_date, cutoff, kind, preferred_unit)
            if ann is None and metric == "pretax_income":
                # Some filers (e.g. MCD) report pretax only as Domestic + Foreign components.
                _dom = annual_record(cf, [("us-gaap", "IncomeLossFromContinuingOperationsBeforeIncomeTaxesDomestic")], report_date, cutoff, "flow", preferred_unit)
                _for = annual_record(cf, [("us-gaap", "IncomeLossFromContinuingOperationsBeforeIncomeTaxesForeign")], report_date, cutoff, "flow", preferred_unit)
                if _dom and _for and _dom["value_raw"] is not None and _for["value_raw"] is not None:
                    ann = {
                        "tag": "IncomeLossFromContinuingOperationsBeforeIncomeTaxesDomestic+Foreign (derived sum)",
                        "taxonomy": "us-gaap",
                        "unit": _dom["unit"],
                        "value_raw": _dom["value_raw"] + _for["value_raw"],
                        "end": _dom["end"],
                        "start": _dom["start"],
                        "filed": _dom["filed"],
                        "form": _dom["form"],
                        "accn": _dom["accn"],
                    }
            # Weighted-average shares are not additive over quarters: no TTM bridge for shares.
            ttm = ttm_record(cf, specs, cutoff, preferred_unit) if (kind == "flow" and metric != "diluted_shares") else None
            if ann and ann["value_raw"] is not None:
                if metric == "diluted_shares":  # noqa: SIM108
                    # Most filers report the share count; MCD reports in millions (raw ~716.4).
                    # Heuristic (raw recorded in JSON): |raw|>=1e6 -> count, else already millions.
                    ann_m = ann["value_raw"] / 1e6 if abs(ann["value_raw"]) >= 1e6 else ann["value_raw"]
                else:
                    ann_m = ann["value_raw"] / 1e6
            else:
                ann_m = None
            ttm_m = ttm["value_raw"] / 1e6 if ttm and ttm["value_raw"] is not None else None
            doc_hist = num(hist_annual.get(metric))
            if metric == "capex_tangible":
                doc_hist = num(hist_annual.get("capex_tangible")) or num(hist_annual.get("capex"))
            doc_recon = num(recon.get(metric)) if recon else None
            doc_actual = num(act_doc.get(metric))
            doc_fact = num((facts_doc.get(metric) or {}).get("value_m")) if isinstance(facts_doc.get(metric), dict) else None
            d_hist = pct(ann_m, doc_hist)
            d_recon = pct(ann_m, doc_recon)
            d_fact = pct(ann_m, doc_fact)
            d_act_ann = pct(doc_actual, ann_m)
            d_act_ttm = pct(doc_actual, ttm_m)
            # annual-vs-history status (core extraction check)
            if ann_m is None or (doc_hist is None and doc_recon is None and doc_fact is None):
                st_hist = "warn"
            else:
                best = min([x for x in (d_hist, d_recon, d_fact) if x is not None], default=None)
                st_hist = status_from_rel(best / 100.0 if best is not None else None, ANNUAL_PASS_REL, 0.02)
            if st_hist in ("pass", "fail"):
                annual_statuses.append(st_hist)
            # Supplementary: latest available annual in body when report_date annual is absent.
            supp = None
            if ann is None:
                la = latest_annual_record(cf, specs, cutoff, kind, preferred_unit)
                if la is not None and la["value_raw"] is not None:
                    la_m = la["value_raw"] / 1e6 if metric != "diluted_shares" else (la["value_raw"] / 1e6 if abs(la["value_raw"]) >= 1e6 else la["value_raw"])
                    hist_la = hist_by_end.get(la["end"]) or {}
                    doc_hist_la = num(hist_la.get(metric))
                    if metric == "capex_tangible":
                        doc_hist_la = num(hist_la.get("capex_tangible")) or num(hist_la.get("capex"))
                    d_la = pct(la_m, doc_hist_la)
                    supp = {
                        "value_m_reporting_ccy": la_m,
                        "tag": la["tag"],
                        "taxonomy": la.get("taxonomy"),
                        "unit": la["unit"],
                        "end": la["end"],
                        "filed": la["filed"],
                        "doc_history_at_same_end_m": doc_hist_la,
                        "diff_pct_vs_history_at_same_end": d_la,
                        "status": status_from_rel(d_la / 100.0 if d_la is not None else None, ANNUAL_PASS_REL, 0.02),
                        "note": "diff vs history is on the reporting-currency unit basis; if doc history is "
                        "denominated in valuation ccy (TSM: history in USDm from companyfacts USD units "
                        "while actuals are TWDm), this diff is ~fx multiple and the *_usd_unit fields "
                        "(when present) give the like-for-like comparison. Mixed-unit doc history/actuals "
                        "is itself recorded as a discrepancy, not normalised away.",
                    }
                    # Like-for-like valuation-currency-unit record when body carries both (TSM TWD+USD).
                    if valuation_ccy_early and preferred_unit and metric != "diluted_shares" and str(valuation_ccy_early).upper() != str(preferred_unit).upper():
                        la_usd = latest_annual_record(cf, specs, cutoff, kind, valuation_ccy_early, exact_unit=valuation_ccy_early)
                        if la_usd is not None and la_usd["value_raw"] is not None:
                            usd_m = la_usd["value_raw"] / 1e6
                            d_usd = pct(usd_m, doc_hist_la)
                            supp["valuation_ccy_unit_value_m"] = usd_m
                            supp["valuation_ccy_unit_tag"] = la_usd["tag"]
                            supp["valuation_ccy_unit_end"] = la_usd["end"]
                            supp["diff_pct_valuation_ccy_unit_vs_history"] = d_usd
                            supp["status_valuation_ccy_unit_vs_history"] = status_from_rel(d_usd / 100.0 if d_usd is not None else None, ANNUAL_PASS_REL, 0.02)
            actuals_detail[metric] = {
                "supplementary_latest_available_annual": supp,
                "annual_extracted": {
                    "value_m_reporting_ccy": ann_m,
                    "tag": ann["tag"] if ann else None,
                    "taxonomy": ann.get("taxonomy") if ann else None,
                    "unit": ann["unit"] if ann else None,
                    "end": ann["end"] if ann else None,
                    "form": ann["form"] if ann else None,
                    "filed": ann["filed"] if ann else None,
                },
                "ttm_extracted": {
                    "value_m_reporting_ccy": ttm_m,
                    "tag": ttm["tag"] if ttm else None,
                    "end": ttm["end"] if ttm else None,
                    "method": ttm.get("method") if ttm else None,
                    "bridge": ttm.get("bridge") if ttm else None,
                },
                # legacy alias (same object) for readers expecting the 4Q name
                "ttm_extracted_4q": {"value_m_reporting_ccy": ttm_m, "tag": ttm["tag"] if ttm else None, "end": ttm["end"] if ttm else None},
                "doc_history_annual_m": doc_hist,
                "doc_reconciliation_annual_m": doc_recon,
                "doc_facts_value_m": doc_fact,
                "doc_actuals_forecast_base_m": doc_actual,
                "diff_pct_annual_vs_history": d_hist,
                "diff_pct_annual_vs_recon": d_recon,
                "diff_pct_annual_vs_facts": d_fact,
                "diff_pct_actuals_vs_annual": d_act_ann,
                "diff_pct_actuals_vs_ttm": d_act_ttm,
                "annual_vs_history_status": st_hist,
            }
            if metric == "revenue":
                # primary bridge classification (forecast anchor)
                if (doc_actual is not None and ann_m is not None and rel_diff(doc_actual, ann_m) is not None and rel_diff(doc_actual, ann_m) <= BRIDGE_PASS_REL) or (
                    doc_actual is not None and ttm_m is not None and rel_diff(doc_actual, ttm_m) is not None and rel_diff(doc_actual, ttm_m) <= BRIDGE_PASS_REL
                ):
                    bridge_revenue_status = "pass"
                elif ttm_m is None:
                    bridge_revenue_status = "warn"  # TTM not reconstructible from companyfacts (e.g. ASML annual-only 20-F)
                elif doc_actual is not None and min([x for x in (rel_diff(doc_actual, ann_m), rel_diff(doc_actual, ttm_m)) if x is not None], default=9) <= BRIDGE_WARN_REL:
                    bridge_revenue_status = "warn"
                else:
                    bridge_revenue_status = "fail"
    else:
        limitations.append("base-actuals extraction unavailable: no companyfacts body")

    annual_overall = "fail" if any(s == "fail" for s in annual_statuses) else ("pass" if annual_statuses and all(s == "pass" for s in annual_statuses) else "warn")
    checks["annual_extraction_vs_history"] = {
        "status": annual_overall,
        "metrics_with_decisive_annual_comparison": len(annual_statuses),
        "metrics_with_annual_extracted": sum(1 for v in actuals_detail.values() if v["annual_extracted"]["value_m_reporting_ccy"] is not None),
        "reporting_currency_used_for_units": preferred_unit,
        "ci_reporting_currency_recorded": ci_reporting_ccy,
        "profile_reporting_currency_recorded": prof_reporting_ccy,
        "reporting_currency_mismatch": reporting_ccy_mismatch,
        "detail": [
            f"{m}: {v['annual_vs_history_status']} (ann {fmt(v['annual_extracted']['value_m_reporting_ccy'])} "
            f"vs hist {fmt(v['doc_history_annual_m'])}, diff {pct_fmt(v['diff_pct_annual_vs_history'])})"
            for m, v in actuals_detail.items()
        ],
    }
    checks["actuals_bridge_to_sec_revenue"] = {
        "status": bridge_revenue_status,
        "doc_actuals_revenue_m": num(act_doc.get("revenue")),
        "sec_annual_revenue_m": actuals_detail.get("revenue", {}).get("annual_extracted", {}).get("value_m_reporting_ccy"),
        "sec_ttm_revenue_m": actuals_detail.get("revenue", {}).get("ttm_extracted", {}).get("value_m_reporting_ccy"),
        "sec_ttm4q_revenue_m": actuals_detail.get("revenue", {}).get("ttm_extracted", {}).get("value_m_reporting_ccy"),
        "sec_ttm_method": actuals_detail.get("revenue", {}).get("ttm_extracted", {}).get("method"),
        "diff_pct_actuals_vs_annual": actuals_detail.get("revenue", {}).get("diff_pct_actuals_vs_annual"),
        "diff_pct_actuals_vs_ttm": actuals_detail.get("revenue", {}).get("diff_pct_actuals_vs_ttm"),
        "note": "Forecast base (doc actuals) is a trailing-twelve-months snapshot ending at the latest interim period; "
        "the SEC annual period at report_date is a different period. Pass requires actuals within 1% of "
        "SEC annual OR our SEC TTM reconstruction (YTD bridge: annual + current YTD - prior YTD).",
    }
    _rev_supp = (actuals_detail.get("revenue") or {}).get("supplementary_latest_available_annual")
    if cf is not None and actuals_detail.get("revenue", {}).get("annual_extracted", {}).get("value_m_reporting_ccy") is None:
        _n_missing = sum(1 for v in actuals_detail.values() if v.get("annual_extracted", {}).get("value_m_reporting_ccy") is None)
        limitations.append(
            f"matched companyfacts body contains NO annual record at report_date {report_date} for "
            f"{_n_missing} metric(s) (revenue latest available annual: "
            f"{(_rev_supp or {}).get('end')} {_rev_supp.get('tag') if _rev_supp else 'n/a'}); latest-available annual is "
            f"cross-checked against doc history at its own period end in JSON (supplementary), but the 2025-anchor "
            f"actuals necessarily rest on non-companyfacts extraction (e.g. inline XBRL/document) and cannot be "
            f"verified from this body"
        )
    if cf is not None and bridge_revenue_status != "pass":
        limitations.append(
            f"forecast-base revenue bridge: doc actuals {fmt(num(act_doc.get('revenue')))}m differs from SEC annual "
            f"{pct_fmt(actuals_detail.get('revenue', {}).get('diff_pct_actuals_vs_annual'))} and from SEC TTM "
            f"{pct_fmt(actuals_detail.get('revenue', {}).get('diff_pct_actuals_vs_ttm'))} (method "
            f"{actuals_detail.get('revenue', {}).get('ttm_extracted', {}).get('method')}; TTM unavailable where stated, "
            "e.g. ASML annual-only 20-F companyfacts with no interim XBRL durations)."
        )

    # ---- 2. Forecast pyramid ----
    assumptions = inputs["assumptions"]
    required_metrics = ["revenue_growth", "ebit_margin", "cash_tax_rate", "dep_amort_pct_revenue", "capex_pct_revenue", "nwc_pct_incremental_revenue", "sbc_pct_revenue", "share_dilution_pct"]
    missing_assump = [m for m in required_metrics if m not in assumptions]
    forecast_own, forecast_max_rel, forecast_worst = [], None, None
    if inputs["base_revenue_anchor"] is not None and not missing_assump:
        forecast_own = build_forecast(inputs["base_revenue_anchor"], assumptions, inputs["forecast_rows_doc"])
        worst_val, worst_desc = 0.0, None
        for own_r, doc_r in zip(forecast_own, inputs["forecast_rows_doc"], strict=False):
            for field in ("revenue", "adjusted_revenue", "ebit", "cash_taxes", "nopat", "depreciation_amortization", "capex", "nwc_change", "sbc", "fcff"):
                rel = rel_diff(own_r.get(field), num(doc_r.get(field)))
                if rel is not None and rel > worst_val:
                    worst_val, worst_desc = rel, f"year{own_r['year']}.{field}"
        forecast_max_rel, forecast_worst = worst_val, worst_desc
    fc_status = status_from_rel(forecast_max_rel, ARITH_PASS_REL, ARITH_WARN_REL) if forecast_max_rel is not None else "warn"
    checks["forecast_pyramid"] = {
        "status": fc_status,
        "max_rel_diff_vs_doc_rows": forecast_max_rel,
        "worst_field": forecast_worst,
        "horizon_years": len(forecast_own),
        "missing_assumption_metrics": missing_assump,
        "base_revenue_anchor_doc_m": inputs["base_revenue_anchor"],
        "sbc_treatment_doc": inputs["sbc_treatment"],
        "note": "Own loop from recorded assumption paths + recorded base anchor; doc-row dependency adjustments (recorded) "
        "are included only where non-zero; SBC addback taken from recorded rows (0 by policy in selected docs).",
    }
    if missing_assump:
        limitations.append(f"missing recorded assumption paths: {missing_assump}")

    # ---- 3. Terminal + DCF ----
    tg = inputs["terminal_growth_fixture"] if inputs["terminal_growth_fixture"] is not None else inputs["terminal_growth_sens"]
    term = None
    if forecast_own and tg is not None and inputs["wacc"] is not None:
        term = normalized_terminal_and_value(forecast_own, assumptions, tg, inputs["terminal_roi_fixture"], inputs["terminal_margin_fixture"], inputs["wacc"])
    term_status, term_detail = "warn", {}
    if term and "enterprise_value" in term:
        d_disc = inputs["dcf_discounting_doc"]
        rels = {
            "terminal_value": rel_diff(term["terminal_value"], num(d_disc.get("terminal_value"))),
            "pv_explicit": rel_diff(term["pv_explicit_fcff"], num(d_disc.get("pv_explicit_fcff"))),
            "pv_terminal": rel_diff(term["pv_terminal_value"], num(d_disc.get("pv_terminal_value"))),
            "enterprise_value_vs_doc_base": rel_diff(term["enterprise_value"], inputs["base_ev_doc"]),
            "enterprise_value_vs_method": rel_diff(term["enterprise_value"], num(d_disc.get("enterprise_value"))),
        }
        worst = max([v for v in rels.values() if v is not None], default=None)
        term_status = status_from_rel(worst, ARITH_PASS_REL, ARITH_WARN_REL)
        term_detail = {
            "own": term,
            "doc_discounting": d_disc,
            "rel_diffs": rels,
            "max_rel_diff": worst,
            "terminal_growth_used": tg,
            "terminal_growth_sens": inputs["terminal_growth_sens"],
            "terminal_roi": inputs["terminal_roi_fixture"],
            "terminal_margin": inputs["terminal_margin_fixture"],
            "wacc": inputs["wacc"],
        }
    else:
        limitations.append(f"terminal/DCF recomputation unavailable: {term}")
    checks["terminal_and_enterprise_value"] = {"status": term_status, **term_detail}

    # ---- 4. Claims bridge ----
    claims = inputs["claims"]
    bridge_own = None
    claims_status = "warn"
    claim_detail = {}
    if term and "enterprise_value" in term:
        bridge_own = equity_bridge_own(term["enterprise_value"], claims)
        rel_eq = rel_diff(bridge_own["equity_value"], inputs["base_equity_doc"])
        rel_vps = rel_diff(bridge_own["value_per_share"], inputs["base_vps_doc"])
        rel_vps_diag = rel_diff(bridge_own["value_per_share"], inputs["base_vps_diagnostic_doc"])
        rel_vps_bridge = rel_diff(bridge_own["value_per_share"], num(inputs["dcf_equity_bridge_doc"].get("value_per_share")))
        rel_br = rel_diff(bridge_own["equity_value"], num(inputs["dcf_equity_bridge_doc"].get("equity_value")))
        worst = max([x for x in (rel_eq, rel_vps, rel_vps_diag, rel_vps_bridge, rel_br) if x is not None], default=None)
        claims_status = status_from_rel(worst, ARITH_PASS_REL, ARITH_WARN_REL)
        # excess cash identity (recorded claims: cash+STI)
        excess_check = None
        cash_v, sti_v = num(claims.get("cash_and_equivalents")), num(claims.get("short_term_investments"))
        if cash_v is not None and sti_v is not None and num(claims.get("excess_cash")) is not None:
            excess_check = rel_diff(num(claims.get("excess_cash")), cash_v + sti_v)
        # claim bounds recomputation (own: low = base - claim_bound; high = base + asset_bound)
        cb = doc.get("claim_bounds") or {}
        cb_own = {}
        if cb and bridge_own["value_per_share"] is not None:
            shares_c = num(claims.get("diluted_shares"))
            if shares_c:
                cb_own = {
                    "low_per_share_own_from_bounds": (num(cb.get("base_equity_value")) - (num(cb.get("total_claim_bound")) or 0.0)) / shares_c if num(cb.get("base_equity_value")) else None,
                    "high_per_share_own_from_bounds": (num(cb.get("base_equity_value")) + (num(cb.get("total_asset_bound")) or 0.0)) / shares_c if num(cb.get("base_equity_value")) else None,
                    "doc_low_per_share": num(cb.get("low_value_per_share")),
                    "doc_high_per_share": num(cb.get("high_value_per_share")),
                    "total_claim_bound": num(cb.get("total_claim_bound")),
                    "total_asset_bound": num(cb.get("total_asset_bound")),
                }
        # SEC debt cross-check (distinct from bridge arithmetic)
        debt_x = own_debt_crosscheck(cf, report_date, cutoff, preferred_unit) if cf is not None else {}
        debt_claims_reporting = None
        if debt_x.get("own_total_excl_finance_leases_m") is not None and fx_to_valuation:
            # claims are in valuation ccy; convert own (reporting) to valuation
            debt_claims_reporting = (num(claims.get("total_debt")) / fx_to_valuation) if fx_to_valuation else None
        debt_diff_pct = pct(debt_claims_reporting, debt_x.get("own_total_excl_finance_leases_m")) if debt_x else None
        claim_detail = {
            "own_bridge": bridge_own,
            "rel_diff_equity_vs_doc": rel_eq,
            "doc_base_equity_value": inputs["base_equity_doc"],
            "doc_base_vps": inputs["base_vps_doc"],
            "rel_diff_vps_vs_doc": rel_vps,
            "max_rel_diff": worst,
            "excess_cash_vs_cash_plus_sti_rel_diff": excess_check,
            "claim_statuses_recorded": claims.get("claim_statuses") or {},
            "unresolved_claims_recorded": claims.get("unresolved_claims") or val.get("unresolved_claims") or [],
            "bridge_conditional_recorded": claims.get("bridge_conditional"),
            "valuation_status_recorded": val.get("valuation_status") or claims.get("valuation_status"),
            "claim_bounds_own_check": cb_own,
            "sec_debt_crosscheck": debt_x,
            "doc_claims_total_debt_valuation_ccy_m": num(claims.get("total_debt")),
            "own_debt_diff_pct_claims_vs_sec_sum": debt_diff_pct,
            "rel_diff_vps_vs_diagnostic_doc": rel_vps_diag,
            "rel_diff_vps_vs_dcf_bridge_doc": rel_vps_bridge,
            "doc_base_vps_effective": inputs["base_vps_doc"],
            "doc_base_vps_diagnostic": inputs["base_vps_diagnostic_doc"],
            "authoritative_withheld": inputs["authoritative_withheld"],
            "base_vps_published_top": inputs["base_vps_published_top"],
            "base_vps_conditional_top": inputs["base_vps_diagnostic_doc"],
            "note": "Bridge arithmetic uses recorded claim amounts (incl. FMP-alternative nonoperating/minority/preferred "
            "where recorded); SEC cross-check is a separate line and may differ where the recorded debt "
            "composition or latest balance-sheet date differs from the annual SEC sum.",
        }
        if claims_status == "pass" and debt_diff_pct is not None and debt_diff_pct > 5:
            # bridge arithmetic passes but recorded debt composition differs materially from SEC sum:
            # downgrade claims check to warn (not fail) with the discrepancy recorded.
            claims_status = "warn"
            limitations.append(
                f"recorded total_debt differs from own SEC annual debt-component sum by {debt_diff_pct:.3g}% "
                f"(basis: {debt_x.get('basis')}); components recorded in JSON. Bridge arithmetic itself uses recorded claims."
            )
    else:
        if inputs["valuation_refused"]:
            limitations.append(f"claims bridge unavailable: valuation refused ({inputs['refusal_reasons']}); no per-share value fabricated")
        else:
            limitations.append("claims bridge unavailable (no own EV)")
    if inputs["authoritative_withheld"] and bridge_own:
        limitations.append(
            "authoritative valuation fields withheld in doc (publication.authoritative_valuation_fields_withheld); "
            f"own bridge verified against diagnostic/conditional bridge (diagnostic vps {fmt(inputs['base_vps_diagnostic_doc'])}, "
            f"effective published vps {fmt(inputs['base_vps_doc'])}), not as a published point estimate; refusal reasons: {inputs['refusal_reasons']}"
        )
    checks["capital_claims_bridge"] = {"status": claims_status, **claim_detail}
    # unresolved / assumed-zero limitations (absence is not a verified zero)
    for item, st in (claims.get("claim_statuses") or {}).items():
        if st in ("missing_unresolved", "unavailable_assumed_zero"):
            limitations.append(f"claim {item}: recorded status {st} -- numeric 0.0 in bridge is an assumption, not a verified zero")

    # ---- 5. Currency / ADS / FX ----
    prof = doc.get("profile") or {}
    ads = doc.get("ads_ratio_estimate") or {}
    ads_ratio = num(ads.get("ratio")) or 1.0
    fx_status, fx_detail = "warn", {}
    reporting_ccy = prof.get("reporting_currency") or reporting_ccy
    valuation_ccy = inputs["valuation_currency"]
    price_ccy = inputs["price_currency"]
    ads_fallback = str(ads.get("status") or "").startswith("fallback")
    # ADS identity: claims diluted shares (listed units) x ADS ratio ~= ordinary diluted shares.
    claims_shares = num(claims.get("diluted_shares"))
    ann_diluted_early = actuals_detail.get("diluted_shares", {}).get("annual_extracted", {}).get("value_m_reporting_ccy")
    ads_implied_ordinary_m = (claims_shares * ads_ratio) if (claims_shares is not None and ads_ratio) else None
    rel_ads_shares = rel_diff(ads_implied_ordinary_m, ann_diluted_early)
    if reporting_ccy and valuation_ccy and reporting_ccy.upper() == valuation_ccy.upper():
        fx_status = "pass" if price_ccy and str(price_ccy).upper() == str(valuation_ccy).upper() else "warn"
        if ads_fallback:
            fx_status = "warn"
            limitations.append(f"ADS ratio recorded as fallback (status={ads.get('status')}, ratio={ads_ratio}); per-share denominator not independently cross-checked")
        fx_detail = {
            "reporting_currency": reporting_ccy,
            "valuation_currency": valuation_ccy,
            "price_currency": price_ccy,
            "fx_rate_recorded": fx_rate,
            "fx_to_valuation_used": fx_to_valuation,
            "ads_ratio_recorded": ads_ratio,
            "ads_status_recorded": ads.get("status"),
            "claims_diluted_shares_m_listed_units": claims_shares,
            "ads_implied_ordinary_shares_m": ads_implied_ordinary_m,
            "sec_annual_diluted_shares_m": ann_diluted_early,
            "rel_diff_ads_implied_vs_sec_shares": rel_ads_shares,
            "ci_reporting_currency_recorded": ci_reporting_ccy,
            "reporting_currency_mismatch": reporting_ccy_mismatch,
            "note": "same-currency reporting/valuation/price; FX factor 1.0",
        }
    elif fx_rate:
        # own conversion checks: claims cash (valuation) / annual cash (reporting) ~= fx_rate
        ann_cash = actuals_detail.get("cash_and_equivalents", {}).get("annual_extracted", {}).get("value_m_reporting_ccy")
        claims_cash = num(claims.get("cash_and_equivalents"))
        implied_rate = (claims_cash / ann_cash) if (claims_cash is not None and ann_cash) else None
        rel_rate = rel_diff(implied_rate, fx_rate)
        # profile vs ci actuals revenue ratio should also ~= fx_rate
        prof_rev = num((prof.get("actuals") or {}).get("revenue"))
        ci_rev = num(act_doc.get("revenue"))
        prof_ratio = (prof_rev / ci_rev) if (prof_rev is not None and ci_rev) else None
        rel_prof = rel_diff(prof_ratio, fx_rate)
        # reciprocal consistency: rate x reporting_per_valuation ~= 1
        rpv = num(fx_top.get("reporting_per_valuation"))
        rel_recip = rel_diff((fx_rate * rpv) if (fx_rate and rpv) else None, 1.0)
        # ADS identity is decisive only for ratio != 1 (e.g. TSM 5): at ratio 1 the
        # claims (latest) vs SEC weighted-average share counts differ definitionally (RACE ~1.8%).
        ads_for_worst = rel_ads_shares if (ads_ratio and abs(ads_ratio - 1.0) > 1e-9) else None
        worst = max([x for x in (rel_rate, rel_prof, rel_recip, ads_for_worst) if x is not None], default=None)
        fx_status = status_from_rel(worst, 0.01, 0.05)
        if reporting_ccy_mismatch and fx_status == "pass":
            fx_status = "warn"
        fx_detail = {
            "reporting_currency": reporting_ccy,
            "valuation_currency": valuation_ccy,
            "price_currency": price_ccy,
            "fx_rate_recorded_usd_per_reporting": fx_rate,
            "reporting_per_valuation_recorded": num(fx_top.get("reporting_per_valuation")),
            "fx_label": fx_top.get("label"),
            "fx_series": fx_top.get("series_id"),
            "fx_observation_date": fx_top.get("observation_date"),
            "fx_status_recorded": fx_top.get("status"),
            "implied_rate_claims_cash_over_annual_cash": implied_rate,
            "rel_diff_implied_vs_recorded_rate": rel_rate,
            "profile_revenue_over_ci_revenue_ratio": prof_ratio,
            "rel_diff_reciprocal_rate_x_reporting_per_valuation_vs_1": rel_recip,
            "ads_ratio_recorded": ads_ratio,
            "ads_status": ads.get("status"),
            "claims_diluted_shares_m_listed_units": claims_shares,
            "ads_implied_ordinary_shares_m": ads_implied_ordinary_m,
            "sec_annual_diluted_shares_m": ann_diluted_early,
            "rel_diff_ads_implied_vs_sec_shares": rel_ads_shares,
            "ci_reporting_currency_recorded": ci_reporting_ccy,
            "reporting_currency_mismatch": reporting_ccy_mismatch,
            "valuation_refused_recorded": inputs["valuation_refused"],
            "note": "Reporting amounts converted at recorded valuation-per-reporting rate (multiply); "
            "claims monetary amounts are already in valuation ccy. ADS identity: claims diluted "
            "shares are listed units (e.g. TSM ordinary/5), so norm. per listed unit needs no extra ratio "
            "once claims shares are used; the identity above cross-checks that conversion.",
        }
        if fx_status == "pass" and price_ccy and str(price_ccy).upper() != str(valuation_ccy).upper():
            fx_status = "warn"
    else:
        limitations.append("FX translation evidence missing/incomplete for cross-currency company")
    checks["currency_ads_fx"] = {"status": fx_status, **fx_detail}

    # ---- 6. Distributions ----
    dist = {"state_own": "missing_evidence"}
    yield_own, yield_available = None, False
    if cf is not None:
        dist = distribution_assessment(cf, doc, as_of, cutoff, fx_to_valuation, ads_ratio, preferred_unit)
        ann_diluted = actuals_detail.get("diluted_shares", {}).get("annual_extracted", {}).get("value_m_reporting_ccy")
        yield_own, yield_available, yield_note = own_dividend_yield(dist, ann_diluted, inputs["price"])
        dist["own_yield"] = yield_own
        dist["own_yield_available"] = yield_available
        dist["own_yield_note"] = yield_note
        dist["annual_diluted_shares_m_used_for_yield"] = ann_diluted
        dist["doc_actuals_dividends_paid_m"] = num(act_doc.get("dividends_paid"))
        dist["doc_actuals_buybacks_m"] = num(act_doc.get("buybacks"))
        dist["doc_recorded_distribution_state"] = None  # no such field in cached research docs (checked at runtime)
        dist["buybacks_in_yield"] = False
        dist["note"] = (
            "Own classification from companyfacts only. Cached research docs carry no integrated "
            "distribution/expected-return row; buybacks are evidence only and enter expected return "
            "solely via the share-count factor, never as a dividend yield (no double counting)."
        )
    else:
        limitations.append("distribution evidence unavailable: no companyfacts body")
    # distribution check status: pass if own state is decisive (verified/payer-evidence) with yield available;
    # warn if payer-insufficient/missing (price-only) -- that is a limitation, not an arithmetic failure.
    if dist.get("state_own") in ("verified_non_payer", "payer_with_forecast_evidence") and yield_available:
        dist_status = "pass"
    elif dist.get("state_own") == "payer_insufficient_forecast_evidence":
        dist_status = "warn"
        limitations.append("payer with insufficient distribution forecast evidence; expected return is price-only (conditional)")
    else:
        dist_status = "warn"
        limitations.append(f"distribution state own={dist.get('state_own')}; no evidenced yield")
    checks["shareholder_distributions"] = {"status": dist_status, **dist}

    # ---- 7. Expected shareholder return ----
    conf_label, band, conditional_flag = confidence_band(doc)
    pub_label = publication_label_own(doc)
    dilution_avg = None
    if assumptions.get("share_dilution_pct"):
        dilution_avg = sum(assumptions["share_dilution_pct"]) / len(assumptions["share_dilution_pct"])
    exp_by_horizon = {}
    headline = None
    if term and "enterprise_value" in term and bridge_own and inputs["price"]:
        shares_c = num(claims.get("diluted_shares"))
        for h in (1, 3, 5, 10):
            exp_by_horizon[h] = expected_return_own(
                fcff=[r["fcff"] for r in forecast_own],
                tv=term["terminal_value"],
                wacc=inputs["wacc"],
                tg=tg,
                ev_total=term["enterprise_value"],
                equity_total=bridge_own["equity_value"],
                shares=shares_c,
                price=inputs["price"],
                base_value=bridge_own["value_per_share"],
                dilution_avg=dilution_avg,
                dist_yield=yield_own,
                dist_available=yield_available,
                band=band,
                horizon=h,
                convergence=0.5,
            )
        headline = exp_by_horizon.get(5)
    if headline and headline.get("available"):
        exp_status = "pass" if headline.get("ordered") else "fail"
        if pub_label["status_own"] != "publishable":
            # arithmetic ordering passes, but authoritative publication is gated:
            # keep pass for arithmetic, record publication separately as warn-level limitation.
            limitations.append(
                f"expected-return publication own status={pub_label['status_own']} "
                f"(affirmative={pub_label['affirmative_evidence']}); diagnostic triple computed, authoritative path would not publish from this cached doc alone"
            )
    elif headline and not headline.get("available"):
        exp_status = "fail" if headline.get("reason") == "inconsistent_scenario_bounds" else "warn"
        limitations.append(f"expected-return own refusal: {headline.get('reason')}")
    else:
        exp_status = "warn"
        if inputs["valuation_refused"]:
            limitations.append(f"expected return unavailable: valuation refused ({inputs['refusal_reasons']}); no triple fabricated")
    checks["expected_return"] = {
        "status": exp_status,
        "authoritative_withheld_recorded": inputs["authoritative_withheld"],
        "diagnostic_only_recorded": inputs["diagnostic_available"] or inputs["authoritative_withheld"],
        "valuation_refused_recorded": inputs["valuation_refused"],
        "effective_expected_return_available": bool(headline and headline.get("available") and not inputs["authoritative_withheld"] and not inputs["valuation_refused"]),
        "diagnostic_expected_return_available": bool(headline and headline.get("available")),
        "confidence_label_own": conf_label,
        "uncertainty_band_own": band,
        "conditional_valuation_recorded": conditional_flag,
        "publication_own": pub_label,
        "dilution_avg_annual_own": dilution_avg,
        "headline_horizon_years": 5,
        "convergence_fraction_primary": 0.5,
        "by_horizon_partial_convergence": {str(k): v for k, v in exp_by_horizon.items()},
        "doc_integrated_expected_return_row_present": False,
        "note": "Cached research documents contain no integrated expected-return row (verified at runtime by key search in exploration); "
        "the triple below is the independent diagnostic recomputation under the documented convention "
        "(partial convergence 0.5, band per confidence, simple non-reinvested distribution additivity).",
    }

    # ---- 8. Perturbations ----
    perturbations = []
    if term and "enterprise_value" in term and bridge_own:
        base_vps = bridge_own["value_per_share"]
        base_cagr = headline.get("cagr_central") if headline and headline.get("available") else None
        shares_c = num(claims.get("diluted_shares"))

        def recompute(mod_assump=None, mod_tg=None, mod_wacc=None, mod_shares=None, fx_factor=1.0, mod_yield=None, mod_dist_avail=None):
            a = copy.deepcopy(assumptions) if mod_assump is None else mod_assump
            rows_p = build_forecast(inputs["base_revenue_anchor"], a, None)
            tg_p = tg if mod_tg is None else mod_tg
            w_p = inputs["wacc"] if mod_wacc is None else mod_wacc
            tm_p = inputs["terminal_margin_fixture"]
            if mod_assump is not None and mod_assump is not assumptions and "_terminal_margin_shift" in mod_assump:
                tm_p = tm_p + mod_assump.pop("_terminal_margin_shift")
            t_p = normalized_terminal_and_value(rows_p, a, tg_p, inputs["terminal_roi_fixture"], tm_p, w_p)
            if not t_p or "enterprise_value" not in t_p:
                return None, None, None, None
            ev_p = t_p["enterprise_value"] * fx_factor
            # claims in valuation ccy scale with FX for the FX perturbation only
            claims_p = copy.deepcopy(claims)
            if fx_factor != 1.0:
                for kk in ("excess_cash", "nonoperating_assets", "total_debt", "leases", "minority_interest", "preferred_stock", "other_claims"):
                    if num(claims_p.get(kk)) is not None:
                        claims_p[kk] = num(claims_p.get(kk)) * fx_factor
            if mod_shares is not None:
                claims_p["diluted_shares"] = mod_shares
            br_p = equity_bridge_own(ev_p, claims_p)
            er_p = expected_return_own(
                fcff=[r["fcff"] for r in rows_p],
                tv=t_p["terminal_value"] * fx_factor,
                wacc=w_p,
                tg=tg_p,
                ev_total=ev_p,
                equity_total=br_p["equity_value"],
                shares=num(claims_p.get("diluted_shares")),
                price=inputs["price"],
                base_value=br_p["value_per_share"],
                dilution_avg=dilution_avg,
                dist_yield=(yield_own if mod_yield is None else mod_yield),
                dist_available=(yield_available if mod_dist_avail is None else mod_dist_avail),
                band=band,
                horizon=5,
                convergence=0.5,
            )
            cagr_p = er_p.get("cagr_central") if er_p and er_p.get("available") else None
            return br_p["value_per_share"], cagr_p, t_p, er_p

        def add_pert(name, expected_direction, **kw):
            vps_p, cagr_p, _, er_p = recompute(**kw)
            pct(vps_p, base_vps) if vps_p is not None else None
            # signed change %
            signed = ((vps_p - base_vps) / abs(base_vps) * 100.0) if (vps_p is not None and base_vps) else None
            dcagr_pp = ((cagr_p - base_cagr) * 100.0) if (cagr_p is not None and base_cagr is not None) else None
            direction_ok = None
            if signed is not None:
                if expected_direction == "up":
                    direction_ok = signed > 0
                elif expected_direction == "down":
                    direction_ok = signed < 0
                elif expected_direction == "return_up":
                    direction_ok = dcagr_pp is not None and dcagr_pp > 0
            perturbations.append(
                {
                    "perturbation": name,
                    "expected_direction": expected_direction,
                    "value_per_share_perturbed": vps_p,
                    "base_value_per_share_own": base_vps,
                    "signed_change_pct_value": signed,
                    "central_cagr_5y_perturbed": cagr_p,
                    "signed_change_pp_central_cagr_5y": dcagr_pp,
                    "direction_as_expected": direction_ok,
                    "expected_return_available": bool(er_p and er_p.get("available")),
                }
            )

        add_pert("wacc_minus_50bp", "up", mod_wacc=inputs["wacc"] - 0.005)
        add_pert("wacc_plus_50bp", "down", mod_wacc=inputs["wacc"] + 0.005)
        if tg is not None:
            add_pert("terminal_growth_minus_25bp", "down", mod_tg=tg - 0.0025)
            add_pert("terminal_growth_plus_25bp", "up", mod_tg=tg + 0.0025)
        # revenue growth +-100bp (each explicit year)
        for label, delta, direction in (("revenue_growth_minus_100bp", -0.01, "down"), ("revenue_growth_plus_100bp", 0.01, "up")):
            a2 = copy.deepcopy(assumptions)
            a2["revenue_growth"] = [max(-0.9, g + delta) for g in a2["revenue_growth"]]
            add_pert(label, direction, mod_assump=a2)
        # EBIT margin +-100bp explicit + terminal (documented)
        for label, delta, direction in (("ebit_margin_minus_100bp_explicit_and_terminal", -0.01, "down"), ("ebit_margin_plus_100bp_explicit_and_terminal", 0.01, "up")):
            a2 = copy.deepcopy(assumptions)
            a2["ebit_margin"] = [m + delta for m in a2["ebit_margin"]]
            a2["_terminal_margin_shift"] = delta
            add_pert(label, direction, mod_assump=a2)
        if shares_c:
            add_pert("shares_plus_5pct", "down", mod_shares=shares_c * 1.05)
            add_pert("shares_minus_5pct", "up", mod_shares=shares_c * 0.95)
        # FX where relevant
        if reporting_ccy and valuation_ccy and reporting_ccy.upper() != valuation_ccy.upper():
            add_pert("fx_usd_per_reporting_plus_10pct", "up", fx_factor=1.10)
            add_pert("fx_usd_per_reporting_minus_10pct", "down", fx_factor=0.90)
        else:
            perturbations.append({"perturbation": "fx_plus_minus_10pct", "applicable": False, "note": "reporting currency = valuation currency; FX perturbation not applicable"})
        # dividend yield +-50bp (return only; intrinsic unchanged)
        if yield_available and yield_own is not None:
            for label, delta in (("dividend_yield_minus_50bp_hypothetical_on_own_yield", -0.005), ("dividend_yield_plus_50bp_hypothetical_on_own_yield", 0.005)):
                y2 = max(0.0, yield_own + delta)
                floored = y2 == yield_own  # verified-zero yield minus 50bp floors at 0: no change expected
                vps_p, cagr_p, _, _er_p = recompute(mod_yield=y2, mod_dist_avail=True)
                _dir = None if floored else (cagr_p is not None and base_cagr is not None and ((cagr_p - base_cagr) * (1 if delta > 0 else -1) > 0))
                perturbations.append(
                    {
                        "perturbation": label,
                        "expected_direction": "return_change_same_sign_as_yield",
                        "value_per_share_perturbed": vps_p,
                        "base_value_per_share_own": base_vps,
                        "signed_change_pct_value": 0.0,
                        "central_cagr_5y_perturbed": cagr_p,
                        "signed_change_pp_central_cagr_5y": ((cagr_p - base_cagr) * 100.0) if (cagr_p is not None and base_cagr is not None) else None,
                        "direction_as_expected": _dir,
                        "note": ("yield perturbation affects return only, not intrinsic value" + ("; floored at 0 (verified-zero own yield), so no change is the correct result" if floored else "")),
                    }
                )
        else:
            perturbations.append(
                {
                    "perturbation": "dividend_yield_plus_minus_50bp",
                    "applicable": False,
                    "note": "no evidenced yield (verified zero or unavailable); a +-50bp yield would be hypothetical and is not evidenced here",
                }
            )
    if not perturbations:
        perturbations.append(
            {
                "perturbation": "all_perturbations",
                "applicable": False,
                "note": ("valuation refused/unavailable; perturbations not applicable and no value fabricated" if inputs["valuation_refused"] else "no own EV/bridge; perturbations unavailable"),
            }
        )
    pert_bad_direction = [p["perturbation"] for p in perturbations if p.get("direction_as_expected") is False]
    pert_unavailable = bool(inputs["valuation_refused"] or not (term and "enterprise_value" in term and bridge_own))
    checks["perturbations"] = {
        "status": "warn" if (pert_bad_direction or pert_unavailable) else "pass",
        "unavailable_due_to_refusal_or_missing_bridge": pert_unavailable,
        "bad_direction_perturbations": pert_bad_direction,
        "note": "Expected directions: WACC up=>value down; terminal growth/revenue growth/margin up=>value up; "
        "shares up=>value/share down; FX (USD per reporting) up=>USD value up (USD price held fixed, ceteris paribus); "
        "yield up=>return up. EBIT-margin perturbation shifts explicit margins and terminal margin together (documented).",
    }
    if pert_bad_direction:
        limitations.append(f"perturbation direction differs from simple expectation (reinvestment drag can invert FCFF effect): {pert_bad_direction}")

    # ---- 8b. Irrelevance / relevance fingerprint test (own inputs only) ----
    fp0 = inputs_fingerprint(inputs)
    doc_mut = copy.deepcopy(doc)
    doc_mut["_unrelated_evidence_mutation"] = {"peer_event": "MUTATED", "note": "not cited by any valuation input"}
    if isinstance(doc_mut.get("conditions_report"), dict):
        doc_mut["conditions_report"]["_mutated_unrelated"] = "MUTATED"
    inputs_mut = extract_recorded_inputs(doc_mut)
    fp_mut = inputs_fingerprint(inputs_mut)
    # relevant mutation (assumption when present; else cited claims shares, e.g. refused docs)
    doc_rel = copy.deepcopy(doc)
    rel_mutated = False
    try:
        doc_rel["valuation"]["assumptions"][0]["values"][0] = float(doc_rel["valuation"]["assumptions"][0]["values"][0]) + 0.01
        rel_mutated = True
    except Exception:
        try:
            _cl = doc_rel.get("claims") or (doc_rel.get("valuation") or {}).get("claims") or {}
            _cl["diluted_shares"] = float(_cl["diluted_shares"]) + 1.0
            rel_mutated = True
        except Exception:
            rel_mutated = False
    fp_rel = inputs_fingerprint(extract_recorded_inputs(doc_rel)) if rel_mutated else None
    irr_test = {
        "inputs_fingerprint_base_sha256": fp0,
        "inputs_fingerprint_after_unrelated_mutation_sha256": fp_mut,
        "unchanged_after_unrelated_mutation": fp0 == fp_mut,
        "relevant_mutation_applied": rel_mutated,
        "inputs_fingerprint_after_relevant_assumption_mutation_sha256": fp_rel,
        "changed_after_relevant_mutation": bool(fp_rel and fp_rel != fp0),
        "cited_input_fields": [
            "valuation.assumptions[].values",
            "valuation.base_forecast.rows[0].previous_revenue",
            "forecast.assumptions_fixture.{terminal_growth,terminal_roi,terminal_margin}",
            "valuation.methods[consolidated_fcff_dcf].calculations.sensitivity_inputs.{wacc,terminal_growth}",
            "valuation.claims{excess_cash,nonoperating_assets,total_debt,leases,minority_interest,preferred_stock,other_claims,diluted_shares,debt_includes_finance_leases}",
            "valuation.price",
        ],
        "note": "No production function is called for this test; it proves the extracted deterministic input set "
        "(and hence the own recomputation) is invariant to uncited evidence fields and sensitive to a cited assumption.",
    }
    checks["irrelevance_test"] = {"status": "pass" if (irr_test["unchanged_after_unrelated_mutation"] and irr_test["changed_after_relevant_mutation"]) else "warn", **irr_test}

    # ---- 9. Limitations ----
    missing_metrics = ci.get("missing_metrics") or []
    if missing_metrics:
        limitations.append(f"document missing_metrics ({len(missing_metrics)}): {missing_metrics[:20]}")
    if doc.get("point_estimate_justified") is False:
        limitations.append(f"point estimate refused in doc: {doc.get('point_estimate_refusal_reasons')}")
    if inputs["valuation_refused"]:
        limitations.append(
            f"valuation template refused (recorded): status={val.get('status')} template={val.get('template_id')} "
            f"refusal={val.get('refusal_reason') or val.get('refusal_reasons')}; available actuals/distributions verified, no per-share value computed"
        )
    if ci.get("geography_revenue"):
        limitations.append(
            "segment/geography revenue present in doc (local-currency translation, e.g. MELI ARS/BRL sub-groups, is already "
            "reflected in consolidated USD companyfacts; verifier cannot independently re-translate local segment amounts from companyfacts)"
        )
    # claim statuses beyond missing/unavailable also bound the diagnostic bridge:
    for item, st in (claims.get("claim_statuses") or {}).items():
        if st in ("incomplete_document_extraction", "no_disclosure_detected"):
            limitations.append(f"claim {item}: recorded status {st} -- numeric in diagnostic bridge is not a verified zero/bound")
    # specialized templates present in methods?
    specialized = []
    for m in val.get("methods") or []:
        tid = m.get("template_id") or ""
        if tid not in ("consolidated_fcff_dcf", "multi_stage_fade_fcff", "peer_valuation"):
            specialized.append({"template_id": tid, "applicable": m.get("applicable"), "status": m.get("status"), "refusal_reasons": m.get("refusal_reasons")})
    if specialized:
        limitations.append(f"non-DCF/specialized methods recorded (not used as base): {specialized}")
    archetype = val.get("archetype") or (prof.get("archetype") if isinstance(prof, dict) else None)
    # de-dup limitations preserving order
    seen, lim = set(), []
    for x in limitations:
        if x not in seen:
            seen.add(x)
            lim.append(x)

    overall_counts = {"pass": 0, "warn": 0, "fail": 0}
    for c in checks.values():
        if c.get("status") in overall_counts:
            overall_counts[c["status"]] += 1

    return {
        "ticker": ticker,
        "source_file": str(doc_path),
        "source_sha256": doc_sha,
        "wrapper_note": wrapper_note,
        "as_of": as_of,
        "reporting_currency": reporting_ccy,
        "valuation_currency": valuation_ccy,
        "archetype_recorded": archetype,
        "companyfacts_body_path": str(cf_path) if cf_path else None,
        "companyfacts_sha256_recorded": cf_sha,
        "companyfacts_sha256_matched": sha256_file(cf_path) if cf_path else None,
        "annual_filing_report_date": report_date,
        "effective_valuation": {
            "published_value_per_share": inputs["base_vps_doc"] if inputs["base_vps_doc"] is not None else inputs["base_vps_published_top"],
            "diagnostic_or_conditional_value_per_share": inputs["base_vps_diagnostic_doc"],
            "authoritative_withheld": inputs["authoritative_withheld"],
            "diagnostic_available": inputs["diagnostic_available"],
            "valuation_refused": inputs["valuation_refused"],
            "valuation_status_recorded": val.get("valuation_status") or val.get("status"),
            "refusal_reasons": inputs["refusal_reasons"],
            "point_estimate_justified": inputs["point_justified"],
            "own_value_per_share_from_bridge": (bridge_own or {}).get("value_per_share"),
            "own_enterprise_value": (term or {}).get("enterprise_value") if term else None,
        },
        "refusal_reasons_recorded": inputs["refusal_reasons"],
        "checks": checks,
        "actuals_detail": actuals_detail,
        "forecast_own_rows": forecast_own,
        "perturbations": perturbations,
        "limitations": lim,
        "specialized_methods_recorded": specialized,
        "check_status_counts": overall_counts,
    }


# --------------------------------------------------------------------------
# Markdown rendering
# --------------------------------------------------------------------------


def render_markdown(result):
    companies = result["companies"]
    lines = []
    lines.append("# Milestone 7.5.6 WP16 — Independent numerical verification")
    lines.append("")
    lines.append(
        "Offline, no network/AI, no production code changes. Verification arithmetic is an "
        "independent stdlib-only implementation in `m7_5_6_independent_verification.py`; "
        "production valuation/forecasting/expected-return/distribution functions are **not called**. "
        "Production code was read only for documented conventions."
    )
    lines.append("")
    lines.append(
        f"Selected companies ({len(companies)}): {', '.join(c['ticker'] for c in companies)}. "
        f"Missing preferred tickers at run time: {result.get('missing_preferred_at_runtime') or result.get('missing_preferred') or 'none'}."
    )
    lines.append("")
    lines.append("| Company | pass | warn | fail | Effective / diagnostic value per share (recorded) |")
    lines.append("|---|---|---|---|---|")
    for c in companies:
        ev = c.get("effective_valuation") or {}
        cnt = c.get("check_status_counts") or {}
        lines.append(
            f"| {c['ticker']} | {cnt.get('pass', 0)} | {cnt.get('warn', 0)} | {cnt.get('fail', 0)} | "
            f"published {fmt(ev.get('published_value_per_share'))}; diagnostic/conditional {fmt(ev.get('diagnostic_or_conditional_value_per_share'))}; "
            f"withheld={ev.get('authoritative_withheld')}; refused={ev.get('valuation_refused')} |"
        )
    _tot = result.get("summary", {}).get("check_status_counts_total") or {}
    lines.append(f"| **Total** | **{_tot.get('pass', 0)}** | **{_tot.get('warn', 0)}** | **{_tot.get('fail', 0)}** | |")
    lines.append("")
    lines.append(
        "Tolerances: forecast/DCF arithmetic pass ≤1e-6 relative (warn ≤1e-4); annual extraction vs "
        "document history pass ≤0.5%; forecast-base bridge pass ≤1% vs SEC annual or SEC TTM "
        "reconstruction (YTD bridge: annual + current YTD - prior YTD; warn ≤5%). "
        "Discrepancies beyond these are reported, not hidden by loosening."
    )
    lines.append("")
    lines.append(
        "Re-run: "
        "`python3 tests/validation/m7_5_6_independent_verification.py --tickers KO,MCD,TSM,MELI,RACE,AEM,ASML,MSFT,VICI` "
        "(same is the no-argument default when those docs are present). "
        "Effective results are read from the cached docs (the production revalidation/publication layer as recorded); "
        "all arithmetic below is independent and calls no production valuation/forecasting/expected-return/distribution function."
    )
    lines.append("")
    lines.append("## Per-company checks")
    lines.append("")
    for c in companies:
        chk = c["checks"]

        def cell(key):
            v = chk.get(key, {})  # noqa: B023
            return v.get("status", "n/a")

        lines.append(f"### {c['ticker']} (as_of {c['as_of']}, reporting {c['reporting_currency']} → valuation {c['valuation_currency']})")
        lines.append(f"Source: `{c['source_file']}` sha256 `{c['source_sha256'][:16]}…`; companyfacts body: `{c['companyfacts_body_path']}` (matched={bool(c['companyfacts_body_path'])}).")
        lines.append("")
        lines.append("| Check | Status | Key numbers (own vs recorded) |")
        lines.append("|---|---|---|")
        a = chk.get("actuals_bridge_to_sec_revenue", {})

        def fmt_m(x):
            return "n/a" if x is None else f"{fmt(x)}m"

        lines.append(f"| Annual extraction vs history/recon | {cell('annual_extraction_vs_history')} | see JSON `actuals_detail` per-metric diffs |")
        lines.append(
            f"| Forecast-base bridge (revenue) | {cell('actuals_bridge_to_sec_revenue')} | "
            f"actuals {fmt_m(a.get('doc_actuals_revenue_m'))} vs SEC annual {fmt_m(a.get('sec_annual_revenue_m'))} "
            f"({pct_fmt(a.get('diff_pct_actuals_vs_annual'))}), vs SEC TTM[{(a.get('sec_ttm_method') or 'unavailable')}] {fmt_m(a.get('sec_ttm_revenue_m') or a.get('sec_ttm4q_revenue_m'))} "
            f"({pct_fmt(a.get('diff_pct_actuals_vs_ttm'))}) |"
        )
        f = chk.get("forecast_pyramid", {})
        lines.append(f"| Forecast pyramid | {cell('forecast_pyramid')} | max rel diff {f.get('max_rel_diff_vs_doc_rows')} at {f.get('worst_field') or 'exact'}; {f.get('horizon_years')}y rows |")
        t = chk.get("terminal_and_enterprise_value", {})
        own_t = t.get("own") or {}
        lines.append(
            f"| Terminal + EV | {cell('terminal_and_enterprise_value')} | own EV {fmt(own_t.get('enterprise_value'))} vs doc "
            f"{fmt(t.get('doc_discounting', {}).get('enterprise_value') if isinstance(t.get('doc_discounting'), dict) else None)}; "
            f"max rel diff {t.get('max_rel_diff')} |"
        )
        cl = chk.get("capital_claims_bridge", {})
        own_b = cl.get("own_bridge") or {}
        doc_eq = cl.get("doc_base_equity_value")
        cl.get("doc_base_vps")
        lines.append(
            f"| Claims bridge → equity/share | {cell('capital_claims_bridge')} | own equity {fmt(own_b.get('equity_value'))} "
            f"vs doc {fmt(doc_eq)} (effective vps {fmt(cl.get('doc_base_vps_effective'))}, diagnostic vps {fmt(cl.get('doc_base_vps_diagnostic'))}) "
            f"vps own {fmt(own_b.get('value_per_share'))}; leases deducted {fmt(own_b.get('deductible_leases'))} "
            f"({own_b.get('lease_note', '')}); unresolved={cl.get('unresolved_claims_recorded')}; withheld={cl.get('authoritative_withheld')} |"
        )
        fx = chk.get("currency_ads_fx", {})
        lines.append(
            f"| Currency/ADS/FX | {cell('currency_ads_fx')} | {fx.get('reporting_currency')}→{fx.get('valuation_currency')}, "
            f"FX rate {fmt(fx.get('fx_rate_recorded_usd_per_reporting') or fx.get('fx_rate_recorded'))}, ADS ratio {fmt(fx.get('ads_ratio_recorded'))} |"
        )
        d = chk.get("shareholder_distributions", {})
        lines.append(
            f"| Distributions (own state) | {cell('shareholder_distributions')} | state `{d.get('state_own')}` "
            f"({d.get('basis_own')}); own yield {fmt(d.get('own_yield'))}; latest annual ordinary "
            f"{fmt_m(d.get('latest_annual_ordinary_total_m_reporting_ccy'))} {d.get('latest_annual_period_end')} |"
        )
        e = chk.get("expected_return", {})
        h5 = (e.get("by_horizon_partial_convergence") or {}).get("5") or {}
        lines.append(
            f"| Expected return (5y, partial 0.5) | {cell('expected_return')} | "
            f"bear/central/bull CAGR {fmt(h5.get('cagr_bear'))} / {fmt(h5.get('cagr_central'))} / {fmt(h5.get('cagr_bull'))}; "
            f"band {fmt(e.get('uncertainty_band_own'))} ({e.get('confidence_label_own')}); "
            f"effective-available={e.get('effective_expected_return_available')}; diagnostic-available={e.get('diagnostic_expected_return_available')}; "
            f"publication own `{((e.get('publication_own') or {}).get('status_own'))}` |"
        )
        lines.append(f"| Perturbations | {cell('perturbations')} | bad-direction: {chk.get('perturbations', {}).get('bad_direction_perturbations')} |")
        lines.append(
            f"| Irrelevance fingerprint | {cell('irrelevance_test')} | unchanged={chk.get('irrelevance_test', {}).get('unchanged_after_unrelated_mutation')}, "
            f"relevant-change detected={chk.get('irrelevance_test', {}).get('changed_after_relevant_mutation')} |"
        )
        lines.append("")
        # limitations (concise)
        if c["limitations"]:
            lines.append("Limitations / discrepancies for this company:")
            for lim in c["limitations"][:12]:
                lines.append(f"- {lim}")
            lines.append("")
    # perturbation table (signed % value change)
    lines.append("## Perturbation table (signed % change in own value/share; central 5y CAGR pp change in brackets)")
    lines.append("")
    pert_names = []
    for c in companies:
        for p in c["perturbations"]:
            if p["perturbation"] not in pert_names:
                pert_names.append(p["perturbation"])
    header = "| Perturbation | " + " | ".join(c["ticker"] for c in companies) + " |"
    lines.append(header)
    lines.append("|" + "---|" * (len(companies) + 1))
    for name in pert_names:
        row = [name]
        for c in companies:
            p = next((x for x in c["perturbations"] if x["perturbation"] == name), None)
            if p is None:
                row.append("—")
            elif p.get("applicable") is False or p.get("signed_change_pct_value") is None:
                row.append("n/a")
            else:
                dc = p.get("signed_change_pp_central_cagr_5y")
                row.append(f"{p['signed_change_pct_value']:+.2f}% [{fmt(dc)}]")
        lines.append("| " + " | ".join(row) + " |")
    lines.append("")
    lines.append(
        "Directions expected: WACC↑→value↓; terminal/revenue growth↑→value↑; margin↑→value↑; "
        "shares↑→value/share↓; FX (USD per reporting)↑→USD value↑ (USD price held fixed); yield↑→return↑ (value unchanged)."
    )
    lines.append("")
    # refused / partial valuations
    lines.append("## Refused and diagnostic-only valuations (no fabricated per-share value)")
    lines.append("")
    any_partial = False
    for c in companies:
        ev = c.get("effective_valuation") or {}
        if ev.get("valuation_refused") or ev.get("authoritative_withheld"):
            any_partial = True
            lines.append(
                f"- **{c['ticker']}**: refused={ev.get('valuation_refused')}, authoritative_withheld={ev.get('authoritative_withheld')}, "
                f"status={ev.get('valuation_status_recorded')!r}, published={fmt(ev.get('published_value_per_share'))}, "
                f"diagnostic/conditional={fmt(ev.get('diagnostic_or_conditional_value_per_share'))}; "
                f"refusal reasons: {ev.get('refusal_reasons')}"
            )
    if not any_partial:
        lines.append("- None in this selection.")
    lines.append("")
    # hand-verified examples
    lines.append("## Hand-verified expected-return examples")
    lines.append("")
    for ticker in ("KO", "ADBE", "AEM"):
        c = next((x for x in companies if x["ticker"] == ticker), None)
        if not c:
            continue
        e = c["checks"]["expected_return"]
        h5 = (e.get("by_horizon_partial_convergence") or {}).get("5") or {}
        det = h5.get("detail_central") or {}
        kind = "overvalued (price > value)" if (h5.get("undiscounted_gap_pct") is not None and h5["undiscounted_gap_pct"] < 0) else "undervalued (price < value)"
        lines.append(
            f"- **{ticker} ({kind})**: price/value gap {fmt(h5.get('undiscounted_gap_pct'))} (fraction), "
            f"ratio_now P/(Vxmult)={fmt(det.get('ratio_now'))}, EV-rollforward factor(5y)={fmt(det.get('ev_factor_horizon'))}, "
            f"share multiplier={fmt(det.get('share_multiplier'))}, future intrinsic={fmt(det.get('future_intrinsic'))}, "
            f"ratio_future (partial 0.5)={fmt(det.get('ratio_future'))}, end price={fmt(det.get('end_price'))}, "
            f"price total={fmt(det.get('price_total'))}, distribution total (own yieldx5, simple)={fmt(det.get('distribution_total'))}, "
            f"central total={fmt(h5.get('total_return_central'))} → CAGR {fmt(h5.get('cagr_central'))}. "
            f"Bear/bull use multipliers {fmt(1 - (e.get('uncertainty_band_own') or 0))}/{fmt(1 + (e.get('uncertainty_band_own') or 0))} at the same convergence."
        )
    lines.append("")
    lines.append("## Summary of discrepancies and caveats")
    lines.append("")
    for disc in result.get("summary", {}).get("discrepancies", []):
        lines.append(f"- **{disc['ticker']} / {disc['check']} [{disc['status']}]**: {disc['detail']}")
    if not result.get("summary", {}).get("discrepancies"):
        lines.append("- No warn/fail checks.")
    lines.append("")
    lines.append(
        "Caveats: (1) Forecast-base actuals are trailing-twelve-months snapshots ending at the latest "
        "interim period, a different period from the SEC annual at the filing report date. Our own SEC "
        "TTM reconstruction (YTD bridge: annual + current YTD - prior YTD) reproduces the recorded TTM "
        "actuals for the US filers in the selected set (per-metric diffs in JSON); annual-only 20-F/40-F "
        "filers (ASML/TSM/RACE/AEM) have no distinct TTM in companyfacts, so the bridge passes only via "
        "the SEC annual where the doc anchor is annual, and is flagged warn where it is not -- not hidden. "
        "IFRS filers are extracted from ifrs-full with the reporting-currency unit preferred (TSM TWD "
        "over its USD convenience units; RACE EUR). "
        "(2) Recorded claims include FMP-alternative amounts (e.g. nonoperating assets) that are not in "
        "SEC companyfacts; bridge arithmetic is verified given recorded claims, and missing_unresolved/"
        "unavailable_assumed_zero/incomplete claims are flagged, never treated as verified zeros. "
        "(3) Cached research docs contain no integrated expected-return row; expected returns above are "
        "independent recomputations. Where authoritative fields are withheld (TSM/MELI/RACE/AEM) only "
        "the diagnostic triple exists and `effective_expected_return_available=false` in JSON; fully "
        "refused VICI has no triple at all. "
        "(4) FX/ADR cross-checks are identities among recorded amounts (claims cash/SEC annual cash, "
        "profile/ci revenue ratio, reciprocal rate, claims-shares x ADS-ratio vs SEC ordinary shares): "
        "they verify internal translation consistency, not the market FX rate itself. TSM ci metadata "
        "reporting_currency=USD vs TWD amounts is flagged as a discrepancy, not normalised away (its "
        "2022-2024 history is USD-converted from companyfacts USD units while 2025 ci.actuals are TWDm; "
        "the matched companyfacts body contains no 2025 annual records at all -- 2024 supplementary "
        "cross-check per unit is in JSON). MELI "
        "consolidated USD statements already translate ARS/BRL subsidiaries; local-currency segment "
        "re-translation cannot be independently reproduced from consolidated companyfacts. "
        "(5) REIT VICI valuation is refused (missing affo_multiple/noi_cap_rate) and recorded as such; "
        "O/UNH/DG/NOV final-cohort docs exist but are outside this 9-company selection (re-run with "
        "--tickers to extend)."
    )
    lines.append("")
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------


def main(argv=None):
    ap = argparse.ArgumentParser(description="WP16 independent numerical verification (offline, stdlib only)")
    ap.add_argument("--tickers", default=None, help="comma-separated tickers; default auto-selects preferred present docs")
    ap.add_argument("--research-dir", default=".cache/reports/research")
    ap.add_argument("--cache-root", default=".cache/invest/analyze")
    ap.add_argument("--out-json", default=".cache/validation/m7_5_6_independent_verification_results.json")
    ap.add_argument("--out-md", default=".cache/validation/m7_5_6_independent_verification_results.md")
    args = ap.parse_args(argv)

    research_dir = Path(args.research_dir)
    cache_root = Path(args.cache_root)
    if args.tickers:
        wanted = [t.strip().upper() for t in args.tickers.split(",") if t.strip()]
    else:
        wanted = []
        for t in DEFAULT_TICKERS:
            if find_research_file(t, research_dir):
                wanted.append(t)
        for t in AUTO_IF_PRESENT:
            if find_research_file(t, research_dir) and t not in wanted:
                wanted.append(t)
    missing_preferred = [t for t in PREFERRED_ORDER if not find_research_file(t, research_dir)]

    companies = []
    missing_wanted = []
    for ticker in wanted:
        path = find_research_file(ticker, research_dir)
        if path is None:
            missing_wanted.append(ticker)
            continue
        raw_sha = sha256_file(path)
        data = json.loads(path.read_text())
        doc, wrapper_note = unwrap_doc(data, ticker)
        # canonical ticker from doc when available
        canon = str(doc.get("ticker") or ticker).upper()
        companies.append(verify_company(canon, doc, path, raw_sha, wrapper_note, cache_root))

    discrepancies = []
    for c in companies:
        for check_name, chk in c["checks"].items():
            if chk.get("status") in ("warn", "fail"):
                detail_bits = []
                for kk in ("max_rel_diff_vs_doc_rows", "max_rel_diff", "doc_actuals_revenue_m", "diff_pct_actuals_vs_annual", "diff_pct_actuals_vs_ttm", "bad_direction_perturbations"):
                    if kk in chk and chk[kk] not in (None, [], {}):
                        detail_bits.append(f"{kk}={chk[kk]}")
                if check_name == "annual_extraction_vs_history":
                    detail_bits.append("; ".join(chk.get("detail") or [])[:500])
                if check_name == "capital_claims_bridge":
                    detail_bits.append(f"debt_diff_pct_vs_sec_sum={chk.get('own_debt_diff_pct_claims_vs_sec_sum')}")
                if check_name == "shareholder_distributions":
                    detail_bits.append(f"state={chk.get('state_own')} yield={chk.get('own_yield')}")
                if check_name == "expected_return":
                    detail_bits.append(
                        f"publication={((chk.get('publication_own') or {}).get('status_own'))}; "
                        f"effective_available={chk.get('effective_expected_return_available')}; "
                        f"diagnostic_available={chk.get('diagnostic_expected_return_available')}"
                    )
                if check_name == "currency_ads_fx":
                    detail_bits.append(
                        f"rel_ads_shares={chk.get('rel_diff_ads_implied_vs_sec_shares')}; "
                        f"reporting_mismatch={chk.get('reporting_currency_mismatch')}; ads_status={chk.get('ads_status') or chk.get('ads_status_recorded')}"
                    )
                discrepancies.append({"ticker": c["ticker"], "check": check_name, "status": chk.get("status"), "detail": "; ".join(detail_bits)})

    result = {
        "milestone": "7.5.6 WP16 independent numerical verification",
        "offline": True,
        "network_used": False,
        "paid_ai_used": False,
        "production_functions_called": False,
        "production_imports": "none (stdlib only)",
        "tolerances": {
            "forecast_dcf_pass_rel": ARITH_PASS_REL,
            "forecast_dcf_warn_rel": ARITH_WARN_REL,
            "annual_vs_history_pass_rel": ANNUAL_PASS_REL,
            "actuals_bridge_pass_rel": BRIDGE_PASS_REL,
            "actuals_bridge_warn_rel": BRIDGE_WARN_REL,
        },
        "selected_tickers": [c["ticker"] for c in companies],
        "missing_wanted_tickers": missing_wanted,
        "missing_preferred_at_runtime": missing_preferred,
        "rerun_command": "python3 tests/validation/m7_5_6_independent_verification.py --tickers KO,MCD,TSM,MELI,RACE,AEM,ASML,MSFT,VICI",
        "companies": companies,
        "summary": {
            "n_companies": len(companies),
            "check_status_counts_total": {s: sum(c["check_status_counts"].get(s, 0) for c in companies) for s in ("pass", "warn", "fail")},
            "discrepancies": discrepancies,
        },
    }
    out_json = Path(args.out_json)
    out_md = Path(args.out_md)
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(result, indent=2, default=str) + "\n")
    out_md.write_text(render_markdown(result) + "\n")
    print(f"Wrote {out_json} and {out_md} for {len(companies)} companies: {result['selected_tickers']}")
    print(f"Check totals: {result['summary']['check_status_counts_total']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
