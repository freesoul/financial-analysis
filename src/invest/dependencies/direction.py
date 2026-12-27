"""Canonical economic direction and accounting-sign handling for dependency edges."""

from __future__ import annotations

import re

POSITIVE_TOKENS = {"1", "+1", "positive", "positive_effect", "increase", "increases", "higher", "+"}
NEGATIVE_TOKENS = {"-1", "negative", "negative_effect", "decrease", "decreases", "lower", "-"}
UNKNOWN_TOKENS = {"", "unknown", "unresolved", "not_established", "none", "n/a", "na", "undetermined"}
AMBIGUOUS_TOKENS = {"ambiguous", "mixed", "indeterminate", "conflicting", "conflict", "both"}

COST_LINE_TERMS = (
    "expense",
    "cost",
    "cogs",
    "capex",
    "capital_expenditure",
    "interest_expense",
    "tax_expense",
    "fee",
    "fees",
    "withdrawal",
    "outflow",
    "nwc",
    "working_capital",
)
PROFIT_LINE_TERMS = ("revenue", "sales", "profit", "income", "margin", "ebit", "ebitda", "fcf", "fcff")
COST_FACTOR_TERMS = ("fuel", "crude", "brent", "oil", "gas", "energy", "interest rate", "borrowing", "wage", "cost", "input price", "freight", "rent")
PRODUCER_TERMS = ("production", "producer", "upstream", "realized", "selling price", "extraction", "manufacturing", "foundry", "output")
CONSUMER_TERMS = ("fuel expense", "cost of fuel", "input cost", "feedstock", "consumer", "utilizes", "uses fuel", "airline", "operating expense", "raw material")
HEDGE_OR_OFFSET_TERMS = ("hedge", "hedged", "pass-through", "pass through", "offset", "fixed price", "fixed-rate", "fixed rate", "contract locks")

# --- infer_economic_direction rule data -------------------------------------
# Term groups consulted by the direction rules below (kept as data, not code).
_REVENUE_DEMAND_TERMS = ("demand", "volume", "unit", "price", "selling price", "occupancy", "utilization", "load factor", "traffic")
_MECHANISM_INVERSE_TERMS = ("inverse", "decline", "decrease", "offset", "hedge", "cannibal")
_MECHANISM_AMBIGUOUS_TERMS = ("does not establish", "net direction", "unclear direction", "ambiguous direction", "not established")
_EXPENSE_LINE_TERMS = ("operating_expense", "opex", "cost_of_revenue", "cogs", "fuel_expense", "expense")
_COST_METRIC_TERMS = ("price", "cost", "rate", "spread", "wage")
_QUANTITY_METRIC_TERMS = ("volume", "usage", "consumption", "quantity", "hours")
_PROFIT_FUEL_TERMS = ("fuel", "jet fuel", "fuel cost", "feedstock")
_COMMODITY_SUBJECT_TERMS = ("crude", "brent", "oil", "gas", "commodity", "energy")
_COMMODITY_PRICE_METRICS = frozenset({"price", "spot rate", "spot", "price change"})
_BORROWING_FACTOR_TERMS = ("borrowing", "interest rate", "credit spread", "yield")
_PROFIT_DEMAND_TERMS = ("demand", "selling price", "realized price", "price realization")
_PROFIT_DEMAND_BLOCK_TERMS = ("inverse", "decline", "offset", "hedge")
_COST_INDEX_TERMS = ("cost index", "input cost", "operating expense", "wage")
_CAPEX_DRIVER_TERMS = ("capex", "capital expenditure", "capital intensity", "construction cost", "equipment price")
_INTEREST_DRIVER_TERMS = ("interest rate", "borrowing", "credit spread", "yield", "refinancing")

# Ordered outcome rules per financial-line category. Each rule is
# ``(required_conditions, forbidden_conditions, direction, status, basis, role)`` where the
# condition names are booleans computed in :func:`infer_economic_direction`. ``direction``/
# ``status`` may be the sentinel ``"raw"`` (the reported direction/status) and ``status`` may
# be ``"raw_or_ambiguous"`` (reported status when unknown/ambiguous, else "ambiguous").
# Rule order within each table is the precedence order; every table ends in a catch-all.
_REVENUE_RULES = (
    (("demand_like",), ("mechanism_inverse",), 1, "positive", "higher_demand_or_realized_price_increases_revenue_at_unchanged_cost_offsets", "demand_or_price_driver"),
    (("mechanism_ambiguous",), (), 0, "ambiguous", "mechanism_explicitly_says_net_direction_not_established", "ambiguous"),
    (("raw_decided",), ("explicit_offset",), "raw", "raw", "reported_direction_used_no_monotonicity_rule_conflict", "unspecified"),
    ((), (), 0, "raw_or_ambiguous", "revenue_direction_not_economically_determined", "unspecified"),
)
_EXPENSE_RULES = (
    (("cost_metric",), ("quantity_metric", "explicit_offset"), 1, "positive", "higher_input_cost_increases_operating_expense_unless_explicit_offset_or_hedge", "consumer_cost"),
    (("explicit_offset",), (), 0, "ambiguous", "expense_exposure_explicitly_hedged_or_offset_without_residual_coefficient", "offset_or_hedged"),
    (("mechanism_ambiguous",), (), 0, "ambiguous", "mechanism_explicitly_says_net_direction_not_established", "ambiguous"),
    (("raw_decided",), (), "raw", "raw", "reported_direction_used_for_non_cost_expense_exposure", "unspecified"),
    ((), (), 0, "raw_or_ambiguous", "expense_direction_not_economically_determined", "unspecified"),
)
_OPERATING_PROFIT_RULES = (
    (("fuel_cost_factor",), ("explicit_offset",), -1, "negative", "higher_fuel_or_input_cost_reduces_operating_profit", "consumer_cost"),
    (("fuel_cost_factor",), (), 0, "ambiguous", "fuel_cost_exposure_explicitly_hedged_or_offset", "offset_or_hedged"),
    (("commodity_price", "producer_signal"), ("consumer_signal",), 1, "positive", "higher_realized_selling_price_increases_producer_operating_profit_at_unchanged_volume", "producer_price"),
    (("commodity_price", "consumer_signal"), ("producer_signal",), -1, "negative", "higher_commodity_input_cost_reduces_consumer_operating_profit", "consumer_cost"),
    (("commodity_price",), (), 0, "ambiguous", "commodity_price_role_not_established_producer_vs_consumer", "ambiguous"),
    (("borrowing_factor",), (), -1, "negative", "higher_borrowing_cost_reduces_operating_or_pretax_profit", "borrower_cost"),
    (("profit_demand",), ("explicit_offset", "profit_demand_blocked"), 1, "positive", "higher_demand_or_realized_selling_price_increases_profit_at_unchanged_cost_offsets", "demand_or_price_driver"),
    (("cost_index_factor",), (), -1, "negative", "higher_operating_expense_reduces_operating_profit_unless_pass_through", "cost_driver"),
    (("mechanism_ambiguous",), (), 0, "ambiguous", "mechanism_explicitly_says_net_direction_not_established", "ambiguous"),
    (("raw_decided",), (), "raw", "raw", "reported_direction_used_no_generic_monotonicity_conflict", "unspecified"),
    ((), (), 0, "raw_or_ambiguous", "operating_profit_direction_not_economically_determined", "unspecified"),
)
_CAPEX_RULES = (
    (("capex_driver",), (), 1, "positive", "higher_capex_price_or_intensity_increases_capex_outflow", "capex_driver"),
    ((), (), 0, "raw_or_ambiguous", "capex_direction_not_economically_determined", "unspecified"),
)
_INTEREST_EXPENSE_RULES = (
    (("interest_driver",), ("explicit_offset",), 1, "positive", "higher_borrowing_cost_increases_interest_expense", "borrower_cost"),
    (("interest_driver",), (), 0, "ambiguous", "interest_exposure_explicitly_fixed_or_hedged", "offset_or_hedged"),
    ((), (), 0, "raw_or_ambiguous", "interest_expense_direction_not_economically_determined", "unspecified"),
)
_GENERIC_RULES = (
    (("mechanism_ambiguous",), (), 0, "ambiguous", "mechanism_explicitly_says_net_direction_not_established", "ambiguous"),
    (("raw_decided",), (), "raw", "raw", "reported_direction_used_no_specific_monotonicity_rule", "unspecified"),
    ((), (), 0, "raw", "direction_unknown_or_ambiguous_no_default", "unspecified"),
)
# Financial-line category dispatch, in precedence order.
_CATEGORY_LINE_RULES = (
    ("is_revenue_line", _REVENUE_RULES),
    ("is_expense_line", _EXPENSE_RULES),
    ("is_profit_line", _OPERATING_PROFIT_RULES),
    ("is_capex_line", _CAPEX_RULES),
    ("is_interest_line", _INTEREST_EXPENSE_RULES),
)


def _match_outcome(rules, conditions: dict) -> tuple | None:
    """Return the first rule whose required conditions hold and forbidden ones do not."""
    for required, forbidden, direction, status, basis, role in rules:
        if all(conditions[name] for name in required) and not any(conditions[name] for name in forbidden):
            return direction, status, basis, role
    return None


def canonical_direction(value) -> tuple[int, str]:  # pylint: disable=too-many-return-statements
    """Return canonical integer direction (-1/0/+1) and explicit status.

    Semantics: for a one-unit increase in the cause factor, the sign is the direction of
    change in the *affected variable* (effect node). Numeric -1 and string 'negative'
    are identical canonical representations. Missing values are unknown (never +1).
    Unrecognized labels are ambiguous (never silently favorable).
    """
    if isinstance(value, bool):
        return 0, "ambiguous"
    if isinstance(value, (int, float)):
        if value > 0:
            return 1, "positive"
        if value < 0:
            return -1, "negative"
        return 0, "unknown"
    token = str(value if value is not None else "").strip().lower()
    if token in POSITIVE_TOKENS:
        return 1, "positive"
    if token in NEGATIVE_TOKENS:
        return -1, "negative"
    if token in AMBIGUOUS_TOKENS:
        return 0, "ambiguous"
    if token in UNKNOWN_TOKENS:
        return 0, "unknown"
    return 0, "ambiguous"


def accounting_sign(effect_id: str | None, financial_line: str | None) -> int:
    """Sign of the affected line's contribution to operating profit / FCFF.

    +1 for revenue/profit/income/margin lines; -1 for expenses/capex/costs/working-capital
    uses; 0 when the accounting contribution cannot be determined.
    """
    label = str(financial_line or "").strip().lower()
    effect = str(effect_id or "").strip().lower()
    parts = re.split(r"[._:/ -]+", effect)
    suffix = parts[-1] if parts else ""
    candidates = [label, suffix]
    if any(any(term in candidate for term in COST_LINE_TERMS) for candidate in candidates if candidate):
        return -1
    if any(any(term in candidate for term in PROFIT_LINE_TERMS) for candidate in candidates if candidate):
        return 1
    return 0


def operating_profit_effect(direction: int, effect_id: str | None, financial_line: str | None) -> int:
    """Transform affected-variable direction into operating-profit/FCFF impact direction."""
    sign = accounting_sign(effect_id, financial_line)
    if direction == 0 or sign == 0:
        return 0
    return int(direction) * sign


def direction_components(direction: int, status: str, effect_id: str, financial_line: str, *, accounting_sign_override: int | None = None) -> dict:
    """Expose factor, affected-variable, accounting-sign and profit-impact dimensions."""
    sign = accounting_sign_override if accounting_sign_override is not None else accounting_sign(effect_id, financial_line)
    return {
        "factor_shock_direction": "scenario_shock_sign_applied_at_simulation",
        "affected_variable_direction": int(direction),
        "affected_variable_direction_status": status,
        "accounting_sign": sign,
        "operating_profit_direction": operating_profit_effect(direction, effect_id, financial_line) if accounting_sign_override is None else (direction * sign if direction else 0),
        "note": "factor_shock_direction is the scenario delta sign; affected_variable_direction is the response of the effect node; accounting_sign maps that line to operating profit/FCFF.",
    }


def _normalize_text(value) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip().lower())


def infer_economic_direction(dep: dict, *, effect_node: str, financial_line: str, effect_unit: str | None = None) -> dict:  # pylint: disable=too-many-return-statements,too-many-branches,unused-argument
    """Validate/reconcile raw AI direction using generic economic monotonicity rules.

    The returned direction is the canonical direction of the affected variable. Rules are
    generic accounting/economic semantics, recorded with provenance. Unknown or ambiguous
    cases stay zero and are never defaulted to a favorable sign. Hedges/offsets are
    handled quantitatively in transmission; explicit hedge mechanisms can mark direction
    unknown rather than inventing a sign.
    """
    raw_value = dep.get("direction")
    raw_dir, raw_status = canonical_direction(raw_value)
    factor_key = dep.get("cause_factor_key") or {}
    subject = _normalize_text(dep.get("factor_name") or factor_key.get("subject") or "")
    metric = _normalize_text(factor_key.get("metric") or "")
    mechanism = _normalize_text(dep.get("mechanism") or "")
    line = _normalize_text(financial_line or effect_node.split(".")[-1])
    combined_factor = f"{subject} {metric} {mechanism}"

    hedge_coverage = dep.get("hedge_coverage")
    if hedge_coverage is not None:
        try:
            if float(hedge_coverage) >= 0.999:
                return {
                    "direction": 0,
                    "direction_status": "unknown",
                    "reported_direction": raw_dir,
                    "reported_direction_status": raw_status,
                    "direction_corrected": raw_dir != 0,
                    "direction_basis": "fully_hedged_net_exposure_unknown_for_unhedged_residual",
                    "economic_role": "hedged",
                }
        except (TypeError, ValueError):
            pass

    def result(direction: int, status: str, basis: str, role: str = "unspecified") -> dict:
        return {
            "direction": int(direction),
            "direction_status": status,
            "reported_direction": raw_dir,
            "reported_direction_status": raw_status,
            "direction_corrected": int(direction) != raw_dir or status != raw_status,
            "direction_basis": basis,
            "economic_role": role,
        }

    # If the edge mechanism says the direct exposure is explicitly offset/inverse, we do
    # not override it with a favorable default.
    explicit_offset = any(term in mechanism for term in HEDGE_OR_OFFSET_TERMS)
    if explicit_offset and raw_dir == 0:
        return result(0, "ambiguous", "explicit_offset_or_hedge_mechanism_without_quantified_residual", "offset_or_hedged")

    # Named boolean conditions referenced by the ordered rule tables above. Computing them
    # once up front is behaviour-neutral (all predicates are pure text checks); the tables
    # preserve the original precedence order within each financial-line category.
    conditions = {
        "explicit_offset": explicit_offset,
        "raw_decided": raw_status in {"positive", "negative"},
        "mechanism_ambiguous": any(term in mechanism for term in _MECHANISM_AMBIGUOUS_TERMS),
        "mechanism_inverse": any(term in mechanism for term in _MECHANISM_INVERSE_TERMS),
        "demand_like": any(term in metric or term in subject for term in _REVENUE_DEMAND_TERMS),
        "cost_metric": any(term in combined_factor for term in COST_FACTOR_TERMS) or any(term in metric for term in _COST_METRIC_TERMS),
        "quantity_metric": any(term in metric for term in _QUANTITY_METRIC_TERMS),
        "fuel_cost_factor": any(term in combined_factor for term in _PROFIT_FUEL_TERMS),
        "commodity_price": any(term in subject for term in _COMMODITY_SUBJECT_TERMS) and metric in _COMMODITY_PRICE_METRICS,
        "producer_signal": any(term in mechanism for term in PRODUCER_TERMS),
        "consumer_signal": any(term in mechanism for term in CONSUMER_TERMS),
        "borrowing_factor": any(term in combined_factor for term in _BORROWING_FACTOR_TERMS),
        "profit_demand": any(term in metric or term in subject for term in _PROFIT_DEMAND_TERMS),
        "profit_demand_blocked": any(term in mechanism for term in _PROFIT_DEMAND_BLOCK_TERMS),
        "cost_index_factor": any(term in combined_factor for term in _COST_INDEX_TERMS),
        "capex_driver": any(term in combined_factor for term in _CAPEX_DRIVER_TERMS),
        "interest_driver": any(term in combined_factor for term in _INTEREST_DRIVER_TERMS),
        "is_revenue_line": "revenue" in line or line == "sales",
        "is_expense_line": any(term in line for term in _EXPENSE_LINE_TERMS),
        "is_profit_line": "operating_profit" in line or line in {"ebit", "operating_income"},
        "is_capex_line": "capex" in line or "capital_expenditure" in line or "capital expenditure" in combined_factor,
        "is_interest_line": "interest_expense" in line or "interest expense" in combined_factor or "borrowing_cost" in line,
    }
    rules = _GENERIC_RULES
    for flag, category_rules in _CATEGORY_LINE_RULES:
        if conditions[flag]:
            rules = category_rules
            break
    outcome = _match_outcome(rules, conditions)
    if outcome is None:  # every table ends in a catch-all; defensive only
        return result(0, raw_status, "direction_unknown_or_ambiguous_no_default", "unspecified")
    direction, status, basis, role = outcome
    if direction == "raw":
        direction = raw_dir
    if status == "raw":
        status = raw_status
    elif status == "raw_or_ambiguous":
        status = raw_status if raw_status in {"unknown", "ambiguous"} else "ambiguous"
    return result(direction, status, basis, role)
