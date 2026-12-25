# pylint: disable=cell-var-from-loop,consider-using-enumerate,expression-not-assigned,import-outside-toplevel,line-too-long,missing-function-docstring,redefined-outer-name,too-many-arguments,too-many-branches,too-many-locals,too-many-return-statements,too-many-statements,unused-argument,use-maxsplit-arg
"""Milestone 7.3C-10 — transaction-cost and tax models (Luxembourg first jurisdiction).

Costs are explicit and gross/net benefits are compared.  Tax modelling is versioned by effective
date and honest about uncertainty: a universal six-month exemption or universal loss-deductibility
is never assumed; unsupported or conditional cases are labelled ``unknown`` or ``conditional``
rather than guessed.

Defaults are illustrative and configurable; the report always names the active jurisdiction,
version and effective date.  Only broker-supported lot-selection methods (FIFO / AVCO) are
recommended.
"""

from __future__ import annotations

from .costs_defaults import DEFAULT_COST_PROFILES, DEFAULT_TAX_RULES

CONFIDENCE = {"supported", "conditional", "unknown", "insufficient_information"}
LOT_METHODS = {"fifo", "avco", "broker_default"}


def _num(value):
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def default_cost_profile(broker: str) -> dict:
    return dict(DEFAULT_COST_PROFILES.get(str(broker or "").lower(), DEFAULT_COST_PROFILES["default"]))


def transaction_cost(
    *,
    quantity: float,
    price: float,
    side: str,
    broker: str,
    currency: str,
    trade_currency: str | None = None,
    profile: dict | None = None,
    value_base: float | None = None,
    base_currency: str | None = None,
) -> dict:
    """Estimated cost of one trade in trade currency and, when provided, base currency.

    ``value_base`` is the signed or unsigned base-currency notional of the trade. When supplied,
    the local-currency cost is converted to base currency (``total_base``) using the implied
    base-per-local rate, so funding and wealth calculations never mix local costs into base notional.
    An FX conversion cost applies when the trade currency differs from the base currency.
    """
    profile = profile or default_cost_profile(broker)
    notional = abs(float(quantity) * float(price))
    commission_min = _num(profile.get("commission_min")) or 0.0
    commission_bps = _num(profile.get("commission_bps")) or 0.0
    commission = max(commission_min, notional * commission_bps / 10000.0) if notional > 0 else 0.0
    half_spread_bps = (_num(profile.get("bid_ask_spread_bps")) or 0.0) / 2.0
    spread = notional * half_spread_bps / 10000.0
    slippage = notional * (_num(profile.get("slippage_bps")) or 0.0) / 10000.0
    fx_cost = 0.0
    needs_fx = bool(
        (trade_currency and currency and str(trade_currency).upper() != str(currency).upper())
        or (base_currency and currency and str(base_currency).upper() != str(currency).upper())
    )
    if needs_fx:
        fx_cost = notional * (_num(profile.get("fx_conversion_bps")) or 0.0) / 10000.0
    tax = notional * (_num(profile.get("transaction_tax_bps")) or 0.0) / 10000.0
    total = commission + spread + slippage + fx_cost + tax
    base_notional = abs(float(value_base)) if value_base is not None else None
    conversion_rate = (base_notional / notional) if base_notional is not None and notional > 0 else 1.0
    total_base = total * conversion_rate if base_notional is not None else total
    return {
        "side": side,
        "broker": broker,
        "notional": notional,
        "commission": commission,
        "spread": spread,
        "slippage": slippage,
        "fx_conversion": fx_cost,
        "transaction_tax": tax,
        "total": total,
        "total_base": total_base,
        "base_conversion_rate": conversion_rate,
        "total_bps_of_notional": (total / notional * 10000.0) if notional > 0 else 0.0,
        "profile": profile,
    }


def tax_rules(jurisdiction: str, *, as_of: str | None = None, overrides: dict | None = None) -> dict:
    """Return the effective tax rule set for a jurisdiction and date."""
    rules = DEFAULT_TAX_RULES.get(str(jurisdiction or "").lower())
    if rules is None:
        return {
            "jurisdiction": jurisdiction,
            "status": "unsupported",
            "confidence": "insufficient_information",
            "note": "no rule set for this jurisdiction; tax consequences are unknown and reported, not assumed.",
        }
    if overrides:
        rules = {**rules, **overrides}
    return {**rules, "as_of": as_of, "status": rules.get("status", "conditional")}


def lot_gains(lots: list[dict], disposal_quantity: float, sell_price: float) -> dict:
    """Gain per tax lot for a disposal.

    ``lots`` are ``{lot_id, quantity, cost_basis_per_unit, acquisition_date, currency}``. FIFO is
    the default ordering; AVCO averages. Only broker-supported methods are offered.
    """
    ordered = sorted(lots, key=lambda lot: (str(lot.get("acquisition_date") or ""), str(lot.get("lot_id") or "")))
    remaining = float(disposal_quantity)
    fifo_lots = []
    realized = 0.0
    cost_used = 0.0
    for lot in ordered:
        if remaining <= 0:
            break
        take = min(remaining, float(lot.get("quantity") or 0.0))
        if take <= 0:
            continue
        cost = take * float(lot.get("cost_basis_per_unit") or 0.0)
        proceeds = take * float(sell_price)
        gain = proceeds - cost
        fifo_lots.append({"lot_id": lot.get("lot_id"), "quantity": take, "cost": cost, "proceeds": proceeds, "gain": gain, "acquisition_date": lot.get("acquisition_date")})
        realized += gain
        cost_used += cost
        remaining -= take
    total_qty = sum(float(lot.get("quantity") or 0.0) for lot in lots)
    total_cost = sum(float(lot.get("quantity") or 0.0) * float(lot.get("cost_basis_per_unit") or 0.0) for lot in lots)
    avco_cost = (total_cost / total_qty * min(disposal_quantity, total_qty)) if total_qty > 0 else 0.0
    avco_gain = min(disposal_quantity, total_qty) * float(sell_price) - avco_cost
    return {
        "fifo": {"lots": fifo_lots, "realized_gain": realized, "cost_used": cost_used, "covered": remaining <= 1e-9},
        "avco": {"realized_gain": avco_gain, "cost_used": avco_cost},
        "quantity": disposal_quantity,
        "uncovered_quantity": max(0.0, remaining),
    }


# Provenance values that indicate a date is NOT a true acquisition date.
_NON_ACQUISITION_SOURCES = {"snapshot", "first_observed", "position_snapshot", "broker_snapshot", None}


def holding_period_months(acquisition_date: str | None, as_of: str | None, acquisition_source: str | None = "broker_lot") -> float | None:
    """Holding period in months, or ``None`` when the date is missing or only a snapshot proxy.

    A first-observed broker snapshot date is NOT an acquisition date; using it would fabricate a
    holding period and therefore a tax outcome. Callers pass the lot's ``acquisition_source``.
    """
    if not acquisition_date or not as_of:
        return None
    if str(acquisition_source) in _NON_ACQUISITION_SOURCES or "snapshot" in str(acquisition_source).lower() or "first_observed" in str(acquisition_source).lower():
        return None
    try:
        from datetime import date as _date

        start = _date.fromisoformat(str(acquisition_date)[:10])
        end = _date.fromisoformat(str(as_of)[:10])
    except ValueError:
        return None
    days = (end - start).days
    return days / 30.4375


def disposal_tax(
    *,
    jurisdiction: str,
    realized_gain: float,
    holding_months: float | None,
    rules: dict | None,
    investor_type: str = "individual",
) -> dict:
    """Estimate disposal tax with explicit uncertainty.

    Luxembourg individual investors: capital gains on a disposal of a shareholding of at least 10%
    are taxable; smaller participations are taxed only if the holding period is short (under six
    months) and the annual threshold is crossed.  A universal six-month exemption is NOT assumed:
    the default rule set marks the exemption as ``conditional`` because the annual-threshold and
    holding-period conditions must be verified; anything unsupported is ``unknown``.
    """
    rules = rules or tax_rules(jurisdiction)
    if rules.get("status") == "unsupported":
        return {"status": "unknown", "tax": None, "confidence": "insufficient_information", "note": rules.get("note")}
    if realized_gain <= 0:
        # Loss deductibility is not universally guaranteed.
        return {
            "status": "conditional",
            "tax": 0.0,
            "loss_deductibility": rules.get("loss_deductibility", "conditional_on_conditions"),
            "confidence": rules.get("confidence", "conditional"),
            "note": "Realized loss; deductibility depends on jurisdiction conditions and is not assumed.",
        }
    if str(investor_type) != "individual":
        return {"status": "unknown", "tax": None, "confidence": "insufficient_information", "note": "tax rules are defined for individual investors only."}
    long_term_months = float(rules.get("long_term_months") or 6)
    if holding_months is None:
        # Exemption eligibility depends on the holding period; an unknown period is NOT an exemption.
        return {
            "status": "unknown",
            "tax": None,
            "confidence": "insufficient_information",
            "note": "Holding period is unknown; exemption eligibility cannot be established and tax is not assumed to be zero.",
        }
    short_holding = holding_months < long_term_months
    qualifies_for_exemption = not short_holding
    if rules.get("is_major_shareholder"):
        rate = float(rules.get("major_shareholder_rate") or rules.get("flat_rate") or 0.0)
        return {"status": "conditional", "tax": realized_gain * rate, "rate": rate, "confidence": rules.get("confidence", "conditional"), "basis": "major_shareholder_taxation"}
    if qualifies_for_exemption:
        return {
            "status": "conditional",
            "tax": 0.0,
            "rate": 0.0,
            "confidence": rules.get("confidence", "conditional"),
            "note": "Holding period meets the typical exemption condition, but the annual-threshold and specific-rule conditions must be verified; the exemption is not assumed.",
        }
    annual_threshold = _num(rules.get("annual_threshold"))
    if annual_threshold is not None and realized_gain <= annual_threshold:
        return {
            "status": "conditional",
            "tax": 0.0,
            "rate": 0.0,
            "confidence": rules.get("confidence", "conditional"),
            "note": "Below the annual realizable-gain threshold (additional gains this year must be considered).",
        }
    rate = float(rules.get("short_term_rate") or rules.get("flat_rate") or 0.0)
    return {
        "status": "conditional" if rules.get("confidence") == "conditional" else "unknown",
        "tax": realized_gain * rate,
        "rate": rate,
        "confidence": rules.get("confidence", "conditional"),
        "basis": "short_holding_period_realized_gain",
    }


def net_benefit(*, gross_expected_gain: float, transaction_cost: float, tax_cost: float | None) -> dict:
    """Compare gross and net expected benefits; tax cost ``None`` means unknown (not zero)."""
    net = gross_expected_gain - transaction_cost - (tax_cost if tax_cost is not None else 0.0)
    return {
        "gross_expected_gain": gross_expected_gain,
        "transaction_cost": transaction_cost,
        "tax_cost": tax_cost,
        "tax_known": tax_cost is not None,
        "net_benefit": net,
        "net_benefit_known": tax_cost is not None,
        "prefers_new_contributions": None,
    }


__all__ = [
    "CONFIDENCE",
    "DEFAULT_COST_PROFILES",
    "DEFAULT_TAX_RULES",
    "LOT_METHODS",
    "default_cost_profile",
    "disposal_tax",
    "holding_period_months",
    "lot_gains",
    "net_benefit",
    "tax_rules",
    "transaction_cost",
]
