"""Milestone 7.2E — production adapter from company research to a red-flag payload.

``build_payload_from_analysis`` turns the unified ``analyze_ticker`` result (M2 financials,
M3 condition summaries, M4 company intelligence, M5 dependencies, M6 valuation and M7.1.3
identity) into the normalized :class:`invest.redflags.context.CompanyContext` payload. No
hand-written ``--context`` file is required for ordinary company analysis.

Rules for the adapter:

* only real, dated evidence becomes a fact or a metric — a missing input stays missing and
  becomes an explicit limitation, never a fabricated zero;
* every fact carries a deterministic evidence id, a source URL and its original publication
  (filing) dates so findings remain auditable;
* governance, guidance and capital blocks produced by their own agents are passed through
  unchanged when supplied; a lightweight capital view is derived only from reported facts;
* payload construction never contacts the network or calls OpenAI. The acquisition helpers
  (:func:`load_or_analyze`, :func:`payload_for_cli`) delegate to the existing analysis /
  governance pipeline only when the caller explicitly enables live work.
"""
# pylint: disable=missing-function-docstring, missing-class-docstring, too-many-arguments, too-many-locals, too-many-branches, too-many-statements, too-many-return-statements, too-many-lines, too-many-instance-attributes, too-few-public-methods, broad-exception-caught, invalid-name, line-too-long

from __future__ import annotations

import contextlib
import json
import statistics
from datetime import UTC, datetime
from pathlib import Path

from ..artifacts import iso_utc
from ..coercion import linear_percentile, safe_divide, to_float

DEFAULT_ANALYSIS_CACHE = Path(".cache/invest/analyze")
DEFAULT_REPORTS_CACHE = Path(".cache/reports/research")

ANNUAL_REQUESTED_MIN = 5
ANNUAL_REQUESTED_MAX = 10
QUARTERLY_REQUESTED_MIN = 8
QUARTERLY_REQUESTED_MAX = 12

# Company-input keys that already use a canonical context key.
_SOURCE_TO_CANONICAL: dict[str, str] = {
    "revenue": "revenue",
    "operating_income": "operating_income",
    "pretax_income": "pretax_income",
    "net_income": "net_income",
    "depreciation_amortization": "depreciation_amortization",
    "depreciation_ppe": "depreciation",
    "depreciation": "depreciation",
    "capex": "capex",
    "capex_intangible": "capex_intangible",
    "operating_cash_flow": "operating_cash_flow",
    "cash_and_equivalents": "cash_and_equivalents",
    "short_term_investments": "short_term_investments",
    "total_debt": "total_debt",
    "long_term_debt": "long_term_debt",
    "stockholders_equity": "stockholder_equity",
    "equity": "stockholder_equity",
    "total_assets": "total_assets",
    "assets": "total_assets",
    "ebit": "ebit",
    "interest_expense": "interest_expense",
    "income_tax_expense": "income_tax_expense",
    "sbc": "sbc",
    "receivables": "receivables",
    "inventory": "inventory",
    "payables": "payables",
    "diluted_shares": "diluted_shares",
    "shares_outstanding": "shares_outstanding",
    "dividends_paid": "dividends_paid",
    "buybacks": "buybacks",
    # Present only when an enriched package (or a caller-supplied fixture) reports them.
    "cogs": "cogs",
    "sga": "sga",
    "current_assets": "current_assets",
    "current_liabilities": "current_liabilities",
    "total_liabilities": "total_liabilities",
    "ppe": "ppe",
    "retained_earnings": "retained_earnings",
    "working_capital": "working_capital",
    "goodwill": "goodwill",
    "goodwill_and_intangibles": "goodwill_and_intangibles",
    "acquisitions": "acquisitions",
    "intangible_assets_net": "intangible_assets_net",
    "gross_profit": "gross_profit",
    "selling_marketing": "selling_marketing",
    "general_administrative": "general_administrative",
    "rpo": "rpo",
    "deferred_revenue": "deferred_revenue",
}

# Convenience aliases documented in ``extra.aliases``. They share the source evidence id.
_CANONICAL_ALIASES = {"assets": "total_assets", "equity": "stockholder_equity", "ebit": "operating_income"}

# Metrics dated on a filing cover page rather than at the balance-sheet date.
_COVER_METRICS = frozenset({"shares_outstanding"})

# Reported facts that remain useful provenance but are not canonical context keys.
_ADDITIONAL_FACTS = (
    "amortization_intangible",
    "depreciation_rou",
    "capex_tangible",
    "cash_and_investments",
    "cash_taxes_paid",
    "short_term_borrowings",
    "finance_lease_liabilities",
    "operating_lease_liabilities",
    "operating_lease_current",
    "operating_lease_noncurrent",
    "minority_interest",
    "preferred_stock",
)

_DERIVED_SERIES = (
    "ebitda",
    "net_debt",
    "net_debt_over_ebitda",
    "free_cash_flow",
    "fcf_conversion",
    "operating_margin",
    "gross_margin",
    "dso",
    "dio",
    "dpo",
    "cash_conversion_cycle",
    "interest_coverage",
    "roic",
    "revenue_growth",
    "rpo_growth",
    "sbc_intensity",
)


# --------------------------------------------------------------------------------------
# small deterministic helpers
# --------------------------------------------------------------------------------------


def _value_from_entry(entry) -> float | None:
    """Read a numeric value from either a flat metric or a ``{"value_m": ...}`` fact row."""
    if isinstance(entry, dict):
        for key in ("value_m", "value", "raw_value"):
            number = to_float(entry.get(key))
            if number is not None:
                return number
        return None
    return to_float(entry)


def _iso(value) -> str | None:
    """Serialise datetimes/dates deterministically; leave ISO strings untouched."""
    if value is None:
        return None
    if isinstance(value, datetime):
        aware = value if value.tzinfo is not None else value.replace(tzinfo=UTC)
        return iso_utc(aware)
    return str(value)


def _period_key(value) -> str | None:
    """Normalise a period end to its ISO date part."""
    if value is None:
        return None
    text = str(value).strip()
    return text[:10] if len(text) >= 10 else None


def _as_datetime(value) -> datetime | None:
    """Decode a point-in-time cutoff; naive values are treated as UTC (CLI convenience)."""
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    if isinstance(value, str) and value.strip():
        try:
            parsed = datetime.fromisoformat(value.strip())
        except ValueError:
            return None
        return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)
    return None


def _dedupe(values) -> list:
    """Stable de-duplication that drops empty strings/None."""
    seen: set = set()
    out = []
    for value in values:
        if value is None or value == "":
            continue
        marker = value if isinstance(value, str) else json.dumps(value, sort_keys=True, default=str)
        if marker in seen:
            continue
        seen.add(marker)
        out.append(value)
    return out


def _claim_verified_zero(actuals: dict, key: str) -> bool:
    status = (actuals.get("claim_statuses") or {}).get(key)
    return status == "verified_zero"


# --------------------------------------------------------------------------------------
# history timeframe
# --------------------------------------------------------------------------------------


def history_timeframe(annual_years: int, quarterly_periods: int) -> dict:
    """Describe available vs requested history and emit explicit limitations.

    The contract requests 5-10 annual periods and 8-12 quarterly periods. A shorter history is
    usable but recorded as a limitation; it is never padded or fabricated.
    """
    annual = max(0, int(annual_years or 0))
    quarterly = max(0, int(quarterly_periods or 0))
    limitations: list[str] = []
    if annual < ANNUAL_REQUESTED_MIN:
        limitations.append(f"annual history covers {annual} fiscal period(s); 5-10 annual periods are requested, so multi-year trend and incremental-return diagnostics are shortened.")
    if quarterly < QUARTERLY_REQUESTED_MIN:
        limitations.append(f"quarterly history covers {quarterly} quarter(s); 8-12 quarterly periods are requested, so near-term run-rate and interim-deterioration diagnostics are limited.")
    return {
        "annual": {
            "available": annual,
            "requested_min": ANNUAL_REQUESTED_MIN,
            "requested_max": ANNUAL_REQUESTED_MAX,
            "status": "adequate" if annual >= ANNUAL_REQUESTED_MIN else "short",
        },
        "quarterly": {
            "available": quarterly,
            "requested_min": QUARTERLY_REQUESTED_MIN,
            "requested_max": QUARTERLY_REQUESTED_MAX,
            "status": "adequate" if quarterly >= QUARTERLY_REQUESTED_MIN else "short",
        },
        "limitations": limitations,
    }


# --------------------------------------------------------------------------------------
# financial normalisation
# --------------------------------------------------------------------------------------


def _latest_statement_period(period_values: dict[str, dict]) -> str | None:
    candidates = sorted(period for period, values in period_values.items() if values.get("revenue") is not None or values.get("total_assets") is not None)
    return candidates[-1] if candidates else None


def _normalise_financials(inputs: dict, annual: dict) -> dict:
    """Return canonical period values, fact metadata, actuals and the current/prior period."""
    actuals = inputs.get("actuals") or {}
    fact_entries = inputs.get("facts") or {}
    rows = inputs.get("history") or []
    period_values: dict[str, dict] = {}
    history_meta: dict[tuple[str, str], dict] = {}

    for row in rows:
        if not isinstance(row, dict):
            continue
        period = _period_key(row.get("period_end"))
        if not period:
            continue
        sources = row.get("sources") or {}
        for source_metric, raw in (row.get("metrics") or {}).items():
            canonical = _SOURCE_TO_CANONICAL.get(source_metric)
            value = to_float(raw)
            if canonical is None or value is None:
                continue
            period_values.setdefault(period, {}).setdefault(canonical, value)
            source = sources.get(source_metric) or {}
            if source:
                history_meta[(period, canonical)] = {
                    "source_metric": source_metric,
                    "original_tag": source.get("tag"),
                    "filed": source.get("filed"),
                    "source": "company_inputs.history",
                }

    fact_meta: dict[str, dict] = {}
    fact_periods: list[str] = []
    for source_metric, entry in fact_entries.items():
        canonical = _SOURCE_TO_CANONICAL.get(source_metric)
        value = _value_from_entry(entry)
        if canonical is None or value is None:
            continue
        meta = entry if isinstance(entry, dict) else {}
        period = _period_key(meta.get("period_end")) or _period_key(annual.get("report_date"))
        if not period:
            continue
        period_values.setdefault(period, {})[canonical] = value
        fact_periods.append(period)
        fact_meta[canonical] = {
            "source_metric": source_metric,
            "period_end": period,
            "filed": meta.get("filed") or meta.get("filing_date") or annual.get("filing_date"),
            "form": meta.get("form") or annual.get("form"),
            "accession": meta.get("accession") or annual.get("accession"),
            "original_tag": meta.get("original_tag") or meta.get("taxonomy"),
            "value": value,
            "source": "company_inputs.facts",
        }

    annual_period = _period_key(annual.get("report_date"))
    if annual_period:
        current = annual_period
    elif fact_periods:
        current = max(fact_periods)
    else:
        current = _latest_statement_period(period_values)

    if current is None:
        return {
            "facts": {},
            "prior_facts": {},
            "history": {},
            "period_values": period_values,
            "fact_meta": {},
            "history_meta": {},
            "actuals": actuals,
            "current": None,
            "prior": None,
        }

    period_values.setdefault(current, {})
    for source_metric, raw in actuals.items():
        canonical = _SOURCE_TO_CANONICAL.get(source_metric)
        value = to_float(raw)
        if canonical is None or value is None:
            continue
        period_values[current].setdefault(canonical, value)
        if canonical not in fact_meta:
            fact_meta[canonical] = {
                "source_metric": source_metric,
                "period_end": current,
                "filed": annual.get("filing_date"),
                "form": annual.get("form"),
                "accession": annual.get("accession"),
                "original_tag": None,
                "value": value,
                "source": "company_inputs.actuals",
            }

    statement_periods = sorted(period for period, values in period_values.items() if values.get("revenue") is not None or values.get("total_assets") is not None)
    prior_candidates = [period for period in statement_periods if period < current]
    prior = prior_candidates[-1] if prior_candidates else None

    # Accounting identities and alias mappings that are safe to derive from reported facts.
    for values in period_values.values():
        if values.get("working_capital") is None and values.get("current_assets") is not None and values.get("current_liabilities") is not None:
            values["working_capital"] = values["current_assets"] - values["current_liabilities"]
        if values.get("total_liabilities") is None and values.get("total_assets") is not None and values.get("stockholder_equity") is not None:
            values["total_liabilities"] = values["total_assets"] - values["stockholder_equity"]
        if values.get("goodwill_and_intangibles") is None and values.get("goodwill") is not None and values.get("intangible_assets_net") is not None:
            values["goodwill_and_intangibles"] = values["goodwill"] + values["intangible_assets_net"]
        if values.get("cogs") is None and values.get("gross_profit") is not None and values.get("revenue") is not None:
            values["cogs"] = values["revenue"] - values["gross_profit"]
        if values.get("sga") is None and values.get("selling_marketing") is not None and values.get("general_administrative") is not None:
            values["sga"] = values["selling_marketing"] + values["general_administrative"]
        if values.get("ebit") is None and values.get("operating_income") is not None:
            values["ebit"] = values["operating_income"]
        if values.get("equity") is None and values.get("stockholder_equity") is not None:
            values["equity"] = values["stockholder_equity"]
        if values.get("depreciation") is None and values.get("depreciation_amortization") is not None:
            values["depreciation"] = values["depreciation_amortization"]

    facts = dict(period_values[current])
    # Cover-page share counts are dated after the balance-sheet date but describe the same filing.
    for period in sorted(period_values):
        if period <= current:
            continue
        for metric in _COVER_METRICS:
            if period_values[period].get(metric) is not None and facts.get(metric) is None:
                facts[metric] = period_values[period][metric]

    history: dict[str, list[tuple[str, float]]] = {}
    for metric in {key for values in period_values.values() for key in values}:
        points = [(period, period_values[period][metric]) for period in sorted(period_values) if period_values[period].get(metric) is not None]
        if points:
            history[metric] = points

    prior_facts = dict(period_values.get(prior) or {}) if prior else {}
    return {
        "facts": facts,
        "prior_facts": prior_facts,
        "history": history,
        "period_values": period_values,
        "fact_meta": fact_meta,
        "history_meta": history_meta,
        "actuals": actuals,
        "current": current,
        "prior": prior,
    }


def _invested_capital(values: dict, *, zero_short_term_investments: bool) -> tuple[float | None, str]:
    debt = values.get("total_debt")
    equity = values.get("stockholder_equity")
    cash = values.get("cash_and_equivalents")
    sti = values.get("short_term_investments")
    if cash is not None and sti is None and zero_short_term_investments:
        sti = 0.0
    if debt is not None and equity is not None and cash is not None and sti is not None:
        return debt + equity - cash - sti, "total_debt + equity - cash - short_term_investments"
    if equity is not None and cash is not None and sti is not None and values.get("total_assets") is not None:
        return values["total_assets"] - cash - sti, "total_assets - cash - short_term_investments (no total_debt reported)"
    return None, "unavailable"


def _period_metrics(values: dict, prior_values: dict | None, *, tax_fallback: float | None, zero_short_term_investments: bool) -> dict:
    """Compute one period's derived metrics from reported facts only."""
    out: dict[str, float] = {}
    revenue = values.get("revenue")
    operating_income = values.get("operating_income")
    depreciation = values.get("depreciation_amortization")
    if depreciation is None:
        depreciation = values.get("depreciation")
    if operating_income is not None and depreciation is not None:
        out["ebitda"] = operating_income + depreciation

    cash = values.get("cash_and_equivalents")
    sti = values.get("short_term_investments")
    if sti is None and zero_short_term_investments:
        sti = 0.0
    total_debt = values.get("total_debt")
    net_debt = None
    if total_debt is not None and cash is not None and sti is not None:
        net_debt = total_debt - cash - sti
        out["net_debt"] = net_debt
    ebitda = out.get("ebitda")
    if net_debt is not None and ebitda is not None and ebitda > 0:
        out["net_debt_over_ebitda"] = net_debt / ebitda

    operating_cash_flow = values.get("operating_cash_flow")
    capex = values.get("capex")
    net_income = values.get("net_income")
    free_cash_flow = operating_cash_flow - capex if operating_cash_flow is not None and capex is not None else None
    if free_cash_flow is not None:
        out["free_cash_flow"] = free_cash_flow
        if net_income is not None and net_income > 0:
            out["fcf_conversion"] = free_cash_flow / net_income

    if operating_income is not None and revenue:
        out["operating_margin"] = operating_income / revenue
    cogs = values.get("cogs")
    if revenue and cogs is not None:
        out["gross_margin"] = (revenue - cogs) / revenue

    receivables = values.get("receivables")
    inventory = values.get("inventory")
    payables = values.get("payables")
    dso = receivables / revenue * 365 if receivables is not None and revenue else None
    dio = inventory / cogs * 365 if inventory is not None and cogs else None
    dpo = payables / cogs * 365 if payables is not None and cogs else None
    if dso is not None:
        out["dso"] = dso
    if dio is not None:
        out["dio"] = dio
    if dpo is not None:
        out["dpo"] = dpo
    if dso is not None and dio is not None and dpo is not None:
        out["cash_conversion_cycle"] = dso + dio - dpo

    interest = values.get("interest_expense")
    if operating_income is not None and interest and interest > 0:
        out["interest_coverage"] = operating_income / interest

    pretax = values.get("pretax_income")
    tax = values.get("income_tax_expense")
    tax_rate = None
    if pretax is not None and tax is not None and pretax > 0:
        rate = tax / pretax
        if 0.0 <= rate <= 0.6:
            tax_rate = rate
    if tax_rate is None:
        tax_rate = tax_fallback
    if tax_rate is not None:
        out["effective_tax_rate"] = tax_rate
    if operating_income is not None and tax_rate is not None:
        invested, _basis = _invested_capital(values, zero_short_term_investments=zero_short_term_investments)
        prior_invested = _invested_capital(prior_values or {}, zero_short_term_investments=zero_short_term_investments)[0]
        capital_base = (invested + prior_invested) / 2 if invested is not None and prior_invested is not None else invested
        if capital_base is not None and capital_base > 0:
            out["roic"] = operating_income * (1.0 - tax_rate) / capital_base

    sbc = values.get("sbc")
    if sbc is not None and revenue:
        out["sbc_intensity"] = sbc / revenue
    if prior_values and prior_values.get("revenue") and revenue:
        out["revenue_growth"] = revenue / prior_values["revenue"] - 1.0
    rpo = values.get("rpo")
    if prior_values and prior_values.get("rpo") and rpo is not None:
        out["rpo_growth"] = rpo / prior_values["rpo"] - 1.0
    return out


def _derive_metrics(period_values: dict[str, dict], current: str | None, prior: str | None, actuals: dict) -> tuple[dict, dict]:
    """Compute current metrics and per-period derived series (deterministic, evidence-only)."""
    tax_fallback = to_float(actuals.get("cash_tax_rate"))
    if tax_fallback is not None and not 0.0 <= tax_fallback <= 0.6:
        tax_fallback = None
    zero_sti = _claim_verified_zero(actuals, "short_term_investments")
    periods = sorted(period_values)
    series: dict[str, list[tuple[str, float]]] = {}
    previous = None
    for period in periods:
        derived = _period_metrics(period_values[period], previous, tax_fallback=tax_fallback, zero_short_term_investments=zero_sti and period == current)
        for metric in _DERIVED_SERIES:
            if derived.get(metric) is not None:
                series.setdefault(metric, []).append((period, derived[metric]))
        previous = period_values[period]

    metrics: dict[str, float] = {}
    for metric in _DERIVED_SERIES:
        points = series.get(metric) or []
        if points:
            metrics[metric] = points[-1][1]
    for prior_metric, source_metric in (("prior_gross_margin", "gross_margin"), ("prior_operating_margin", "operating_margin"), ("prior_cash_conversion_cycle", "cash_conversion_cycle")):
        points = series.get(source_metric) or []
        if len(points) >= 2:
            metrics[prior_metric] = points[-2][1]
    if prior and period_values.get(prior, {}).get("revenue") and period_values.get(current or "", {}).get("revenue"):
        metrics["revenue_growth"] = period_values[current]["revenue"] / period_values[prior]["revenue"] - 1.0
    return metrics, series


# --------------------------------------------------------------------------------------
# capital / business / peers / dependencies / conditions
# --------------------------------------------------------------------------------------


def _consistent_share_series(series: list) -> list:
    """Drop out-of-scale share-count points (mixed units across periods) using the median."""
    points = [(p, v) for p, v in (series or []) if v is not None and v > 0]
    if len(points) < 3:
        return points
    values = sorted(v for _, v in points)
    median = values[len(values) // 2]
    return [(p, v) for p, v in points if median / 3.0 <= v <= median * 3.0]


def _derive_capital(facts: dict, prior_facts: dict, history: dict, explicit_acquisitions: list | None = None) -> dict:
    """Derive an honest, lightweight capital-allocation view from reported facts."""
    capital: dict = {}
    buybacks = facts.get("buybacks")
    dividends = facts.get("dividends_paid")
    if buybacks is not None:
        capital["buyback_spend"] = buybacks
    if dividends is not None:
        capital["dividends_paid"] = dividends

    # Prefer diluted shares (consistently scaled across periods); fall back to basic outstanding.
    share_series = _consistent_share_series(history.get("diluted_shares") or [])
    if len(share_series) < 2:
        share_series = _consistent_share_series(history.get("shares_outstanding") or [])
    if len(share_series) >= 2 and share_series[0][1]:
        first_period, first_value = share_series[0]
        last_period, last_value = share_series[-1]
        if first_value:
            reduction = 1.0 - last_value / first_value
            # Guard against residual scale/unit glitches: a >5x swing in share count is a data
            # error, not economics; report it as unmeasured rather than a spurious flag.
            if abs(reduction) <= 0.9:
                capital["net_share_reduction"] = reduction
                capital["net_share_reduction_basis"] = "share-count change over the full available window (positive = net reduction)"
                capital["share_count_window"] = {"first_period": first_period, "last_period": last_period}
            else:
                capital["net_share_reduction_uncertain"] = True

    diluted = _consistent_share_series(history.get("diluted_shares") or [])
    if len(diluted) >= 2 and diluted[0][1]:
        growth = diluted[-1][1] / diluted[0][1] - 1.0
        if 0.0 <= growth <= 1.0:
            capital["sbc_dilution"] = growth
            capital["sbc_dilution_basis"] = "net diluted-share-count growth (upper bound; not isolated SBC issuance)"

    if facts.get("total_debt") is not None and prior_facts.get("total_debt") is not None:
        capital["debt_increase_same_period"] = facts["total_debt"] - prior_facts["total_debt"]

    acquisitions = explicit_acquisitions if explicit_acquisitions is not None else facts.get("acquisitions")
    if isinstance(acquisitions, list):
        capital["acquisitions"] = acquisitions
        capital["acquisitions_covered"] = True
    elif acquisitions is not None:
        capital["acquisition_spend"] = acquisitions
        capital["acquisitions_covered"] = False
    else:
        capital["acquisitions_covered"] = False

    capital["buybacks_covered"] = buybacks is not None
    capital["dividends_covered"] = dividends is not None
    capital["shares_covered"] = len(share_series) >= 2
    capital["source"] = "derived from reported financial-statement facts"
    return capital


def _explicit_acquisitions(inputs: dict) -> list | None:
    """Return an explicitly reported acquisition list, if the package carries one."""
    entry = (inputs.get("facts") or {}).get("acquisitions")
    if isinstance(entry, list):
        return entry
    if isinstance(entry, dict) and isinstance(entry.get("value"), list):
        return entry["value"]
    actual = (inputs.get("actuals") or {}).get("acquisitions")
    return actual if isinstance(actual, list) else None


def _segments_from_research(research: dict) -> list[dict]:
    claims = ((research.get("business_model") or {}).get("segments_and_moat_claims") or [])[:12]
    segments = []
    for claim in claims:
        if isinstance(claim, dict):
            segments.append({"statement": claim.get("statement"), "evidence_ids": list(claim.get("evidence_ids") or []), "category": claim.get("category")})
        elif isinstance(claim, str):
            segments.append({"statement": claim, "evidence_ids": [], "category": None})
    return segments


def _peer_stats(analysis: dict, metrics: dict, facts: dict, market_value_equity_m: float | None) -> dict:
    """Peer distribution statistics used by rules via ``ctx.peer_pct``."""
    rows = [row for row in ((analysis.get("peers") or {}).get("peer_metrics") or {}).values() if isinstance(row, dict) and row.get("included")]
    if len(rows) < 3:
        return {}
    subject: dict[str, float | None] = {
        "operating_margin": metrics.get("operating_margin"),
        "ebitda_margin": safe_divide(metrics.get("ebitda"), facts.get("revenue")),
        "revenue_cagr": to_float(((analysis.get("financial_package") or {}).get("financial_data_quality") or {}).get("history_cagr")),
        "capex_pct_revenue": safe_divide(facts.get("capex"), facts.get("revenue")),
        "debt_to_equity": safe_divide(facts.get("total_debt"), facts.get("stockholder_equity")),
        "net_debt_to_ebitda": metrics.get("net_debt_over_ebitda"),
    }
    if market_value_equity_m is not None and metrics.get("net_debt") is not None:
        enterprise_value = market_value_equity_m + metrics["net_debt"]
        subject["ev_ebitda"] = safe_divide(enterprise_value, metrics.get("ebitda"))
        subject["ev_ebit"] = safe_divide(enterprise_value, facts.get("operating_income"))
        subject["pe"] = safe_divide(market_value_equity_m, facts.get("net_income"))
    fields = {
        "operating_margin": "operating_margin",
        "ebitda_margin": "ebitda_margin",
        "revenue_cagr": "revenue_cagr",
        "capex_pct_revenue": "capex_pct_revenue",
        "debt_to_equity": "debt_to_equity",
        "net_debt_to_ebitda": "net_debt_to_ebitda",
        "ev_ebitda": "ev_ebitda",
        "ev_ebit": "ev_ebit",
        "pe": "pe",
    }
    peers: dict[str, dict] = {"_meta": {"count": len(rows), "source": "M4 peer discovery"}}
    for metric, field in fields.items():
        values = sorted(float(row[field]) for row in rows if to_float(row.get(field)) is not None)
        if len(values) < 3:
            continue
        stat = {
            "count": len(values),
            "median": statistics.median(values),
            "mean": statistics.fmean(values),
            "min": values[0],
            "max": values[-1],
            "p25": linear_percentile(values, 0.25),
            "p75": linear_percentile(values, 0.75),
        }
        value = subject.get(metric)
        if value is not None:
            stat["subject_value"] = value
            stat["percentile"] = sum(1 for peer_value in values if peer_value < value) / len(values)
        peers[metric] = stat
    return peers


def _dependencies_summary(analysis: dict) -> dict:
    dependency_summary = analysis.get("dependency_summary") or {}
    dependencies = analysis.get("dependencies") or {}
    edges = dependencies.get("edges") or []
    compact_edges = [
        {
            "edge_id": edge.get("edge_id"),
            "cause_id": edge.get("cause_id"),
            "effect_id": edge.get("effect_id"),
            "financial_line": edge.get("financial_line"),
            "direction": edge.get("direction"),
            "status": edge.get("status"),
            "materiality": edge.get("materiality"),
            "confidence": edge.get("confidence"),
        }
        for edge in edges[:20]
        if isinstance(edge, dict)
    ]
    drivers = [{"factor_id": row.get("factor_id"), "name": row.get("name"), "unit": row.get("unit")} for row in (dependencies.get("material_driver_candidates") or [])[:12] if isinstance(row, dict)]
    summary = {
        key: dependency_summary.get(key)
        for key in (
            "accepted_edges",
            "quantitative_edges",
            "qualitative_edges",
            "compiled_active_dependencies",
            "dependencies_affecting_financial_statements",
            "dependencies_affecting_valuation",
        )
        if dependency_summary.get(key) is not None
    }
    summary["material_driver_candidates"] = drivers
    summary["edges"] = compact_edges
    summary["source"] = "M5 dependency research"
    return summary if any(summary.get(key) for key in ("edges", "material_driver_candidates", "accepted_edges")) else {}


def _conditions_summary(analysis: dict) -> dict:
    conditions = analysis.get("conditions_context") or {}
    structured = conditions.get("structured_inputs") or {}
    cycle = (((analysis.get("research") or {}).get("sector_and_cycle") or {}).get("shared_conditions") or {}).get("operating_cycle_view") or {}
    summary = {
        "as_of": _iso(conditions.get("as_of") or structured.get("as_of")),
        "risk_bands": structured.get("risk_bands"),
        "condition_ids": structured.get("condition_ids"),
        "operating_cycle": cycle.get("classification"),
        "source": "M3 shared conditions",
    }
    return {key: value for key, value in summary.items() if value is not None} if summary.get("risk_bands") or summary.get("condition_ids") or summary.get("operating_cycle") else {}


def _quarterly_info(analysis: dict, package: dict) -> dict:
    quality = package.get("financial_data_quality") or analysis.get("financial_data_quality") or {}
    interim = quality.get("interim_reconciliation") or {}
    available = bool(interim.get("available"))
    source_periods = int(to_float(interim.get("quarter_count")) or 0)
    loaded_periods = 0
    if available:
        loaded_periods = 1 if interim.get("latest_quarter") else 0
        if source_periods <= 0:
            source_periods = loaded_periods
    return {
        "available": available,
        "periods": source_periods,
        "loaded_periods": loaded_periods,
        "latest_quarter": interim.get("latest_quarter"),
        "ttm": interim.get("ttm"),
        "reason": interim.get("reason"),
        "source": interim.get("source") or "M2 interim reconciliation",
    }


# --------------------------------------------------------------------------------------
# evidence
# --------------------------------------------------------------------------------------


def _evidence_id(ticker: str, metric: str) -> str:
    return f"FACT_{ticker}_{metric.upper()}"


def _derived_evidence_id(ticker: str, metric: str) -> str:
    return f"DERIVED_{ticker}_{metric.upper()}"


def _compact_evidence(record: dict) -> dict:
    compact = {
        "evidence_id": record.get("evidence_id"),
        "source_url": record.get("source_url"),
        "locator": record.get("locator"),
        "quote": record.get("quote") or record.get("text"),
        "kind": record.get("kind") or "structured_fact",
        "published_at": record.get("published_at") or record.get("available_at") or record.get("filed"),
    }
    for key in ("filed", "form", "accession", "period_end"):
        if record.get(key) is not None:
            compact[key] = record[key]
    return compact


def _build_evidence(
    *,
    ticker: str,
    facts: dict,
    fact_meta: dict,
    period_values: dict,
    current: str | None,
    annual: dict,
    source_urls: dict,
    analysis_evidence: dict,
    unit: str,
) -> tuple[dict[str, str], dict[str, dict]]:
    """Create deterministic evidence references for facts and derived accounting identities."""
    evidence: dict[str, dict] = {}
    evidence_ids: dict[str, str] = {}
    companyfacts_url = sanitize_url(source_urls.get("companyfacts"))
    filing_url = sanitize_url(annual.get("source_url"))
    default_url = companyfacts_url or filing_url
    published_default = _iso(annual.get("available_at") or annual.get("filing_date") or annual.get("filed"))

    for metric, value in facts.items():
        if metric in _CANONICAL_ALIASES:
            continue
        if metric in ("working_capital", "total_liabilities") and metric not in fact_meta:
            continue  # derived identity, emitted with a DERIVED_* id below
        meta = fact_meta.get(metric) or {}
        source_metric = meta.get("source_metric") or metric
        evidence_id = _evidence_id(ticker, source_metric)
        evidence_ids[metric] = evidence_id
        if evidence_id in evidence:
            continue
        existing = analysis_evidence.get(evidence_id)
        if existing:
            evidence[evidence_id] = _compact_evidence(existing)
            continue
        period = meta.get("period_end") or current
        published = _iso(meta.get("filed")) or published_default
        metric_unit = "millions of shares" if metric in ("shares_outstanding", "diluted_shares") else unit
        quote = f"{ticker} {source_metric} = {value:,.3f} {metric_unit} at {period}; source {meta.get('original_tag') or source_metric}."
        locator_prefix = "actuals" if meta.get("source") == "company_inputs.actuals" else "companyfacts"
        evidence[evidence_id] = {
            "evidence_id": evidence_id,
            "source_url": default_url,
            "locator": f"{locator_prefix}:{source_metric}@{period}",
            "quote": quote,
            "kind": "sec_company_fact" if meta.get("source") != "company_inputs.actuals" else "derived_fact",
            "published_at": published,
            "filed": meta.get("filed"),
            "form": meta.get("form"),
            "accession": meta.get("accession"),
            "period_end": period,
        }

    for alias, source in _CANONICAL_ALIASES.items():
        if source in evidence_ids:
            evidence_ids[alias] = evidence_ids[source]

    for metric, formula in (
        ("working_capital", "current_assets - current_liabilities"),
        ("total_liabilities", "total_assets - stockholder_equity"),
    ):
        if facts.get(metric) is None or metric in fact_meta:
            continue
        evidence_id = _derived_evidence_id(ticker, metric)
        evidence_ids[metric] = evidence_id
        evidence[evidence_id] = {
            "evidence_id": evidence_id,
            "source_url": default_url,
            "locator": f"derived:{formula}",
            "quote": f"{ticker} {metric} = {facts[metric]:,.3f} {unit} at {current} (derived as {formula}).",
            "kind": "derived_fact",
            "published_at": published_default,
            "period_end": current,
        }

    for period in sorted(period_values):
        values = period_values[period]
        if values.get("revenue") is None and values.get("total_assets") is None:
            continue
        evidence_id = f"FACT_{ticker}_HISTORY_{period.replace('-', '')}"
        existing = analysis_evidence.get(evidence_id)
        if existing:
            evidence[evidence_id] = _compact_evidence(existing)
            continue
        highlights = ", ".join(f"{key}={values[key]:,.3f}" for key in ("revenue", "net_income", "operating_cash_flow", "total_assets", "total_debt") if values.get(key) is not None)
        evidence[evidence_id] = {
            "evidence_id": evidence_id,
            "source_url": default_url,
            "locator": f"companyfacts:annual_period@{period}",
            "quote": f"{ticker} annual period {period}: {highlights} ({unit}).",
            "kind": "sec_company_fact_history",
            "published_at": published_default,
            "period_end": period,
        }
    return evidence_ids, evidence


def sanitize_url(url) -> str | None:
    """Drop credential-like query parameters from a source URL (defensive provenance hygiene)."""
    if not url:
        return None
    text = str(url)
    for marker in ("api_key=", "apikey=", "token="):
        if marker in text:
            head, _, tail = text.partition("?")
            params = [param for param in tail.split("&") if not param.lower().startswith(marker)]
            return head + ("?" + "&".join(params) if params else "")
    return text


def _merge_segment_evidence(evidence: dict, segments: list[dict], analysis_evidence: dict) -> None:
    for segment in segments:
        for evidence_id in segment.get("evidence_ids") or []:
            if evidence_id not in evidence and evidence_id in analysis_evidence:
                evidence[evidence_id] = _compact_evidence(analysis_evidence[evidence_id])


# --------------------------------------------------------------------------------------
# main builder
# --------------------------------------------------------------------------------------


def build_payload_from_analysis(
    analysis: dict,
    *,
    governance: dict | None = None,
    guidance: dict | None = None,
    capital: dict | None = None,
    industry: str | None = None,
    as_of: str | datetime | None = None,
    timeframe: dict | None = None,
) -> dict:
    """Build a normalized red-flag payload from an ``analyze_ticker`` result.

    ``governance``, ``guidance`` and ``capital`` are the blocks produced by their owning
    agents and are passed through unchanged. ``industry`` is a normalized industry tag; when
    absent an opportunistic ``redflags.industry.classify_industry`` call is attempted and the
    payload records ``extra.industry_unresolved`` instead of guessing.
    """
    analysis = analysis or {}
    package = analysis.get("financial_package") or {}
    inputs = package.get("company_inputs") or {}
    market = analysis.get("market") or {}
    identity = analysis.get("identity") or {}
    research = analysis.get("research") or {}
    quality = package.get("financial_data_quality") or analysis.get("financial_data_quality") or {}
    annual = inputs.get("annual_filing") or quality.get("annual_filing") or {}

    ticker = str(analysis.get("ticker") or inputs.get("ticker") or identity.get("ticker") or inputs.get("company_id") or "UNKNOWN").upper()
    # Subject identity used to attribute guidance evidence. The canonical financial-package id is
    # the ticker slug that evidence records carry; identity/company_id are fallbacks.
    subject_id = str(inputs.get("company_id") or identity.get("company_id") or (ticker.lower() if ticker != "UNKNOWN" else "")).strip().lower() or None
    reporting_currency = str(package.get("reporting_currency") or inputs.get("reporting_currency") or quality.get("reporting_currency") or market.get("currency") or "USD").upper()
    unit = str(inputs.get("unit") or f"{reporting_currency}_m")
    as_of_value = _iso(as_of) if as_of is not None else _iso(analysis.get("as_of"))

    financials = _normalise_financials(inputs, annual)
    facts: dict = financials["facts"]
    prior_facts: dict = financials["prior_facts"]
    history: dict = financials["history"]
    period_values: dict = financials["period_values"]
    fact_meta: dict = financials["fact_meta"]
    actuals: dict = financials["actuals"]
    current: str | None = financials["current"]
    prior: str | None = financials["prior"]
    period_end = _period_key(annual.get("report_date")) or current

    metrics, derived_series = _derive_metrics(period_values, current, prior, actuals)
    for metric, points in derived_series.items():
        if points:
            history[metric] = points

    analysis_evidence = {record.get("evidence_id"): record for record in (analysis.get("evidence") or []) if isinstance(record, dict) and record.get("evidence_id")}
    source_urls = inputs.get("source_urls") or {}
    evidence_ids, evidence = _build_evidence(
        ticker=ticker,
        facts=facts,
        fact_meta=fact_meta,
        period_values=period_values,
        current=current,
        annual=annual,
        source_urls=source_urls,
        analysis_evidence=analysis_evidence,
        unit=unit,
    )
    facts["_evidence_ids"] = evidence_ids
    for alias, source in _CANONICAL_ALIASES.items():
        if facts.get(source) is not None and facts.get(alias) is None:
            facts[alias] = facts[source]
        if prior_facts.get(source) is not None and prior_facts.get(alias) is None:
            prior_facts[alias] = prior_facts[source]
        if source in evidence_ids:
            evidence_ids[alias] = evidence_ids[source]

    cost_of_capital = analysis.get("cost_of_capital") or {}
    wacc = to_float(cost_of_capital.get("wacc"))
    if wacc is not None:
        metrics["wacc"] = wacc
    auditor = (governance or {}).get("auditor") or {}
    if auditor.get("changed_recently") is not None:
        metrics["auditor_changed_recently"] = bool(auditor["changed_recently"])

    market_value_equity_m, mve_note = _market_value_equity(analysis, package, market)
    all_evidence = dict(evidence)
    segments = _segments_from_research(research)
    _merge_segment_evidence(all_evidence, segments, analysis_evidence)
    # WP-D1: guidance acquired outside the main evidence list is merged once here so the
    # guidance commitments and the payload evidence cite the same records.
    for record in _guidance_disclosure_records(analysis):
        record_id = record.get("evidence_id")
        if record_id and record_id not in analysis_evidence:
            analysis_evidence[record_id] = record
    if guidance is None:
        guidance_block, guidance_limitations = _default_guidance(analysis, as_of_value, subject_id)
    else:
        guidance_block, guidance_limitations = guidance, []
    block = guidance_block or {}
    guidance_evidence_ids = set(block.get("evidence_ids") or [])
    for commitment in block.get("commitments") or []:
        if not isinstance(commitment, dict):
            continue
        guidance_evidence_ids.update(str(item) for item in (commitment.get("source_evidence_ids") or []) if item)
        for item in commitment.get("evidence") or []:
            if isinstance(item, dict) and item.get("evidence_id"):
                guidance_evidence_ids.add(str(item["evidence_id"]))
    for evidence_id in sorted(guidance_evidence_ids):
        if evidence_id not in all_evidence and evidence_id in analysis_evidence:
            all_evidence[evidence_id] = _compact_evidence(analysis_evidence[evidence_id])

    resolved_industry, classification = _resolve_industry(industry, analysis, market, identity)
    industry_unsupported = bool((classification or {}).get("unsupported"))
    business = _business_scopes(resolved_industry, metrics, facts, prior_facts)
    _apply_equibles_business_scopes(business, analysis)
    peers = _peer_stats(analysis, metrics, facts, market_value_equity_m)
    quarterly = _quarterly_info(analysis, package)
    annual_years = len({period for period, values in period_values.items() if values.get("revenue") is not None or values.get("total_assets") is not None})
    timeframe_block = history_timeframe(annual_years, quarterly["loaded_periods"])
    timeframe_block["quarterly"]["source_periods"] = quarterly["periods"]
    timeframe_block["quarterly_available"] = quarterly["available"]
    if timeframe:
        timeframe_block.update(timeframe)

    derived_capital = capital if capital is not None else _derive_capital(facts, prior_facts, history, _explicit_acquisitions(inputs))
    governance_block = governance or {}
    restatements = list(governance_block.get("restatements") or []) if isinstance(governance_block, dict) else []
    filings = _governance_filings(annual, annual_years, quarterly["loaded_periods"])

    limitations = _build_limitations(
        analysis=analysis,
        quality=quality,
        timeframe=timeframe_block,
        quarterly=quarterly,
        facts=facts,
        prior_facts=prior_facts,
        actuals=actuals,
        governance=governance,
        guidance=block,
        guidance_limitations=guidance_limitations,
        industry=resolved_industry,
        industry_unsupported=industry_unsupported,
        market_value_equity_note=mve_note,
        capital=derived_capital,
    )

    payload = {
        "issuer_id": ticker,
        "industry": resolved_industry,
        "segments": segments,
        "facts": facts,
        "prior_facts": prior_facts,
        "history": history,
        "metrics": metrics,
        "peers": peers,
        "governance": governance_block,
        "guidance": block,
        "capital": derived_capital,
        "dependencies": _dependencies_summary(analysis),
        "conditions": _conditions_summary(analysis),
        "business": business,
        "evidence": all_evidence,
        "as_of": as_of_value,
        "period_end": period_end,
        "extra": {
            "provenance": _provenance(
                ticker=ticker,
                inputs=inputs,
                package=package,
                quality=quality,
                annual=annual,
                market=market,
                identity=identity,
                fact_meta=fact_meta,
                history_meta=financials["history_meta"],
                source_urls=source_urls,
                reporting_currency=reporting_currency,
                unit=unit,
                analysis_as_of=as_of_value,
                restatements=restatements,
                quarterly=quarterly,
            ),
            "limitations": limitations,
            "governance_filings": filings,
            "filings_complete": False,
            "restatements": restatements,
            "aliases": dict(_CANONICAL_ALIASES),
            "market_value_equity": market_value_equity_m,
            "altman_variant": _altman_variant(resolved_industry),
            "timeframe": timeframe_block,
            "quarterly": quarterly,
            "industry_unresolved": resolved_industry is None or industry_unsupported,
            "industry_classification": classification,
            "additional_facts": _additional_facts(actuals),
            "metrics_method": {
                "invested_capital": (
                    "total_debt + equity - cash - short-term investments; average of current and prior where both exist (falls back to assets - cash - investments if debt is not reported)"
                ),
                "roic": "operating_income * (1 - effective tax rate) / average invested capital",
                "net_debt": "total_debt - cash - short-term investments (only when all three are reported or short-term investments are verified zero)",
                "ebitda": "operating_income + depreciation & amortisation",
                "free_cash_flow": "operating_cash_flow - capex",
                "sbc_dilution": "net diluted-share-count growth over the available window (upper bound, not isolated SBC issuance)",
            },
            "analysis_available": bool(inputs),
        },
    }
    return payload


def _market_value_equity(analysis: dict, package: dict, market: dict) -> tuple[float | None, str | None]:
    market_cap = to_float(market.get("market_cap"))
    if market_cap is None:
        return None, None
    price_currency = str(market.get("price_currency") or market.get("currency") or "").upper()
    reporting_currency = str(package.get("reporting_currency") or (analysis.get("financial_package") or {}).get("reporting_currency") or market.get("currency") or "").upper()
    fx = package.get("fx_translation") or (package.get("financial_data_quality") or {}).get("fx_translation") or {}
    rate = to_float(fx.get("reporting_per_valuation"))
    if price_currency and reporting_currency and price_currency == reporting_currency:
        return market_cap / 1_000_000.0, None
    if rate is not None:
        return market_cap * rate / 1_000_000.0, None
    return None, "market value of equity could not be converted to the reporting currency; Altman X4 uses book equity or is refused"


def _altman_variant(industry: str | None) -> str:
    if (industry or "").strip().lower() in {"software", "retail", "pharma", "other"}:
        return "non_manufacturer_emerging"
    return "public_manufacturing"


def _apply_equibles_business_scopes(scopes: dict, analysis: dict) -> None:
    """Populate existing business scopes from sourced Equibles disclosure facts (no new score).

    Only a revenue-basis top-customer share with an explicit disclosed percentage is used; receivable
    concentration or missing disclosure remains unknown.
    """
    equibles = analysis.get("equibles") if isinstance(analysis, dict) else None
    if not isinstance(equibles, dict) or not isinstance(scopes, dict):
        return
    risk = equibles.get("risk") if isinstance(equibles.get("risk"), dict) else {}
    customer = risk.get("customer_concentration") if isinstance(risk.get("customer_concentration"), dict) else {}
    headline = customer.get("headline") if isinstance(customer.get("headline"), dict) else None
    percent = headline.get("percent") if isinstance(headline, dict) else None
    basis = str(headline.get("basis") or "").lower() if isinstance(headline, dict) else ""
    if scopes.get("top_customer_share") is None and isinstance(percent, (int, float)) and basis == "revenue":
        scopes["top_customer_share"] = round(float(percent) / 100.0, 6)
        scopes["top_customer_share_source"] = "Equibles customer-concentration disclosure"
        scopes["top_customer_share_period"] = headline.get("period")
        scopes["top_customer_share_form"] = customer.get("form")
        scopes["top_customer_share_filed"] = customer.get("filed_date")


def _business_scopes(industry: str | None, metrics: dict, facts: dict, prior_facts: dict) -> dict:
    """Build red-flag ``business`` scopes from sourced, reconciled metrics only.

    Only scopes whose inputs are genuinely observable from statements/research are
    produced; everything else is left absent so the corresponding rule returns
    UNKNOWN rather than inventing a value. Narrative/AI text is never inserted.
    """
    scopes: dict = {}
    tag = str(industry or "").lower()
    m = metrics or {}
    f = facts or {}
    if tag in {"software", "software-as-a-service"}:
        software = {}
        if m.get("revenue_growth") is not None:
            software["revenue_growth"] = m["revenue_growth"]
        if m.get("rpo_growth") is not None:
            software["rpo_growth"] = m["rpo_growth"]
        if software:
            scopes["software"] = software
    if tag == "luxury":
        luxury = {}
        if m.get("gross_margin") is not None:
            luxury["gross_margin"] = m["gross_margin"]
        if m.get("prior_gross_margin") is not None:
            luxury["prior_gross_margin"] = m["prior_gross_margin"]
        if luxury:
            scopes["luxury"] = luxury
    if tag in {"reit", "real estate"}:
        reit_debt = {}
        if m.get("net_debt_over_ebitda") is not None:
            reit_debt["net_debt_over_ebitda"] = m["net_debt_over_ebitda"]
        if m.get("interest_coverage") is not None:
            reit_debt["interest_coverage"] = m["interest_coverage"]
        if reit_debt:
            scopes["reit_debt"] = reit_debt
    # Complement with specialized scopes sourced from facts (reit_affo, bank_capital,
    # software NRR) via the shared classification helper; sourced values only.
    try:  # classification is optional to keep this module import-light
        from ..analysis.classification import business_scopes_from_facts  # pylint: disable=import-outside-toplevel

        for scope_name, scope_value in business_scopes_from_facts(tag, {**f, **(m or {}), "industry": tag}).items():
            scopes.setdefault(scope_name, scope_value)
    except Exception:  # pragma: no cover - defensive; classification import must not break red flags
        pass
    return scopes


def _resolve_industry(explicit: str | None, analysis: dict, market: dict, identity: dict) -> tuple[str | None, dict | None]:
    if explicit:
        tag = explicit.strip().lower()
        return (tag or None), {"industry": tag, "source": "explicit_parameter"}
    try:  # industry.py is owned by the industry agent and may not exist yet.
        from .industry import classify_industry  # pylint: disable=import-outside-toplevel,import-error
    except Exception:
        return None, None
    source = {
        "ticker": analysis.get("ticker") or identity.get("ticker"),
        "name": identity.get("name") or market.get("company_name"),
        "sic": identity.get("sic") or market.get("sic"),
        "sicDescription": market.get("sicDescription") or market.get("sic_description"),
        "industry": market.get("industry"),
        "sector": market.get("sector"),
        "archetype": (analysis.get("profile") or {}).get("archetype"),
        # Exposure tags and long marketing descriptions produce false keyword hits (e.g. an
        # "banking" exposure tag classifying a hardware company as a bank), so they are not
        # passed as classification signals.
    }
    try:
        result = classify_industry(source)
    except Exception:
        return None, None
    if not isinstance(result, dict):
        return None, None
    tag = str(result.get("industry") or "").strip().lower() or None
    return tag, result


def _governance_filings(annual: dict, annual_years: int, quarterly_periods: int) -> dict:
    retrieved = bool(annual.get("accession") or annual.get("form"))
    return {
        "annual_reports_retrieved": retrieved,
        "proxy_retrieved": False,
        "insider_forms_retrieved": False,
        "internal_control_retrieved": False,
        "enforcement_retrieved": False,
        "annual_periods": annual_years,
        "quarterly_periods": quarterly_periods,
        "source": "company analysis financial package (SEC annual filing)" if retrieved else "unavailable",
    }


def _additional_facts(actuals: dict) -> dict:
    out = {}
    for key in _ADDITIONAL_FACTS:
        value = to_float(actuals.get(key))
        if value is not None:
            out[key] = value
    return out


def _provenance(
    *,
    ticker: str,
    inputs: dict,
    package: dict,
    quality: dict,
    annual: dict,
    market: dict,
    identity: dict,
    fact_meta: dict,
    history_meta: dict,
    source_urls: dict,
    reporting_currency: str,
    unit: str,
    analysis_as_of: str | None,
    restatements: list,
    quarterly: dict,
) -> dict:
    fact_provenance = {
        metric: {key: meta.get(key) for key in ("source_metric", "period_end", "filed", "form", "accession", "original_tag", "source") if meta.get(key) is not None}
        for metric, meta in fact_meta.items()
    }
    history_sources: dict[str, dict] = {}
    for (period, metric), meta in history_meta.items():
        history_sources.setdefault(metric, {})[period] = {key: meta.get(key) for key in ("source_metric", "original_tag", "filed") if meta.get(key) is not None}
    alternative = quality.get("alternative_sources") or {}
    return {
        "ticker": ticker,
        "entity_name": identity.get("name") or market.get("company_name"),
        "cik": identity.get("cik") or inputs.get("cik"),
        "reporting_currency": reporting_currency,
        "valuation_currency": market.get("price_currency") or market.get("currency"),
        "unit": unit,
        "share_unit": "millions of shares",
        "accounting_standard": (inputs.get("actuals") or {}).get("reporting_standard"),
        "fx_translation": package.get("fx_translation") or quality.get("fx_translation"),
        "ads_ratio": package.get("ads_ratio"),
        "anchor_basis": quality.get("anchor_basis"),
        "annual_report_date": quality.get("annual_report_date"),
        "claim_statuses": (inputs.get("actuals") or {}).get("claim_statuses"),
        "alternative_sources": {"fmp_available": alternative.get("fmp_available"), "fallback_fields": alternative.get("fallback_fields")} if alternative else None,
        "annual_filing": {key: annual.get(key) for key in ("form", "filing_date", "report_date", "accession", "primary_document", "source_url") if annual.get(key) is not None},
        "fact_provenance": fact_provenance,
        "history_sources": history_sources,
        "restatements": restatements,
        "reconciliation": {
            "anchor_basis": quality.get("anchor_basis"),
            "interim_available": quarterly.get("available"),
            "interim_reason": quarterly.get("reason"),
        },
        "source_urls": source_urls,
        "retrieved_at": inputs.get("retrieved_at"),
        "analysis_as_of": analysis_as_of,
        "warnings": list(quality.get("warnings") or []),
        "notes": inputs.get("notes"),
    }


def _build_limitations(
    *,
    analysis: dict,
    quality: dict,
    timeframe: dict,
    quarterly: dict,
    facts: dict,
    prior_facts: dict,
    actuals: dict,
    governance: dict | None,
    guidance: dict,
    guidance_limitations: list,
    industry: str | None,
    industry_unsupported: bool,
    market_value_equity_note: str | None,
    capital: dict,
) -> list:
    limitations = list(analysis.get("limitations") or [])
    limitations.extend(quality.get("warnings") or [])
    limitations.extend(timeframe.get("limitations") or [])
    limitations.extend(guidance_limitations or [])
    if not quarterly.get("available"):
        reason = quarterly.get("reason") or "no interim/quarterly statements exposed by the analysis"
        limitations.append(f"quarterly/interim numeric statements unavailable ({reason}); annual and TTM anchors are used without fabricating a quarterly series.")
    elif quarterly.get("periods", 0) > quarterly.get("loaded_periods", 0):
        limitations.append(f"the analysis exposes {quarterly['periods']} quarterly period(s) but only the latest quarter/TTM anchors were loaded; quarterly trend diagnostics are limited.")
    if not facts:
        limitations.append("no financial-statement facts were available in the analysis package; accounting and capital diagnostics are unassessed.")
    missing_beneish = [key for key in ("cogs", "current_assets", "current_liabilities", "ppe", "depreciation", "sga") if facts.get(key) is None or (prior_facts and prior_facts.get(key) is None)]
    if missing_beneish:
        limitations.append("Beneish M-Score inputs are incomplete (" + ", ".join(missing_beneish) + "); the model is refused instead of approximated.")
    missing_altman = [key for key in ("working_capital", "retained_earnings", "total_liabilities", "ebit") if facts.get(key) is None]
    if missing_altman:
        limitations.append("Altman Z-Score inputs are incomplete (" + ", ".join(missing_altman) + "); the model is refused instead of approximated.")
    missing_cash_cycle = [key for key in ("cogs", "inventory", "payables") if facts.get(key) is None or (prior_facts and prior_facts.get(key) is None)]
    if missing_cash_cycle:
        limitations.append("cash-conversion-cycle inputs are incomplete (" + ", ".join(missing_cash_cycle) + "); DSO/DIO/DPO and the prior CCC are partial or unavailable.")
    if not governance:
        limitations.append("no governance block was supplied or retrieved; governance red flags are unknown, not clear.")
    if not (guidance or {}).get("commitments"):
        limitations.append("no management guidance commitments were supplied or parsed; the guidance ledger is not evaluated.")
    if industry is None:
        limitations.append("industry tag unresolved; industry-specific diagnostics and templates are not applied.")
    elif industry_unsupported:
        limitations.append("industry classified as 'other' with no matching template; industry-specific diagnostics are not applied.")
    if market_value_equity_note:
        limitations.append(market_value_equity_note)
    if not capital.get("acquisitions_covered"):
        limitations.append("acquisition history and subsequent impairment evidence are unavailable; acquisition-value-destruction is unknown.")
    debt_fact = to_float(facts.get("total_debt"))
    debt_actual = to_float(actuals.get("total_debt"))
    if debt_fact is not None and debt_actual is not None and abs(debt_actual - debt_fact) > max(1.0, 0.01 * abs(debt_fact)):
        limitations.append(
            f"canonical total_debt uses the reported debt fact ({debt_fact:,.3f}) while valuation actuals combine short-term borrowings "
            f"({debt_actual:,.3f}); debt ratios use the consistently reported fact basis."
        )
    return _dedupe(limitations)


def _guidance_disclosure_records(analysis: dict) -> list[dict]:
    """Explicitly acquired guidance records carried on an analysis payload, if any.

    WP-D1 acquisition (``acquire_guidance_evidence``) returns evidence-shaped records and
    ledger-input disclosures. An orchestrator may attach either as ``guidance_evidence``
    or ``guidance_disclosures``; both are consumed here through the single
    ``build_ledger_inputs`` extraction path (never a second extractor).
    """
    records: list[dict] = []
    for key in ("guidance_evidence", "guidance_disclosures"):
        value = analysis.get(key)
        if isinstance(value, list):
            records.extend(item for item in value if isinstance(item, dict) and (item.get("text") or item.get("quote")))
    return records


def _default_guidance(analysis: dict, as_of_value: str | None, subject_id: str | None) -> tuple[dict, list]:
    try:
        from .ledger import evaluate_commitments  # pylint: disable=import-outside-toplevel
        from .promise_ledger import build_ledger_inputs, disclosures_from_records  # pylint: disable=import-outside-toplevel
    except Exception:
        return {"commitments": [], "sources": []}, []
    try:
        disclosures = _guidance_disclosure_records(analysis)
        if disclosures:
            # Evidence-shaped records are adapted to ledger disclosures once, here;
            # disclosure-shaped records are passed through unchanged.
            adapted = disclosures_from_records(disclosures) if any("published" not in item for item in disclosures) else disclosures
            built = build_ledger_inputs(analysis, as_of=as_of_value or "", disclosures=adapted, subject_id=subject_id)
        else:
            built = build_ledger_inputs(analysis, as_of=as_of_value or "", subject_id=subject_id)
    except Exception:
        return {"commitments": [], "sources": []}, []
    commitments = list(built.get("commitments") or [])
    evidence_ids = sorted({str(ev.get("evidence_id")) for commitment in commitments for ev in (commitment.get("evidence") or []) if isinstance(ev, dict) and ev.get("evidence_id")})
    counts = (evaluate_commitments(commitments).get("counts") or {}) if commitments else {}
    eligible = int(counts.get("total") or 0)
    evaluated = int(counts.get("evaluated") or 0)
    hits = int(counts.get("hits") or 0)
    block = {
        "commitments": commitments,
        "sources": built.get("sources") or [],
        "eligible_count": eligible,
        "evaluated_count": evaluated,
        "historical_accuracy": {"eligible": eligible, "evaluated": evaluated, "hits": hits, "misses": max(0, evaluated - hits), "minimum_evaluated_for_credibility": 3},
    }
    if evidence_ids:
        block["evidence_ids"] = evidence_ids
    return block, list(built.get("limitations") or [])


# --------------------------------------------------------------------------------------
# financial-package entry point
# --------------------------------------------------------------------------------------


def build_payload_from_financial_package(
    financial_package: dict,
    *,
    market: dict | None = None,
    governance: dict | None = None,
    guidance: dict | None = None,
    capital: dict | None = None,
    industry: str | None = None,
    as_of: str | datetime | None = None,
    timeframe: dict | None = None,
    ticker: str | None = None,
) -> dict:
    """Lighter path: build the payload from an M2 ``financial_package`` alone.

    Valuation, research and conditions sections are left empty; the payload is otherwise
    identical to :func:`build_payload_from_analysis`, so coverage stays honest about what was
    not supplied.
    """
    package = financial_package or {}
    inputs = package.get("company_inputs") or {}
    resolved_ticker = str(ticker or inputs.get("ticker") or inputs.get("company_id") or "UNKNOWN").upper()
    analysis = {
        "ticker": resolved_ticker,
        "as_of": _iso(as_of),
        "financial_package": package,
        "market": market or {},
        "identity": {"company_id": inputs.get("company_id"), "ticker": resolved_ticker},
        "research": {},
        "cost_of_capital": {},
    }
    return build_payload_from_analysis(analysis, governance=governance, guidance=guidance, capital=capital, industry=industry, as_of=as_of, timeframe=timeframe)


# --------------------------------------------------------------------------------------
# acquisition / cache / CLI glue
# --------------------------------------------------------------------------------------


def _cache_dir(cache_dir: str | Path | None, ticker: str) -> Path:
    path = Path(cache_dir) if cache_dir else DEFAULT_ANALYSIS_CACHE / ticker.lower()
    path.mkdir(parents=True, exist_ok=True)
    return path


def _cached_analysis(cache_dir: Path, ticker: str) -> tuple[dict | None, Path | None]:
    candidates = [cache_dir / "analysis.json", cache_dir / f"{ticker.lower()}_analysis.json", DEFAULT_REPORTS_CACHE / f"{ticker.lower()}.json"]
    for path in candidates:
        if not path.is_file():
            continue
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(document, dict) or ("financial_package" not in document and "company_inputs" not in document):
            continue
        cached_ticker = str(document.get("ticker") or ((document.get("financial_package") or {}).get("company_inputs") or {}).get("ticker") or "").upper()
        if cached_ticker and cached_ticker != ticker.upper():
            continue
        return document, path
    return None, None


def _write_analysis_snapshot(cache_dir: Path, analysis: dict | None) -> None:
    if not analysis:
        return
    with contextlib.suppress(OSError):
        (cache_dir / "analysis.json").write_text(json.dumps(analysis, default=str), encoding="utf-8")


def _apply_governance_block(payload: dict, block: dict | None) -> None:
    if not isinstance(block, dict) or not block:
        return
    governance = block.get("governance")
    if isinstance(governance, dict):
        payload["governance"] = governance
        if governance.get("restatements") is not None:
            payload["extra"]["restatements"] = list(governance.get("restatements") or [])
        changed = (governance.get("auditor") or {}).get("changed_recently")
        if changed is not None:
            payload["metrics"]["auditor_changed_recently"] = bool(changed)
    filings = block.get("filings")
    if isinstance(filings, dict):
        merged = dict(payload["extra"].get("governance_filings") or {})
        merged.update(filings)
        payload["extra"]["governance_filings"] = merged
        timeframe = payload["extra"].get("timeframe") or {}
        if filings.get("annual_periods"):
            timeframe.setdefault("annual", {})["available"] = max(int(timeframe.get("annual", {}).get("available") or 0), int(filings["annual_periods"]))
        if filings.get("quarterly_periods"):
            timeframe.setdefault("quarterly", {})["available"] = max(int(timeframe.get("quarterly", {}).get("available") or 0), int(filings["quarterly_periods"]))
        payload["extra"]["timeframe"] = timeframe
    if isinstance(block.get("evidence"), dict):
        payload["evidence"].update(block["evidence"])
    if block.get("filings_complete") is not None:
        payload["extra"]["filings_complete"] = bool(block["filings_complete"])
    limitations = payload["extra"].get("limitations") or []
    limitations.extend(block.get("limitations") or [])
    payload["extra"]["limitations"] = _dedupe(limitations)


def _fetch_governance(governance_fetcher, analysis: dict, cache_dir: Path, as_of: str | None) -> dict | None:
    try:
        from ..config import sec_user_agent  # pylint: disable=import-outside-toplevel
        from ..data.http import CachedHttpClient  # pylint: disable=import-outside-toplevel
    except ImportError:
        return None
    inputs = (analysis.get("financial_package") or {}).get("company_inputs") or {}
    identity = analysis.get("identity") or {}
    market = analysis.get("market") or {}
    annual = inputs.get("annual_filing") or {}
    country = str(market.get("country") or "").strip().lower()
    annual_form = str(annual.get("form") or "").upper()
    issuer = {
        "ticker": analysis.get("ticker") or identity.get("ticker"),
        "cik": identity.get("cik") or inputs.get("cik"),
        "name": identity.get("name") or market.get("company_name"),
        "is_foreign": annual_form in {"20-F", "40-F"} or country not in {"", "united states", "usa", "us"},
    }
    try:
        http = CachedHttpClient(cache_dir=cache_dir, user_agent=sec_user_agent(), min_interval_seconds=0.12)
        try:
            return governance_fetcher(issuer, http=http, as_of=_as_datetime(as_of))
        except TypeError:
            return governance_fetcher(issuer, http)
    except Exception as exc:
        return {"governance": {}, "filings": {}, "evidence": {}, "limitations": [f"governance acquisition unavailable: {type(exc).__name__}: {exc}"]}


def _empty_payload(ticker: str, *, as_of=None, limitation: str) -> dict:
    return {
        "issuer_id": ticker.upper(),
        "industry": None,
        "segments": [],
        "facts": {},
        "prior_facts": {},
        "history": {},
        "metrics": {},
        "peers": {},
        "governance": {},
        "guidance": {"commitments": [], "sources": []},
        "capital": {},
        "dependencies": {},
        "conditions": {},
        "business": {},
        "evidence": {},
        "as_of": _iso(as_of),
        "period_end": None,
        "extra": {
            "provenance": {},
            "limitations": [limitation],
            "governance_filings": _governance_filings({}, 0, 0),
            "filings_complete": False,
            "restatements": [],
            "aliases": dict(_CANONICAL_ALIASES),
            "market_value_equity": None,
            "altman_variant": "public_manufacturing",
            "timeframe": history_timeframe(0, 0),
            "quarterly": {"available": False, "periods": 0},
            "industry_unresolved": True,
            "industry_classification": None,
            "additional_facts": {},
            "metrics_method": {},
            "analysis_available": False,
        },
    }


def load_or_analyze(
    ticker: str,
    cache_dir: str | Path | None = None,
    *,
    as_of: str | datetime | None = None,
    ai_client=None,
    research_depth: str = "standard",
    refresh: bool = False,
    governance_fetcher=None,
    budget_eur: float = 0.0,
) -> dict:
    """Run/reuse ``analyze_ticker`` and return the normalized red-flag payload.

    The cache directory is shared with the HTTP/analysis cache (default
    ``.cache/invest/analyze/<ticker>``) so re-runs are cheap. A successful result is
    snapshotted next to it; if the live run fails, any cached analysis JSON is used and the
    degradation is recorded as a limitation (never as a clean result).
    """
    ticker = str(ticker or "").strip().upper() or "UNKNOWN"
    target = _cache_dir(cache_dir, ticker)
    analysis: dict | None = None
    failure: str | None = None
    cache_used: Path | None = None
    as_of_value = _iso(as_of)

    try:
        from ..analysis.orchestrator import analyze_ticker  # pylint: disable=import-outside-toplevel

        analysis = analyze_ticker(ticker, as_of=_as_datetime(as_of), research_depth=research_depth, refresh=refresh, cache_dir=target, ai_client=ai_client, budget_eur=budget_eur)
        as_of_value = _iso((analysis or {}).get("as_of")) or as_of_value
        _write_analysis_snapshot(target, analysis)
    except Exception as exc:
        failure = f"{type(exc).__name__}: {exc}"
        analysis, cache_used = _cached_analysis(target, ticker)
        if analysis is not None:
            as_of_value = _iso(analysis.get("as_of")) or as_of_value

    if analysis is None:
        analysis, cache_used = _cached_analysis(target, ticker)
        if analysis is not None:
            as_of_value = _iso(analysis.get("as_of")) or as_of_value

    if analysis is None:
        return _empty_payload(
            ticker,
            as_of=as_of,
            limitation=f"live company analysis unavailable ({failure or 'no analysis produced'}) and no cached analysis found; the issuer is unassessed, not healthy.",
        )

    governance_block = _fetch_governance(governance_fetcher, analysis, target, as_of_value) if governance_fetcher is not None else None
    governance = (governance_block or {}).get("governance") if isinstance(governance_block, dict) else None
    payload = build_payload_from_analysis(analysis, governance=governance, as_of=as_of_value)
    _apply_governance_block(payload, governance_block)
    payload["extra"]["analysis_cache_dir"] = str(target)
    if failure:
        where = str(cache_used) if cache_used else "cache"
        limitations = payload["extra"].get("limitations") or []
        limitations.append(f"live analysis failed ({failure}); reused cached analysis from {where}.")
        payload["extra"]["limitations"] = _dedupe(limitations)
    return payload


def payload_for_cli(
    ticker: str,
    *,
    context_path: str | Path | None = None,
    cache_dir: str | Path | None = None,
    as_of: str | datetime | None = None,
    allow_live: bool = True,
    governance: bool = True,
    ai: bool = False,
    budget_eur: float = 0.75,
) -> dict:
    """Resolve the payload used by ``invest red-flags`` (replay file or automatic analysis).

    ``context_path`` makes the run a pure replay (used by tests). Otherwise the adapter
    analyzes the company when ``allow_live``; offline runs reuse a cached analysis when one
    exists and otherwise return an explicitly unassessed payload instead of crashing.
    """
    ticker = str(ticker or "").strip().upper() or "UNKNOWN"
    if context_path:
        document = json.loads(Path(context_path).read_text(encoding="utf-8"))
        is_raw_analysis = isinstance(document, dict) and "financial_package" in document and "facts" not in document
        payload = build_payload_from_analysis(document) if is_raw_analysis else dict(document)
        payload.setdefault("issuer_id", ticker)
        return payload

    if allow_live:
        governance_fetcher = None
        if governance:
            try:
                from .governance_fetch import acquire_governance  # pylint: disable=import-outside-toplevel

                governance_fetcher = acquire_governance
            except Exception:
                governance_fetcher = None
        return load_or_analyze(
            ticker,
            cache_dir,
            as_of=as_of,
            research_depth="standard",
            governance_fetcher=governance_fetcher,
            budget_eur=budget_eur if ai else 0.0,
        )

    target = _cache_dir(cache_dir, ticker)
    analysis, path = _cached_analysis(target, ticker)
    if analysis is None:
        return _empty_payload(ticker, as_of=as_of, limitation="offline mode and no cached company analysis is available; the issuer is unassessed, not healthy.")
    cached_as_of = _iso(analysis.get("as_of")) or _iso(as_of)
    payload = build_payload_from_analysis(analysis, as_of=cached_as_of)
    limitations = payload["extra"].get("limitations") or []
    limitations.append(f"offline mode: reused cached analysis from {path} (as of {cached_as_of}); no live refresh was performed.")
    if as_of is not None and cached_as_of and _iso(as_of) != cached_as_of:
        limitations.append(f"requested as_of {_iso(as_of)} differs from the cached analysis date {cached_as_of}; the payload is point-in-time at the cached date.")
    payload["extra"]["limitations"] = _dedupe(limitations)
    payload["extra"]["analysis_cache_dir"] = str(target)
    return payload


def attach_redflags_to_analysis(analysis: dict) -> dict:
    """Build the payload and run the red-flag service; returns the result to embed.

    The orchestrator (not owned by this module) can attach it as
    ``analysis["red_flags"] = attach_redflags_to_analysis(analysis)``. Governance evidence and
    capital-allocation intelligence already present on the analysis are passed through so the
    existing governance/capital rules receive the recovered evidence instead of unknown blocks.
    """
    from .service import run_red_flags  # pylint: disable=import-outside-toplevel

    governance_block = analysis.get("governance")
    if isinstance(governance_block, dict) and isinstance(governance_block.get("governance"), dict):
        governance_block = governance_block.get("governance")
    guidance = analysis.get("guidance") or analysis.get("management_guidance")
    payload = build_payload_from_analysis(
        analysis,
        governance=governance_block if isinstance(governance_block, dict) else None,
        guidance=guidance if isinstance(guidance, dict) else None,
    )
    capital = analysis.get("capital_allocation")
    if isinstance(capital, dict) and capital.get("available"):
        try:
            from invest.analysis.capital_allocation import capital_redflag_bridge  # pylint: disable=import-outside-toplevel

            payload.setdefault("capital", {}).update(capital_redflag_bridge(capital))
        except Exception:  # pylint: disable=broad-except
            pass
    return run_red_flags(payload)


__all__ = [
    "attach_redflags_to_analysis",
    "build_payload_from_analysis",
    "build_payload_from_financial_package",
    "history_timeframe",
    "load_or_analyze",
    "payload_for_cli",
]
