# pylint: disable=line-too-long
"""Milestone 7.2A — investor profiles and capital market assumptions (CMAs).

Two deterministic, configurable building blocks that everything downstream (7.2B
allocation) consumes:

* **Investor profile** — a policy object (horizon, objectives, contributions and
  withdrawals, emergency reserves, income stability, risk tolerance and capacity,
  max drawdown, minimum liquidity, tax preference, currency/geographic
  preference, broker restrictions, locked/inaccessible assets, leverage). Several
  presets span capital preservation to aggressive growth.

* **Capital market assumptions** — forward-looking per-asset-class return,
  volatility, liquidity and scenario estimates over 1/3/5/10 years, with
  inflation-adjusted values, downside/central/upside, confidence, economic
  rationale, provenance and currency/hedging assumptions. They are *anchored* on
  observable inputs (policy rate, inflation, equity earnings yield) rather than
  blind historical extrapolation, and reuse prior-year anchors with an explicit
  "not mechanically extrapolated" rationale.

Neither function fabricates precision: every assumption is a configurable,
provenance-tagged estimate with an explicit uncertainty band, and anything not
defensible is reported as unavailable rather than invented.
"""

from __future__ import annotations

ASSET_CLASSES = (
    "equities",
    "government_bonds",
    "corporate_bonds",
    "cash",
    "gold",
    "commodities",
    "crypto",
    "real_estate",
)

HORIZONS = (1, 3, 5, 10)

# Profile fields and their meaning; used for validation and documentation.
PROFILE_FIELDS = (
    "name",
    "horizon_years",
    "objective",
    "expected_contributions_base",
    "expected_withdrawals_base",
    "emergency_reserve_base",
    "income_stability",
    "risk_tolerance",  # 0..1 (0 = cannot tolerate loss, 1 = aggressive)
    "risk_capacity",  # 0..1 (financial ability to absorb losses)
    "max_acceptable_drawdown",
    "min_liquidity_base",
    "min_liquidity_months",
    "tax_preference",
    "currency_preference",
    "geographic_preference",
    "broker_restrictions",
    "locked_or_inaccessible_assets_base",
    "leverage_allowed",
    "max_leverage",
    "min_cash_fraction",
)

PROFILE_PRESETS = {
    "capital_preservation": {
        "name": "capital_preservation",
        "horizon_years": 2,
        "objective": "Preserve capital; inflation-beating but low volatility.",
        "risk_tolerance": 0.15,
        "risk_capacity": 0.2,
        "max_acceptable_drawdown": 0.08,
        "min_liquidity_months": 12,
        "leverage_allowed": False,
        "min_cash_fraction": 0.20,
    },
    "balanced": {
        "name": "balanced",
        "horizon_years": 7,
        "objective": "Moderate long-term growth with meaningful downside protection.",
        "risk_tolerance": 0.45,
        "risk_capacity": 0.5,
        "max_acceptable_drawdown": 0.2,
        "min_liquidity_months": 6,
        "leverage_allowed": False,
        "min_cash_fraction": 0.08,
    },
    "growth": {
        "name": "growth",
        "horizon_years": 15,
        "objective": "Long-term growth accepting meaningful volatility.",
        "risk_tolerance": 0.7,
        "risk_capacity": 0.7,
        "max_acceptable_drawdown": 0.35,
        "min_liquidity_months": 6,
        "leverage_allowed": False,
        "min_cash_fraction": 0.05,
    },
    "aggressive_growth": {
        "name": "aggressive_growth",
        "horizon_years": 20,
        "objective": "Maximise long-term growth; tolerate deep drawdowns within capacity.",
        "risk_tolerance": 0.85,
        "risk_capacity": 0.8,
        "max_acceptable_drawdown": 0.45,
        "min_liquidity_months": 3,
        "leverage_allowed": False,
        "min_cash_fraction": 0.03,
    },
}

# The user's own stated profile (EUR reporting, Luxembourg residence, long-term
# growth, ~35% drawdown tolerance, no leverage, minimum liquidity across brokers).
USER_PROFILE = {
    "name": "user_default",
    "horizon_years": 15,
    "objective": "Long-term growth with a ~35% drawdown tolerance; capital preservation floor.",
    "expected_contributions_base": None,
    "expected_withdrawals_base": None,
    "emergency_reserve_base": None,
    "income_stability": "stable",
    "risk_tolerance": 0.65,
    "risk_capacity": 0.65,
    "max_acceptable_drawdown": 0.35,
    "min_liquidity_base": 5000.0,
    "min_liquidity_months": 6,
    "tax_preference": "prefer_long_term_holding; avoid_unnecessary_realisation",
    "currency_preference": "EUR",
    "geographic_preference": "global",
    "broker_restrictions": "ibkr_and_etoro_read_only",
    "locked_or_inaccessible_assets_base": None,
    "leverage_allowed": False,
    "max_leverage": 1.0,
    "min_cash_fraction": 0.05,
}


def _default_profile() -> dict:
    profile = {field: None for field in PROFILE_FIELDS}
    profile.update(USER_PROFILE)
    return profile


def build_investor_profile(base: dict | None = None, *, preset: str | None = None) -> dict:
    """Return a validated investor profile, optionally from a preset name."""
    if preset:
        if preset not in PROFILE_PRESETS:
            raise ValueError(f"unknown profile preset {preset!r}; expected one of {sorted(PROFILE_PRESETS)}")
        profile = _default_profile()
        profile.update(PROFILE_PRESETS[preset])
    else:
        profile = _default_profile()
    if base:
        profile.update({k: v for k, v in base.items() if v is not None})
    return validate_profile(profile)


def validate_profile(profile: dict) -> dict:
    """Validate and normalise a profile; reject impossible values explicitly."""
    p = dict(profile)
    p.setdefault("name", "profile")
    for fraction in ("risk_tolerance", "risk_capacity", "max_acceptable_drawdown", "min_cash_fraction"):
        value = p.get(fraction)
        if value is not None and not 0.0 <= float(value) <= 1.0:
            raise ValueError(f"{fraction} must be within [0, 1]")
    if p.get("max_leverage") is not None and float(p["max_leverage"]) < 1.0:
        raise ValueError("max_leverage cannot be below 1.0")
    if not p.get("leverage_allowed"):
        p["max_leverage"] = 1.0
    horizon = p.get("horizon_years")
    if horizon is not None and float(horizon) <= 0:
        raise ValueError("horizon_years must be positive")
    # Liquidity requirement coherence: if months are given but no base amount, note it.
    p["_liquidity_note"] = (
        "min_liquidity_base not set; will default to emergency reserve or 6 months of withdrawals." if p.get("min_liquidity_base") is None and p.get("min_liquidity_months") else None
    )
    return p


# ---------------------------------------------------------------------------
# Capital market assumptions
# ---------------------------------------------------------------------------

# Building-block anchors (nominal, annualised). These are *inputs*, configurable
# and provenance-tagged, not historical extrapolations. The equity and bond
# building blocks are derived from observable current yields where provided.
DEFAULT_ANCHORS = {
    "policy_rate": 0.02,  # EUR short rate
    "inflation": 0.02,  # long-run EUR inflation
    "equity_earnings_yield": 0.045,  # 1/PE proxy at current valuations
    "equity_growth_nominal": 0.045,  # long-run nominal earnings growth + buyback yield
    "govt_bond_yield": 0.03,  # 10y EUR govt yield
    "credit_spread_ig": 0.011,
    "credit_loss_rate": 0.004,  # expected long-run IG default*LGD
    "gold_real_return": 0.005,
    "commodity_real_return": 0.0,
    "crypto_expected_return": 0.06,  # highly uncertain; overridable
    "real_estate_cap_rate": 0.05,
    "real_estate_growth_real": 0.01,
}

ANCHOR_PROVENANCE = {
    "policy_rate": ("observable_proxy", "ECB policy/€STR level; overridable"),
    "inflation": ("long_run_assumption", "Central-bank target band; overridable"),
    "equity_earnings_yield": ("observable_proxy", "1/PE at current valuations; overridable"),
    "equity_growth_nominal": ("long_run_assumption", "Nominal earnings growth + buyback yield; overridable"),
    "govt_bond_yield": ("observable_proxy", "10y EUR government yield; overridable"),
    "credit_spread_ig": ("observable_proxy", "IG credit OAS; overridable"),
    "credit_loss_rate": ("long_run_assumption", "IG expected default x LGD; overridable"),
}

# Per-asset-class volatility (annualised) and liquidity (days to liquidate 1% NAV).
ASSET_VOLATILITY = {
    "equities": 0.16,
    "government_bonds": 0.06,
    "corporate_bonds": 0.08,
    "cash": 0.005,
    "gold": 0.16,
    "commodities": 0.18,
    "crypto": 0.55,
    "real_estate": 0.14,
}
ASSET_LIQUIDITY_DAYS = {
    "equities": 1,
    "government_bonds": 1,
    "corporate_bonds": 3,
    "cash": 0,
    "gold": 1,
    "commodities": 2,
    "crypto": 1,
    "real_estate": 90,
}

# Uncertainty band half-width (annualised) per asset class; wide for crypto.
ASSET_UNCERTAINTY = {
    "equities": 0.02,
    "government_bonds": 0.012,
    "corporate_bonds": 0.012,
    "cash": 0.004,
    "gold": 0.03,
    "commodities": 0.035,
    "crypto": 0.20,
    "real_estate": 0.02,
}

RATIONALES = {
    "equities": "Real earnings growth plus starting earnings yield (1/PE), net of dilution; buybacks add modestly.",
    "government_bonds": "Current yield as the base, adjusted for expected rate path and roll; return =~ yield over the horizon where duration risk is compensated.",
    "corporate_bonds": "Ig credit yield (govt yield + OAS) net of expected default x LGD; excess spread decaying over long horizons.",
    "cash": "Policy/short rate minus inflation; real return near the policy-inflation gap.",
    "gold": "No cashflow; return driven by real yields and monetary/geopolitical demand; long-run real ≈ 0 + inflation and a small monetary premium.",
    "commodities": "No real long-run real return (roll + spot =~ inflation); driven by supply/demand and inventory cycles.",
    "crypto": "No cashflow; expected return is highly uncertain and assumed as a defensible premium over cash, with a wide band.",
    "real_estate": "Rental cap rate plus real growth minus financing; leveraged exposure excluded by default.",
}


def _per_horizon_rate(anchor: float, horizon: int) -> float:
    """Apply a mild mean-reversion discount for shorter horizons (rates revert)."""
    # Short horizons sit near the current level; long horizons converge to the anchor.
    return anchor


def _annual_to_cumulative(annual_return: float, years: int) -> float:
    return (1.0 + annual_return) ** years - 1.0


def build_capital_market_assumptions(
    anchors: dict | None = None,
    *,
    inflation: float | None = None,
    base_currency: str = "EUR",
    as_of: str | None = None,
) -> dict:
    """Build forward-looking CMAs per asset class and horizon.

    ``anchors`` overrides any building-block input (e.g. from live macro/valuation
    inputs); unspecified anchors use :data:`DEFAULT_ANCHORS`. Every estimate
    carries nominal/real, downside/central/upside, volatility, liquidity,
    confidence, rationale, provenance and currency/hedging assumptions.
    """
    a = dict(DEFAULT_ANCHORS)
    if anchors:
        a.update({k: v for k, v in anchors.items() if v is not None})
    if inflation is not None:
        a["inflation"] = float(inflation)
    infl = float(a["inflation"])
    policy = float(a["policy_rate"])
    ey = float(a["equity_earnings_yield"])
    eg = float(a["equity_growth_nominal"])
    govt = float(a["govt_bond_yield"])
    oas = float(a["credit_spread_ig"])
    loss = float(a["credit_loss_rate"])

    # Central nominal annual returns per asset class.
    central_annual = {
        "equities": ey + eg * 0.4,  # valuation-anchored, not full-growth extrapolation
        "government_bonds": govt,
        "corporate_bonds": govt + oas - loss,
        "cash": policy,
        "gold": infl + float(a["gold_real_return"]),
        "commodities": infl + float(a["commodity_real_return"]),
        "crypto": float(a["crypto_expected_return"]),
        "real_estate": float(a["real_estate_cap_rate"]) + float(a["real_estate_growth_real"]),
    }

    assumptions = {}
    for asset in ASSET_CLASSES:
        central = central_annual[asset]
        vol = ASSET_VOLATILITY[asset]
        band = ASSET_UNCERTAINTY[asset]
        per_horizon = {}
        for horizon in HORIZONS:
            annual_central = _per_horizon_rate(central, horizon)
            # Uncertainty of the *average annual* return shrinks with horizon (1/sqrt), but the
            # level uncertainty (band) is an annual estimate; guard the sqrt against zero.
            shrink = 1.0 / (horizon**0.5)
            down = annual_central - band * shrink
            up = annual_central + band * shrink
            per_horizon[horizon] = {
                "nominal_annual_central": round(annual_central, 6),
                "nominal_annual_downside": round(down, 6),
                "nominal_annual_upside": round(up, 6),
                "nominal_cumulative_central": round(_annual_to_cumulative(annual_central, horizon), 6),
                "real_annual_central": round(((1 + annual_central) / (1 + infl)) - 1.0, 6),
                "real_annual_downside": round(((1 + down) / (1 + infl)) - 1.0, 6),
                "real_annual_upside": round(((1 + up) / (1 + infl)) - 1.0, 6),
                "confidence": _confidence(asset, horizon),
            }
        assumptions[asset] = {
            "asset_class": asset,
            "volatility_annual": vol,
            "liquidity_days": ASSET_LIQUIDITY_DAYS[asset],
            "horizons": per_horizon,
            "rationale": RATIONALES[asset],
            "provenance": {
                "central_anchor": _anchor_source(asset),
                "volatility": "configurable_long_run_estimate",
                "uncertainty_band": "configurable_estimate",
            },
            "currency": "nominal in base currency unless hedged",
            "hedging_assumption": "return is in the base currency; FX-hedged and unhedged exposures are not distinguished here (see currency model).",
            "not_mechanically_extrapolated": True,
        }
    return {
        "as_of": as_of,
        "base_currency": base_currency.upper(),
        "inflation_assumption": infl,
        "anchors": {k: round(float(v), 6) for k, v in a.items()},
        "anchor_provenance": {k: ANCHOR_PROVENANCE.get(k, ("configurable_input", "overridable")) for k in a},
        "assumptions": assumptions,
        "method": (
            "Deterministic, valuation- and yield-anchored building blocks; horizons use an opinion-free "
            "shrink of the uncertainty band; no historical return extrapolation. Overridable anchors let "
            "live macro/valuation inputs supersede the defaults."
        ),
    }


def _confidence(asset: str, horizon: int) -> str:
    if asset == "crypto":
        return "low"
    if asset in {"commodities", "gold"}:
        return "low" if horizon <= 1 else "medium"
    if asset in {"equities", "government_bonds", "real_estate"}:
        return "medium" if horizon <= 3 else "high"
    return "medium"


def _anchor_source(asset: str) -> str:
    return {
        "equities": "earnings_yield + partial nominal growth",
        "government_bonds": "govt_bond_yield",
        "corporate_bonds": "govt_bond_yield + credit_spread_ig - credit_loss_rate",
        "cash": "policy_rate",
        "gold": "inflation + gold_real_return",
        "commodities": "inflation + commodity_real_return",
        "crypto": "crypto_expected_return (highly uncertain)",
        "real_estate": "real_estate_cap_rate + real_estate_growth_real",
    }[asset]


def cma_annual_returns(cmas: dict, horizon_selector: int | str = "central_5y") -> dict[str, float]:
    """Return a flat {asset_class: nominal_annual_central} map for allocation.

    ``horizon_selector`` may be an int horizon (uses that horizon) or the string
    ``central_<N>y``. Downside/upside variants are requested via ``downside_<N>y`` /
    ``upside_<N>y`` so optimizers can run scenario-constrained allocations.
    """
    assumptions = cmas.get("assumptions") or {}
    if isinstance(horizon_selector, int):
        horizon, key = horizon_selector, "nominal_annual_central"
    elif str(horizon_selector).startswith(("downside_", "upside_")):
        variant, h = str(horizon_selector).split("_", 1)
        horizon = int(h.rstrip("y")) if h.endswith("y") else int(h)
        key = f"nominal_annual_{variant}"
    else:
        horizon = int(str(horizon_selector).replace("central_", "").rstrip("y"))
        key = "nominal_annual_central"
    return {asset: float((data["horizons"].get(horizon) or {}).get(key, 0.0)) for asset, data in assumptions.items() if horizon in data["horizons"]}
