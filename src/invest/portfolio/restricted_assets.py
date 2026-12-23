# pylint: disable=line-too-long
"""Generic mechanism for declaring restricted, frozen, suspended or inaccessible assets.

Some holdings are account-restricted: a delisted or sanctioned instrument, a frozen
line, a suspended fund or an asset that cannot be traded in this brokerage account.
These are real accounting positions but are **not** deployable capital, must not be
liquidated in a rebalancing plan and carry an uncertain recovery value.

This module provides a data-driven declaration (persisted on the portfolio under
``restricted_assets``) and applies it to positions so that the portfolio exposes, in
parallel, three distinct NAVs:

* **accounting NAV** — every position at its carrying value (unchanged);
* **investable NAV** — accounting NAV minus restricted position value, i.e. the
  capital that may be deployed or rebalanced;
* **conservative recovery-adjusted NAV** — accounting NAV with each restricted
  position carried at a declared recovery scenario value.

A declaration never fabricates a probability. Recovery is expressed as an explicit
scenario set (named, with a recovery fraction of carrying value and an optional,
author-supplied probability that is never invented here), so downstream consumers can
choose a scenario — including the default "carrying value" and a "zero recovery" floor.

Declarations are matched to positions by ISIN first, then by exact symbol, so a
declaration survives broker relabelling but never matches an economically different
instrument.
"""

from __future__ import annotations

STATUSES = ("restricted", "frozen", "suspended", "inaccessible", "delisted", "stranded")

# Default recovery scenarios are *value multipliers of the carrying value*, not
# probabilities. The default scenario is carrying value so nothing is written down
# unless the author adds an explicit scenario.
DEFAULT_SCENARIOS = (
    {"name": "carrying_value", "recovery_multiplier": 1.0, "note": "Broker carrying value retained; no write-down applied."},
    {"name": "zero_recovery", "recovery_multiplier": 0.0, "note": "Total loss floor; used only to bound the conservative NAV."},
)


def _norm_symbol(value: str | None) -> str:
    return str(value or "").strip().upper()


def _norm_isin(value: str | None) -> str:
    return str(value or "").strip().upper()


def declare_restricted_asset(portfolio: dict, declaration: dict) -> dict:
    """Add or update a restricted-asset declaration on the portfolio (idempotent by ISIN/symbol).

    ``declaration`` keys: ``isin`` and/or ``symbol`` (at least one), ``name``,
    ``status`` (one of :data:`STATUSES`), ``reason``, ``tradability`` (free text),
    ``liquidation_limitation`` (free text), ``recovery_scenarios`` (optional list of
    ``{name, recovery_multiplier, probability?, note?}``), ``as_of`` and ``source``.
    """
    if not declaration.get("isin") and not declaration.get("symbol"):
        raise ValueError("a restricted-asset declaration needs at least an isin or symbol")
    status = str(declaration.get("status") or "restricted").lower()
    if status not in STATUSES:
        raise ValueError(f"unknown restricted-asset status {status!r}; expected one of {STATUSES}")
    entry = {
        "isin": _norm_isin(declaration.get("isin")) or None,
        "symbol": _norm_symbol(declaration.get("symbol")) or None,
        "name": declaration.get("name"),
        "status": status,
        "reason": declaration.get("reason"),
        "tradability": declaration.get("tradability"),
        "liquidation_limitation": declaration.get("liquidation_limitation"),
        "recovery_scenarios": _normalise_scenarios(declaration.get("recovery_scenarios")),
        "as_of": declaration.get("as_of"),
        "source": declaration.get("source") or "manual_declaration",
    }
    store = portfolio.setdefault("restricted_assets", [])
    for idx, existing in enumerate(store):
        if (entry["isin"] and _norm_isin(existing.get("isin")) == entry["isin"]) or (entry["symbol"] and _norm_symbol(existing.get("symbol")) == entry["symbol"]):
            store[idx] = {**existing, **entry}
            return store[idx]
    store.append(entry)
    return entry


def _normalise_scenarios(scenarios: list[dict] | None) -> list[dict]:
    """Validate supplied recovery scenarios; default to carrying value + zero floor.

    Probabilities are only accepted when the author supplies them; they are never
    defaulted or normalised to sum to one, because that would fabricate information.
    """
    if not scenarios:
        return [dict(row) for row in DEFAULT_SCENARIOS]
    normalised = []
    for row in scenarios:
        multiplier = row.get("recovery_multiplier")
        if multiplier is None:
            raise ValueError("each recovery scenario needs a recovery_multiplier")
        multiplier = float(multiplier)
        if not 0.0 <= multiplier <= 1.0:
            raise ValueError("recovery_multiplier must be within [0, 1]")
        scenario = {"name": str(row.get("name") or f"x{multiplier}"), "recovery_multiplier": multiplier}
        if row.get("note"):
            scenario["note"] = row["note"]
        if row.get("probability") is not None:
            probability = float(row["probability"])
            if not 0.0 <= probability <= 1.0:
                raise ValueError("probability must be within [0, 1]")
            scenario["probability"] = probability
        normalised.append(scenario)
    # Always expose a zero-recovery floor for the conservative NAV, but never invent its probability.
    if not any(abs(s["recovery_multiplier"]) < 1e-12 for s in normalised):
        normalised.append({"name": "zero_recovery", "recovery_multiplier": 0.0, "note": "Implicit total-loss floor (no probability assigned)."})
    return normalised


def declarations(portfolio: dict) -> list[dict]:
    return list(portfolio.get("restricted_assets") or [])


def match_declaration(position: dict, portfolio: dict) -> dict | None:
    """Return the declaration matching a position by ISIN first, then exact symbol."""
    instrument = (portfolio.get("instruments") or {}).get(position.get("instrument_id")) or {}
    pos_isin = _norm_isin(instrument.get("isin") or position.get("isin"))
    pos_symbol = _norm_symbol(position.get("symbol") or instrument.get("symbol"))
    for declaration in declarations(portfolio):
        if pos_isin and _norm_isin(declaration.get("isin")) == pos_isin:
            return declaration
    for declaration in declarations(portfolio):
        if pos_symbol and _norm_symbol(declaration.get("symbol")) == pos_symbol:
            return declaration
    return None


def recovery_value(carrying_value: float | None, declaration: dict, scenario_name: str = "carrying_value") -> float | None:
    """Carrying value scaled by a named recovery scenario (never a fabricated probability)."""
    if carrying_value is None:
        return None
    scenarios = {row["name"]: row for row in declaration.get("recovery_scenarios") or DEFAULT_SCENARIOS}
    scenario = scenarios.get(scenario_name)
    if scenario is None:
        # Fall back to the scenario name that is the zero floor, else carrying value.
        scenario = next((row for row in scenarios.values() if abs(row["recovery_multiplier"]) < 1e-12), scenarios.get("carrying_value"))
    if scenario is None:
        return float(carrying_value)
    return float(carrying_value) * float(scenario["recovery_multiplier"])


def apply_restricted_assets(portfolio: dict, positions: list[dict], totals: dict) -> dict:
    """Annotate positions and compute accounting / investable / conservative NAVs.

    ``positions`` and ``totals`` come from ``compute_portfolio`` and are used read-only;
    the function returns an additive summary (it does not mutate NAV).
    """
    accounting_nav = float(totals.get("total_net_assets") or 0.0)
    restricted_rows = []
    restricted_value = 0.0
    explicit_carrying = 0.0
    for position in positions:
        declaration = match_declaration(position, portfolio)
        if declaration is None:
            continue
        carrying = float(position.get("market_value_base") or 0.0)
        restricted_value += carrying
        explicit_carrying += carrying
        conservative = recovery_value(carrying, declaration, "zero_recovery")
        # Position-level annotation (additive; does not alter NAV).
        position["restricted_declaration"] = {
            "isin": declaration.get("isin"),
            "symbol": declaration.get("symbol"),
            "status": declaration.get("status"),
            "reason": declaration.get("reason"),
            "tradability": declaration.get("tradability"),
            "liquidation_limitation": declaration.get("liquidation_limitation"),
            "recovery_scenarios": declaration.get("recovery_scenarios"),
            "source": declaration.get("source"),
        }
        position["restricted_nontradable"] = True
        restricted_rows.append(
            {
                "instrument_id": position.get("instrument_id"),
                "symbol": position.get("symbol") or declaration.get("symbol"),
                "isin": declaration.get("isin"),
                "status": declaration.get("status"),
                "carrying_value_base": round(carrying, 2),
                "zero_recovery_value_base": round(conservative, 2) if conservative is not None else None,
                "accounting_only": True,
            }
        )
    investable_nav = accounting_nav - restricted_value
    conservative_nav = accounting_nav - restricted_value  # restricted carried at zero by default
    return {
        "declarations": declarations(portfolio),
        "restricted_positions": restricted_rows,
        "restricted_value_base": round(restricted_value, 2),
        "accounting_nav": round(accounting_nav, 2),
        "investable_nav": round(investable_nav, 2),
        "conservative_recovery_adjusted_nav": round(conservative_nav, 2),
        "restricted_share_of_accounting_nav": round(restricted_value / accounting_nav, 6) if accounting_nav else None,
        "acknowledged_restricted_not_acquisition_failure": True,
        "note": (
            "Restricted assets are declared by the user (status/reason), preserved at their accounting "
            "carrying value, excluded from investable NAV and rebalancing, and carried at an explicit "
            "recovery scenario (default zero) for the conservative NAV. No probability is fabricated; "
            "scenarios are author-supplied multipliers. Acknowledged restricted exposure is distinct from "
            "an unexpected market-data acquisition failure."
        ),
    }
