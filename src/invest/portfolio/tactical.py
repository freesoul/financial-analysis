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
    covariance_model: dict | None = None,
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

    # Ex-ante tracking error under the shared covariance model (when provided), so the
    # "tracking error" cap and downstream revalidation use a real covariance, not only L1.
    ex_ante_te = None
    if covariance_model is not None:
        from .allocation_sim import model_tracking_error  # local import

        ex_ante_te = model_tracking_error(tactical, base, covariance_model)
        ex_ante_te["l1_idioms_tracking_error"] = round(tracking_error, 6)
        ex_ante_te["capped_on_l1"] = over_cap

    return {
        "strategic_weights": {a: round(base[a], 6) for a in ASSET_ORDER},
        "tactical_weights": {a: round(tactical[a], 6) for a in ASSET_ORDER},
        "adjustments": adjustments,
        "tracking_error_vs_strategic": round(tracking_error, 6),
        "ex_ante_tracking_error": ex_ante_te,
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


# ---------------------------------------------------------------------------
# Condition -> tactical signal transformation (documented, provenance-tagged)
# ---------------------------------------------------------------------------

# Each rule documents its economic transmission mechanism and how the observation maps to a
# signal score in [-1, 1]. Signals are positive in the direction that favours the tilt the
# tactical overlay applies (e.g. credit_stress positive -> raise cash / cut corporate bonds).

_BAND_SEVERITY = {"low": 0.0, "benign": 0.0, "normal": 0.1, "moderate": 0.4, "elevated": 0.65, "high": 0.85, "severe": 1.0, "extreme": 1.0}


def _num(value):
    """Extract a numeric observation value from a conditions summary dict or scalar."""
    if value is None:
        return None
    if isinstance(value, dict):
        return value.get("value")
    return value


def _credit_stress_signal(macro: dict) -> dict | None:
    us = macro.get("us") or {}
    credit = us.get("credit_and_lending") or {}
    hy = _num(credit.get("hy_oas"))
    ig = _num(credit.get("ig_oas"))
    if hy is None and ig is None:
        return None
    # HY OAS percentile-ish mapping: <3 tight, 3-4 normal, 4-6 widening, >6 stressed.
    score = 0.0
    evidence = []
    if hy is not None:
        evidence.append(f"HY OAS {hy:.2f}%")
        score = _clip((hy - 3.5) / 4.0, -0.6, 1.0)
    if ig is not None:
        evidence.append(f"IG OAS {ig:.2f}%")
        score = max(score, _clip((ig - 1.2) / 2.5, -0.5, 1.0))
    return _signal(score, confidence=0.7 if hy is not None else 0.5, evidence="US credit spreads: " + ", ".join(evidence), expected_duration_months=3, reversal="spreads normalise toward long-run OAS")


def _rate_cycle_signal(macro: dict) -> dict | None:
    us = macro.get("us") or {}
    yc = us.get("yield_curve_and_real_rates") or {}
    slope = _num(yc.get("slope_10y_2y"))
    real = _num(yc.get("ten_year_real_yield"))
    if slope is None and real is None:
        return None
    evidence = []
    # An inverted/flattening curve (low slope) signals late-cycle -> defensive (positive stress
    # toward bonds/cash). A steep curve signals expansion.
    score = 0.0
    if slope is not None:
        evidence.append(f"10y-2y slope {slope:+.2f}%")
        score = _clip(-(slope - 0.6) / 1.2, -0.7, 0.8)  # inverted (negative) -> defensive
    if real is not None:
        evidence.append(f"10y real yield {real:.2f}%")
        # Rising real yields pressure long duration; treat high real yield as mildly defensive.
        score = _clip(0.5 * score + 0.5 * _clip((real - 1.0) / 2.0, -0.5, 0.6), -0.8, 0.8)
    return _signal(score, confidence=0.6, evidence="US yield curve/real rates: " + ", ".join(evidence), expected_duration_months=6, reversal="curve steepens / real yields fall")


def _inflation_regime_signal(macro: dict) -> dict | None:
    us = macro.get("us") or {}
    infl = us.get("inflation") or {}
    core = _num(infl.get("core_cpi_yoy"))
    head = _num(infl.get("headline_cpi_yoy"))
    if core is None and head is None:
        return None
    value = core if core is not None else head
    evidence = [f"core CPI YoY {core:.2f}%" if core is not None else f"headline CPI YoY {head:.2f}%"]
    # Above-target (2%) inflation favours real assets (gold/commodities) and cash/duration caution.
    score = _clip((value - 2.0) / 2.5, -0.8, 1.0)
    return _signal(score, confidence=0.65, evidence="Inflation: " + ", ".join(evidence), expected_duration_months=6, reversal="inflation converges to target")


def _risk_appetite_signal(risk_panels: dict, macro: dict) -> dict | None:
    if not risk_panels:
        return None
    recession = risk_panels.get("recession_risk_6m")
    fstress = risk_panels.get("financial_system_stress")
    rec_band = recession.get("band") if isinstance(recession, dict) else recession
    stress_band = fstress.get("band") if isinstance(fstress, dict) else fstress
    sev_rec = _BAND_SEVERITY.get(str(rec_band).lower()) if rec_band else None
    sev_stress = _BAND_SEVERITY.get(str(stress_band).lower()) if stress_band else None
    if sev_rec is None and sev_stress is None:
        return None
    # Risk appetite is POSITIVE when conditions are benign (favours equities); negative when
    # recession/stress elevated. The overlay applies a positive score to raise equity risk.
    sev = max([v for v in (sev_rec, sev_stress) if v is not None], default=0.0)
    score = _clip(0.2 - sev, -0.9, 0.3)  # benign -> slight positive; elevated -> strongly negative
    return _signal(
        score,
        confidence=0.7,
        evidence=f"Recession risk (6m) {rec_band}, financial stress {stress_band}",
        expected_duration_months=3,
        reversal="recession indicators ease and financial stress falls",
    )


def _valuation_signal(cmas: dict | None) -> dict | None:
    if not cmas:
        return None
    acq = (cmas.get("acquisition") or {}).get("inputs") or {}
    ey = (acq.get("equity_earnings_yield") or {}).get("value")
    if ey is None:
        return None
    # Low earnings yield (high valuations) -> positive valuation_stretch (defensive tilt).
    score = _clip((0.05 - ey) / 0.02, -0.8, 0.9)
    return _signal(
        score,
        confidence=0.5 if (acq.get("equity_earnings_yield") or {}).get("data_class") == "assumption" else 0.6,
        evidence=f"Equity earnings yield {ey:.3f}",
        expected_duration_months=6,
        reversal="valuations normalise",
    )


def _geopolitical_signal(events: dict | None) -> dict | None:
    if not events:
        return None
    status = str(events.get("status") or "").lower()
    age = events.get("event_age_months")
    if not status and age is None:
        return None
    # Active/ongoing event with recent age -> positive geopolitical risk (defensive tilt).
    severity = 0.5 if status in {"active", "ongoing"} else 0.2
    if isinstance(age, (int, float)) and age < 6:
        severity = min(1.0, severity + 0.2)
    return _signal(severity, confidence=0.5, evidence=f"Geopolitical event status {status or 'unknown'}, age {age} months", expected_duration_months=3, reversal="event resolution/de-escalation")


def conditions_to_signals(
    conditions: dict | None,
    *,
    cmas: dict | None = None,
    previous_signals: dict | None = None,
    hysteresis: float = 0.10,
    persistence: float = 0.5,
) -> dict:
    """Transform M3 macro/risk/valuation conditions into tactical signal readings.

    For each signal: ``score`` in [-1,1], ``confidence``, ``evidence`` (the actual
    observations), ``source`` (which condition block), ``transmission`` (economic
    mechanism), ``available`` (False when data absent vs a genuine neutral 0), and
    ``status`` (``active`` / ``neutral`` / ``unavailable``). Hysteresis prevents small
    flips; persistence blends with ``previous_signals`` (0.5 = half-step toward the new
    reading) to avoid churn. Neutral is only reported when evidence exists but is
    genuinely balanced; missing data is ``unavailable``, not neutral.
    """
    conditions = conditions or {}
    macro = conditions.get("macro_conditions") or conditions.get("macro") or {}
    risk_panels = conditions.get("risk_panels") or {}
    events = conditions.get("event_duration") or conditions.get("events")
    cmas = cmas or conditions.get("_cmas")

    raw = {
        "credit_stress": _credit_stress_signal(macro),
        "rate_cycle": _rate_cycle_signal(macro),
        "inflation_regime": _inflation_regime_signal(macro),
        "equity_risk_appetite": _risk_appetite_signal(risk_panels, macro),
        "valuation_stretch": _valuation_signal(cmas),
        "geopolitical_risk": _geopolitical_signal(events),
    }
    transmission = {
        "credit_stress": "Wider credit spreads raise the cost of corporate refinancing and predict equity drawdowns; the overlay raises cash and cuts corporate bonds.",
        "rate_cycle": "An inverted/late-cycle curve predicts slowing growth and favours duration and cash; a steep curve favours equities.",
        "inflation_regime": "Above-target inflation erodes nominal bonds and favours real assets (gold/commodities) and short duration.",
        "equity_risk_appetite": "Recession and financial-stress indicators lead equity drawdowns; benign conditions favour equity risk.",
        "valuation_stretch": "High starting valuations predict lower forward returns and deeper drawdowns, justifying a defensive tilt.",
        "geopolitical_risk": "Active geopolitical events raise risk premia and safe-haven demand; the overlay raises gold/cash and trims equities.",
    }
    previous = previous_signals or {}
    out = {}
    for name, reading in raw.items():
        prev = previous.get(name) or {}
        prev_score = float(prev.get("score", 0.0)) if prev.get("available", True) else 0.0
        if reading is None:
            out[name] = {
                "score": 0.0,
                "confidence": 0.0,
                "evidence": "unavailable: required condition data absent",
                "source": "conditions",
                "transmission": transmission.get(name),
                "available": False,
                "status": "unavailable",
                "expected_duration_months": None,
                "reversal_conditions": None,
            }
            continue
        score = float(reading.get("score", 0.0))
        # Hysteresis: ignore changes smaller than `hysteresis` from the previous reading.
        if abs(score - prev_score) < hysteresis:
            score = prev_score
        # Persistence: partial step toward the new reading.
        score = persistence * score + (1.0 - persistence) * prev_score
        status = "active" if abs(score) >= hysteresis else "neutral"
        out[name] = {
            "score": round(_clip(score, -1.0, 1.0), 4),
            "confidence": reading.get("confidence", 0.0),
            "evidence": reading.get("evidence"),
            "source": "conditions",
            "transmission": transmission.get(name),
            "available": True,
            "status": status,
            "expected_duration_months": reading.get("expected_duration_months"),
            "reversal_conditions": reading.get("reversal"),
            "previous_score": round(prev_score, 4),
        }
    available = [n for n, r in out.items() if r["available"]]
    active = [n for n, r in out.items() if r["status"] == "active"]
    return {
        "signals": out,
        "summary": {
            "available_signals": available,
            "active_signals": active,
            "unavailable_signals": [n for n, r in out.items() if not r["available"]],
            "neutral_but_available": [n for n, r in out.items() if r["available"] and r["status"] == "neutral"],
        },
        "hysteresis": hysteresis,
        "persistence": persistence,
        "note": "Signals are derived from M3 conditions with documented transmission; missing data is unavailable (not a neutral zero); hysteresis and persistence damp churn.",
    }
