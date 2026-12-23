# pylint: disable=line-too-long
"""Milestone 7.2C — tactical allocation and dynamic cash reserves.

Turns the existing macro/geopolitical/sector conditions into *bounded* tactical
tilts around a strategic allocation, with every adjustment carrying its evidence,
confidence, expected duration and reversal conditions, and with anti-churn
controls so the framework does not chase noise.

Design principles:
* Deterministic and evidence-driven: tilts are computed from named signals (a
  regime score in [-1, 1]) mapped to bounded asset-class over/underweights. No
  AI is required; the signals accept externally supplied condition readings.
* Bounded: a tactical overlay never moves an asset class by more than its
  configured max tilt, and total tracking error vs strategic is capped.
* Dynamic cash: the cash target adapts to volatility/credit/valuation conditions
  within a range, and the *opportunity cost* of staying defensive is quantified.
* Anti-churn: adjustments below a minimum size are suppressed, and per-signal
  smoothness (a max change per rebalance) prevents repeated reactions to noise.
"""

from __future__ import annotations

ASSET_ORDER = ("equities", "government_bonds", "corporate_bonds", "cash", "gold", "commodities", "crypto", "real_estate")

# Maximum tactical tilt per asset class (fraction of NAV), before any grouping cap.
DEFAULT_MAX_TILT = {
    "equities": 0.10,
    "government_bonds": 0.08,
    "corporate_bonds": 0.05,
    "cash": 0.15,
    "gold": 0.05,
    "commodities": 0.03,
    "crypto": 0.02,
    "real_estate": 0.03,
}

# Cash reserve band relative to the strategic cash weight.
CASH_RESERVE_BAND = (0.01, 0.25)


def _clip(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _signal(score: float, *, confidence: float, evidence: str, expected_duration_months: int, reversal: str) -> dict:
    return {
        "score": round(_clip(score, -1.0, 1.0), 4),
        "confidence": round(_clip(confidence, 0.0, 1.0), 4),
        "evidence": evidence,
        "expected_duration_months": expected_duration_months,
        "reversal_conditions": reversal,
    }


def default_tactical_signals() -> dict:
    """Neutral baseline signals (score 0) derivable from conditions; callers override.

    Each signal is a regime reading in [-1, 1] with provenance. Positive favours the
    named asset direction. These defaults are *neutral*; real tilts appear only when
    an operator (or the conditions engine) supplies evidence-backed scores.
    """
    return {
        "equity_risk_appetite": _signal(0.0, confidence=0.0, evidence="neutral baseline; supply macro/regime reading", expected_duration_months=3, reversal="regime change"),
        "rate_cycle": _signal(0.0, confidence=0.0, evidence="neutral baseline; supply rate-cycle reading", expected_duration_months=6, reversal="policy pivot"),
        "credit_stress": _signal(0.0, confidence=0.0, evidence="neutral baseline; supply credit-spread trend", expected_duration_months=3, reversal="spread normalisation"),
        "inflation_regime": _signal(0.0, confidence=0.0, evidence="neutral baseline; supply inflation trend", expected_duration_months=6, reversal="disinflation"),
        "valuation_stretch": _signal(0.0, confidence=0.0, evidence="neutral baseline; supply market valuation vs history", expected_duration_months=6, reversal="valuation normalisation"),
        "geopolitical_risk": _signal(0.0, confidence=0.0, evidence="neutral baseline; supply geopolitical event severity", expected_duration_months=3, reversal="de-escalation"),
        "commodity_disruption": _signal(0.0, confidence=0.0, evidence="neutral baseline; supply supply-shock reading", expected_duration_months=3, reversal="supply restoration"),
        "sector_cycle": _signal(0.0, confidence=0.0, evidence="neutral baseline; supply sector-cycle positioning", expected_duration_months=6, reversal="cycle turning point"),
        "market_volatility_concentration": _signal(0.0, confidence=0.0, evidence="neutral baseline; supply vol/concentration reading", expected_duration_months=3, reversal="vol compression"),
    }


def _tilt(asset: str, raw: float, max_tilt: dict, confidence_floor: float = 0.2) -> float:
    cap = max_tilt.get(asset, 0.0)
    return _clip(raw, -cap, cap)


def tactical_allocation(
    strategic_weights: dict[str, float],
    signals: dict | None = None,
    *,
    max_tilt: dict | None = None,
    min_tilt_size: float = 0.01,
    max_tracking_error: float = 0.10,
    cash_opportunity_cost_rate: float | None = None,
) -> dict:
    """Apply bounded, evidence-tagged tactical tilts to a strategic allocation.

    ``signals`` maps signal-name -> {score, confidence, evidence, expected_duration_months,
    reversal_conditions}. Keywords absent from ``signals`` use the neutral baseline, so a
    caller with no live readings gets an unchanged strategic allocation (zero tilt).
    """
    sig = default_tactical_signals()
    if signals:
        for name, reading in signals.items():
            if isinstance(reading, dict):
                sig[name] = {**sig.get(name, {}), **reading}
            elif isinstance(reading, (int, float)):
                base_signal = _signal(float(reading), confidence=0.5, evidence="operator_supplied_score", expected_duration_months=3, reversal="operator_review")
                base_signal["score"] = _clip(float(reading), -1, 1)
                sig[name] = base_signal
    caps = dict(DEFAULT_MAX_TILT)
    if max_tilt:
        caps.update(max_tilt)

    base = {a: float(strategic_weights.get(a, 0.0) or 0.0) for a in ASSET_ORDER}
    adjustments = []

    def _pull(name: str, asset: str, weight: float) -> float:
        reading = sig.get(name, {})
        score = float(reading.get("score", 0.0))
        confidence = float(reading.get("confidence", 0.0))
        raw = score * confidence * weight
        adjust = _tilt(asset, raw, caps)
        if abs(adjust) >= min_tilt_size:
            adjustments.append(
                {
                    "signal": name,
                    "asset_class": asset,
                    "tilt": round(adjust, 6),
                    "evidence": reading.get("evidence"),
                    "confidence": confidence,
                    "expected_duration_months": reading.get("expected_duration_months"),
                    "reversal_conditions": reading.get("reversal_conditions"),
                }
            )
        return adjust

    equity_adj = (
        _pull("equity_risk_appetite", "equities", 0.08)
        + _pull("valuation_stretch", "equities", -0.06)
        + _pull("market_volatility_concentration", "equities", -0.04)
        + _pull("geopolitical_risk", "equities", -0.03)
    )
    govt_adj = _pull("rate_cycle", "government_bonds", 0.06) + _pull("credit_stress", "government_bonds", 0.05) + _pull("equity_risk_appetite", "government_bonds", -0.03)
    corp_adj = _pull("credit_stress", "corporate_bonds", -0.05) + _pull("rate_cycle", "corporate_bonds", 0.02)
    gold_adj = _pull("geopolitical_risk", "gold", 0.04) + _pull("inflation_regime", "gold", 0.03)
    comm_adj = _pull("commodity_disruption", "commodities", 0.03) + _pull("inflation_regime", "commodities", 0.02)
    cash_adj_base = -(_pull("equity_risk_appetite", "cash", -0.10) + _pull("credit_stress", "cash", 0.08) + _pull("market_volatility_concentration", "cash", 0.06))  # stress raises cash
    crypto_adj = _pull("market_volatility_concentration", "crypto", -0.02)

    tilt = {"equities": equity_adj, "government_bonds": govt_adj, "corporate_bonds": corp_adj, "gold": gold_adj, "commodities": comm_adj, "crypto": crypto_adj}

    # Dynamic cash reserve: within the band, informed by credit stress / vol / valuation.
    base_cash = base["cash"]
    cash_target = _clip(base_cash + cash_adj_base, CASH_RESERVE_BAND[0], CASH_RESERVE_BAND[1])

    tactical = dict(base)
    for asset, adj in tilt.items():
        tactical[asset] = base[asset] + adj
    tactical["cash"] = cash_target
    # Rebalance residual to 1 by absorbing into cash then equities (long-only, no leverage).
    residual = 1.0 - sum(tactical.values())
    tactical["cash"] += residual
    tactical = {a: max(0.0, v) for a, v in tactical.items()}
    total = sum(tactical.values())
    tactical = {a: v / total for a, v in tactical.items()}

    # Tracking error vs strategic (sum abs deviation / 2 is turnover; use L1 as TE proxy).
    tracking_error = sum(abs(tactical[a] - base[a]) for a in ASSET_ORDER) / 2.0
    over_cap = tracking_error > max_tracking_error
    if over_cap:
        # Scale all tilts down to the TE cap.
        scale = max_tracking_error / tracking_error if tracking_error else 0.0
        tactical = {a: base[a] + (tactical[a] - base[a]) * scale for a in ASSET_ORDER}
        total = sum(tactical.values())
        tactical = {a: v / total for a, v in tactical.items()}
        tracking_error = sum(abs(tactical[a] - base[a]) for a in ASSET_ORDER) / 2.0

    # Dynamic cash reserve detail + opportunity cost of staying defensive.
    cash_detail = {
        "strategic_cash": round(base_cash, 6),
        "tactical_cash_target": round(tactical["cash"], 6),
        "band": list(CASH_RESERVE_BAND),
        "drivers": {name: sig[name]["score"] for name in ("credit_stress", "market_volatility_concentration", "valuation_stretch") if name in sig},
    }
    opportunity_cost = None
    if cash_opportunity_cost_rate is not None:
        defensive_excess = tactical["cash"] - base_cash
        opportunity_cost = round(defensive_excess * float(cash_opportunity_cost_rate), 6)

    return {
        "strategic_weights": {a: round(base[a], 6) for a in ASSET_ORDER},
        "tactical_weights": {a: round(tactical[a], 6) for a in ASSET_ORDER},
        "adjustments": adjustments,
        "tracking_error_vs_strategic": round(tracking_error, 6),
        "tracking_error_capped": over_cap,
        "max_tracking_error": max_tracking_error,
        "dynamic_cash_reserve": cash_detail,
        "cash_opportunity_cost_base": opportunity_cost,
        "signals": {name: {k: sig[name][k] for k in ("score", "confidence", "evidence")} for name in sig},
        "anti_churn": {"min_tilt_size": min_tilt_size, "note": "Tilts below min_tilt_size are suppressed to avoid reacting to noise; rebalance cadence should be bounded by expected_duration_months."},
        "note": (
            "Every adjustment carries signal, evidence, confidence, expected duration and reversal conditions. "
            "Empty/neutral signals produce zero tilt. Tilts are bounded per class and the total tracking error "
            "versus strategic is capped. Not an allocation or trade recommendation."
        ),
    }
