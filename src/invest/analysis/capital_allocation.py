"""Historical capital-allocation intelligence from reported financial statements.

Deterministic, evidence-only analysis of how management deployed available capital: organic
reinvestment (capex/R&D), acquisitions where disclosed, shareholder distributions (buybacks and
dividends), debt and cash movements, dilution/SBC, and returns on invested capital. No aggregate
management score is produced; contradictory evidence and missing disclosures remain visible.
"""

from __future__ import annotations

import math
from statistics import mean
from typing import Any


def _num(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        value = float(value)
        return value if math.isfinite(value) else None
    return None


def _period(row: dict) -> str:
    return str(row.get("period_end") or row.get("period") or row.get("fiscal_year") or "")


def _metrics(row: dict) -> dict:
    metrics = row.get("metrics") if isinstance(row.get("metrics"), dict) else row
    return metrics if isinstance(metrics, dict) else {}


def _share_series(history: list[dict], key: str) -> list[tuple[str, float]]:
    points = []
    for row in history:
        values = _metrics(row)
        value = _num(values.get(key))
        if value is not None and value > 0:
            points.append((_period(row), value))
    if len(points) >= 3:
        ordered = sorted(v for _, v in points)
        median = ordered[len(ordered) // 2]
        points = [(p, v) for p, v in points if median / 4.0 <= v <= median * 4.0]
    return points


def _invested_capital(values: dict) -> tuple[float | None, str | None]:
    debt = _num(values.get("total_debt"))
    equity = _num(values.get("stockholders_equity"))
    cash = _num(values.get("cash_and_equivalents"))
    if debt is None or equity is None or cash is None:
        return None, None
    sti = _num(values.get("short_term_investments"))
    component_note = "total_debt+stockholders_equity-cash"
    if sti is not None:
        component_note += "-short_term_investments"
    else:
        sti = 0.0
    return debt + equity - cash - sti, component_note


def _effective_tax(values: dict) -> float | None:
    tax = _num(values.get("income_tax_expense"))
    pretax = _num(values.get("pretax_income"))
    if tax is not None and pretax is not None and pretax > 0:
        rate = tax / pretax
        if 0.0 <= rate <= 0.6:
            return rate
    cash_tax = _num(values.get("cash_taxes_paid"))
    if cash_tax is not None and pretax is not None and pretax > 0:
        rate = cash_tax / pretax
        if 0.0 <= rate <= 0.6:
            return rate
    return None


def _normalise_acquisition_list(value: Any) -> list[dict]:
    if isinstance(value, dict) and isinstance(value.get("value"), list):
        value = value["value"]
    if not isinstance(value, list):
        return []
    out = []
    for row in value:
        if not isinstance(row, dict):
            continue
        out.append(
            {
                "name": row.get("name") or row.get("target") or None,
                "period": row.get("period") or row.get("date") or row.get("period_end"),
                "consideration": _num(row.get("consideration") or row.get("purchase_consideration") or row.get("value")),
                "goodwill": _num(row.get("goodwill")),
                "impairment": _num(row.get("impairment")),
                "rationale": row.get("rationale"),
                "evidence": row.get("evidence"),
            }
        )
    return out


def analyze_capital_allocation(  # pylint: disable=too-many-locals,too-many-branches,too-many-statements
    financial_package: dict | None = None,
    *,
    history: list[dict] | None = None,
    facts: dict | None = None,
) -> dict:
    """Build a multi-year capital-allocation table and balanced evidence-grounded assessment."""
    package = financial_package if isinstance(financial_package, dict) else {}
    company_inputs = package.get("company_inputs") if isinstance(package.get("company_inputs"), dict) else {}
    history = history if isinstance(history, list) else company_inputs.get("history") or []
    facts = facts if isinstance(facts, dict) else company_inputs.get("facts") or {}
    period_rows = [row for row in history if isinstance(row, dict) and _period(row)]
    period_rows.sort(key=_period)
    limitations: list[str] = []
    available_fields: dict[str, bool] = {}

    acquisitions = _normalise_acquisition_list(facts.get("acquisitions") if facts else company_inputs.get("acquisitions"))
    row_capital: list[dict] = []
    previous_ic: float | None = None
    previous_nopat: float | None = None
    roic_points: list[tuple[str, float]] = []
    for row_index, row in enumerate(period_rows):
        values = _metrics(row)
        revenue = _num(values.get("revenue"))
        operating_income = _num(values.get("operating_income"))
        net_income = _num(values.get("net_income"))
        ocf = _num(values.get("operating_cash_flow"))
        capex = _num(values.get("capex"))
        rd = _num(values.get("rd_expense"))
        buybacks = _num(values.get("buybacks"))
        dividends = _num(values.get("dividends_paid"))
        sbc = _num(values.get("sbc"))
        debt = _num(values.get("total_debt"))
        cash = _num(values.get("cash_and_equivalents"))
        shares = _num(values.get("shares_outstanding"))
        diluted = _num(values.get("diluted_shares"))
        fcf = (ocf - capex) if ocf is not None and capex is not None else None
        distributions = (buybacks or 0.0) + (dividends or 0.0) if buybacks is not None or dividends is not None else None
        distributed_share = distributions / ocf if distributions is not None and ocf not in (None, 0) else None
        tax = _effective_tax(values)
        nopat = operating_income * (1.0 - tax) if operating_income is not None and tax is not None else None
        ic, ic_basis = _invested_capital(values)
        capital_base = ((ic + previous_ic) / 2.0) if ic is not None and previous_ic is not None else ic
        roic = (nopat / capital_base) if nopat is not None and capital_base not in (None, 0) else None
        if roic is not None:
            roic_points.append((_period(row), roic, ic_basis))
        incremental_roic = None
        if nopat is not None and previous_nopat is not None and ic is not None and previous_ic is not None:
            delta_ic = ic - previous_ic
            delta_nopat = nopat - previous_nopat
            if delta_ic > 0:
                incremental_roic = delta_nopat / delta_ic
        row_capital.append(
            {
                "period": _period(row),
                "revenue": revenue,
                "operating_income": operating_income,
                "net_income": net_income,
                "operating_cash_flow": ocf,
                "capex": capex,
                "rd_expense": rd,
                "research_and_development": rd,
                "free_cash_flow": fcf,
                "capital_intensity_capex_over_revenue": (capex / revenue) if capex is not None and revenue else None,
                "rd_intensity": (rd / revenue) if rd is not None and revenue else None,
                "buybacks": buybacks,
                "dividends_paid": dividends,
                "shareholder_distributions": distributions,
                "distributions_over_operating_cash_flow": distributed_share,
                "sbc": sbc,
                "sbc_over_revenue": (sbc / revenue) if sbc is not None and revenue else None,
                "buybacks_over_sbc": (buybacks / sbc) if buybacks is not None and sbc not in (None, 0) else None,
                "total_debt": debt,
                "debt_change": (
                    debt - _num(_metrics(period_rows[row_index - 1]).get("total_debt"))
                    if debt is not None and row_index > 0 and _num(_metrics(period_rows[row_index - 1]).get("total_debt")) is not None
                    else None
                ),
                "cash_and_equivalents": cash,
                "shares_outstanding": shares,
                "diluted_shares": diluted,
                "effective_tax_rate": tax,
                "nopat": nopat,
                "invested_capital": ic,
                "invested_capital_basis": ic_basis,
                "roic": roic,
                "incremental_roic": incremental_roic,
                "cash_conversion_ocf_over_net_income": (ocf / net_income) if ocf is not None and net_income not in (None, 0) and net_income > 0 else None,
            }
        )
        previous_ic, previous_nopat, _previous_period = ic, nopat, _period(row)

    # Share-count evolution across the full window (separates gross buybacks from net dilution).
    explicit_shares = _share_series(period_rows, "shares_outstanding") or _share_series(period_rows, "diluted_shares")
    share_evolution = None
    if len(explicit_shares) >= 2:
        first_period, first_shares = explicit_shares[0]
        last_period, last_shares = explicit_shares[-1]
        reduction = 1.0 - last_shares / first_shares if first_shares else None
        share_evolution = {
            "first_period": first_period,
            "last_period": last_period,
            "first_shares": first_shares,
            "last_shares": last_shares,
            "net_change_pct": ((last_shares / first_shares) - 1.0) if first_shares else None,
            "net_reduction_pct": reduction,
            "basis": "reported share count change over the available window (positive reduction = fewer shares)",
        }

    totals = {}
    for field in (
        "capex",
        "rd_expense",
        "buybacks",
        "dividends_paid",
        "sbc",
        "operating_cash_flow",
        "free_cash_flow",
    ):
        values = [row[field] for row in row_capital if row.get(field) is not None]
        totals[field] = sum(values) if values else None
        available_fields[field] = bool(values)
    if totals.get("buybacks") is not None and totals.get("sbc") is not None:
        totals["buybacks_minus_sbc"] = totals["buybacks"] - totals["sbc"]
    if totals.get("capex") is not None and totals.get("rd_expense") is not None:
        totals["organic_reinvestment_capex_plus_rd"] = totals["capex"] + totals["rd_expense"]
    if totals.get("buybacks") is not None and totals.get("dividends_paid") is not None:
        totals["shareholder_distributions"] = totals["buybacks"] + totals["dividends_paid"]

    # Limitations describe genuinely missing data; absent values are never silently zero.
    required_but_missing = {
        "buybacks": "gross share repurchase cash outflow",
        "dividends_paid": "dividends paid",
        "capex": "capital expenditure",
        "operating_cash_flow": "operating cash flow",
        "rd_expense": "research and development expense",
        "sbc": "stock-based compensation",
    }
    for field, label in required_but_missing.items():
        if not available_fields.get(field):
            limitations.append(f"{label} is unavailable in the frozen financial history; that allocation bucket is not inferred as zero.")
    if not acquisitions:
        limitations.append(
            "Acquisition consideration, goodwill and impairment history were not present as structured facts; acquisition outcomes are not assessed and must not be inferred from aggregate growth."
        )
    if not period_rows:
        limitations.append("No multi-period financial history was available; capital allocation cannot be constructed.")
    if len(period_rows) < 3:
        limitations.append("Fewer than three annual periods are available; incremental ROIC and multi-year patterns are weak evidence.")

    acquisition_analysis = None
    if acquisitions:
        spent = sum(row["considerance"] if "considerance" in row else (row.get("consideration") or 0.0) for row in acquisitions)
        impairments = sum(row.get("impairment") or 0.0 for row in acquisitions)
        acquisition_analysis = {
            "count": len(acquisitions),
            "total_consideration": spent,
            "total_impairment": impairments,
            "impairment_over_consideration": (impairments / spent) if spent else None,
            "transactions": acquisitions,
            "note": "Subsequent segment performance and causal attribution of growth to acquisitions require segment/acquisition evidence not present here.",
        }

    # Balanced observations, no opaque aggregate score.
    observations: list[dict] = []
    roic_latest = roic_points[-1][1] if roic_points else None
    roic_latest_basis = roic_points[-1][2] if roic_points else None
    roic_latest_period = roic_points[-1][0] if roic_points else None
    inc_values = [row["incremental_roic"] for row in row_capital if row.get("incremental_roic") is not None]
    inc_median = mean(inc_values) if inc_values else None
    if roic_latest is not None:
        observations.append(
            {
                "statement": f"Latest reported ROIC is {roic_latest:.1%} on average invested capital ({roic_latest_basis}).",
                "kind": "value_creation",
                "evidence_period": roic_latest_period,
                "confidence": "derived_from_reported_facts",
            }
        )
    if inc_median is not None:
        observations.append(
            {
                "statement": (
                    f"Mean incremental ROIC on periods with positive invested-capital growth is {inc_median:.1%}."
                    if inc_median >= 0
                    else (
                        f"Mean incremental ROIC on periods with positive invested-capital growth is negative ({inc_median:.1%}), indicating recent reinvestment has not yet earned its cost of capital."
                    )
                ),
                "kind": "reinvestment_efficiency",
                "confidence": "derived_from_reported_facts",
            }
        )
    if share_evolution and share_evolution.get("net_reduction_pct") is not None:
        reduction = share_evolution["net_reduction_pct"]
        buybacks_total = totals.get("buybacks")
        direction = "reduced" if reduction > 0 else "increased"
        observations.append(
            {
                "statement": (
                    f"Reported share count {direction} by {abs(reduction):.1%} over "
                    f"{share_evolution['first_period']} to {share_evolution['last_period']}" + (f" while cumulative buybacks were {buybacks_total:,.0f}." if buybacks_total is not None else ".")
                ),
                "kind": "shareholder_distributions_or_dilution",
                "confidence": "derived_from_reported_facts",
                "caveat": (
                    "Gross shares repurchased and weighted-average repurchase prices are not available from standard statement history; "
                    "net share change includes SBC issuance and other equity activity."
                ),
            }
        )
        if buybacks_total and reduction <= 0 < buybacks_total:
            observations.append(
                {
                    "statement": "Buybacks did not reduce the net share count over the window; repurchase cash mainly offset share issuance (including SBC dilution) rather than distributing capital.",
                    "kind": "buyback_masking_compensation",
                    "confidence": "derived_from_reported_facts",
                }
            )
    if totals.get("shareholder_distributions") is not None and totals.get("free_cash_flow") is not None and totals["shareholder_distributions"] > totals["free_cash_flow"]:
        debt_change = sum(row["debt_change"] for row in row_capital if row.get("debt_change") is not None)
        observations.append(
            {
                "statement": "Cumulative buybacks and dividends exceeded cumulative free cash flow over the available window"
                + (f"; total debt increased by {debt_change:,.0f}." if debt_change and debt_change > 0 else "."),
                "kind": "capital_discipline",
                "confidence": "hypothesis_requiring_further_investigation",
                "caveat": "Cash balances, acquisitions/divestitures and working-capital movements also affect funding; investigate financing sources before concluding distributions were debt-funded.",
            }
        )
    if totals.get("buybacks") and totals.get("sbc"):
        ratio = totals["buybacks"] / totals["sbc"] if totals["sbc"] else None
        observations.append(
            {
                "statement": (f"Cumulative buybacks were {totals['buybacks']:,.0f} versus cumulative SBC of {totals['sbc']:,.0f}" + (f" ({ratio:.2f}x)." if ratio is not None else ".")),
                "kind": "shareholder_alignment",
                "confidence": "derived_from_reported_facts",
            }
        )
    if acquisition_analysis:
        observations.append(
            {
                "statement": f"{acquisition_analysis['count']} acquisition(s) with total consideration {acquisition_analysis['total_consideration']:,.0f} recorded in structured facts.",
                "kind": "acquisitions",
                "confidence": "derived_from_reported_facts",
                "caveat": "Goodwill impairment and later segment performance must be assessed separately before judging acquisition value creation.",
            }
        )
    if not observations:
        observations.append(
            {
                "statement": "Insufficient comparable history to assess capital allocation; absence of evidence is not evidence of good discipline.",
                "kind": "unavailable",
                "confidence": "unavailable",
            }
        )

    return {
        "available": bool(period_rows),
        "schema": "capital_allocation_v1",
        "periods": [_period(row) for row in period_rows],
        "period_count": len(period_rows),
        "table": row_capital,
        "totals": totals,
        "share_evolution": share_evolution,
        "latest_metrics": {
            "roic": roic_latest,
            "incremental_roic_median": inc_median,
            "capital_intensity": row_capital[-1].get("capital_intensity_capex_over_revenue") if row_capital else None,
            "buybacks_over_sbc": (totals["buybacks"] / totals["sbc"] if totals.get("buybacks") is not None and totals.get("sbc") else None),
            "shareholder_distributions": totals.get("shareholder_distributions"),
        },
        "acquisition_analysis": acquisition_analysis,
        "observations": observations,
        "available_fields": available_fields,
        "limitations": limitations,
        "note": (
            "Capital allocation is presented as a multi-year evidence table and balanced observations, "
            "not a single management score. Missing categories remain unknown. Gross repurchase shares and "
            "point-in-time repurchase valuation require separate share-repurchase disclosures; no hindsight "
            "valuation comparison is fabricated."
        ),
    }


def capital_redflag_bridge(result: dict | None) -> dict:
    """Map capital-allocation analytics onto the existing redflag capital block keys."""
    if not isinstance(result, dict) or not result.get("available"):
        return {}
    totals = result.get("totals") or {}
    share = result.get("share_evolution") or {}
    table = result.get("table") or []
    latest = table[-1] if table else {}
    bridge: dict = {
        "capital_allocation_intelligence": {
            "period_count": result.get("period_count"),
            "latest_metrics": result.get("latest_metrics"),
            "totals": totals,
            "share_evolution": share,
            "observations": result.get("observations") or [],
            "limitations": result.get("limitations") or [],
            "acquisition_analysis": result.get("acquisition_analysis"),
        }
    }
    if totals.get("buybacks") is not None:
        bridge["buyback_spend"] = totals["buybacks"]
        bridge["buybacks_covered"] = True
    if totals.get("dividends_paid") is not None:
        bridge["dividends_paid"] = totals["dividends_paid"]
        bridge["dividends_covered"] = True
    if share.get("net_reduction_pct") is not None:
        bridge["net_share_reduction"] = share["net_reduction_pct"]
        bridge["shares_covered"] = True
        if share["net_reduction_pct"] > 0:
            bridge["sbc_dilution"] = abs(min(0.0, share["net_change_pct"] or 0.0))
        else:
            bridge["sbc_dilution"] = abs(share.get("net_change_pct") or 0.0)
    if latest.get("debt_change") is not None:
        bridge["debt_increase_same_period"] = latest["debt_change"]
    acquisition = result.get("acquisition_analysis")
    if acquisition:
        bridge["acquisitions"] = acquisition.get("transactions") or []
        bridge["acquisitions_covered"] = True
    bridge["source"] = "historical capital-allocation intelligence (reported financial history)"
    return bridge
