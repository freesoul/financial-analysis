# pylint: disable=cell-var-from-loop,consider-using-enumerate,expression-not-assigned,import-outside-toplevel,line-too-long,missing-function-docstring,redefined-outer-name,too-many-arguments,too-many-branches,too-many-locals,too-many-return-statements,too-many-statements,unused-argument,use-maxsplit-arg
"""Milestone 7.3A-2 — forward-looking investment-return scenarios (conditional).

Translates an independent DCF valuation into conditional investment-return scenarios over
1, 3, 5 and 10 years.  The engine is intentionally conservative about what it can claim:

* A discount to intrinsic value does **not** imply an equal expected annual return; valuation
  convergence is an explicit, configurable assumption, never a default of 100%.
* The fundamental component is derived from the DCF free-cash-flow-per-share against today's
  price (already net of reinvestment, capex, working capital and taxes), so growth,
  reinvestment, buybacks, buyback/dilution effects embedded in the forecast and terminal value
  are not double-counted.
* Convergence is applied to the *valuation gap* only, producing multiple expansion / contraction
  that is reported separately from the fundamental return.
* Scenario returns are unweighted: no probabilities are invented.  When no credible valuation
  exists the engine returns an explicit refusal (never a fabricated point forecast).

The output is plain JSON-serialisable data and contains no randomness.
"""

from __future__ import annotations

import math

HORIZONS = (1, 3, 5, 10)
# Convergence assumptions: the fraction of the current valuation gap realised over the horizon.
# ``persistent`` keeps the valuation gap open (no convergence); ``contraction`` assumes the
# market stays at a discount, i.e. the gap widens if the intrinsic value grows.
CONVERGENCE_CASES = {
    "full": {"label": "Full convergence", "fraction": 1.0},
    "partial": {"label": "Partial convergence (half of the gap)", "fraction": 0.5},
    "persistent": {"label": "Persistent undervaluation (gap unchanged)", "fraction": 0.0},
    "contraction": {"label": "Further multiple contraction (discount widens)", "fraction": -0.5},
}

# Bounded expected-return safeguards for downstream sizing.
DEFAULT_MAX_EXPECTED_RETURN = 0.40
DEFAULT_MIN_EXPECTED_RETURN = -0.60
# Maximum hard cap on the fundamental FCF/share return contribution; a DCF with an implausibly
# high implied yield is treated as unreliable rather than trusted as a high expected return.
FUNDAMENTAL_RETURN_SANITY_CAP = 0.60


def _num(value):
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


# --- Canonical expected-return basis classification (Milestone 7.4 WP7) ---
# One authoritative vocabulary used by expected returns, the decision engine and the
# counterfactuals, so a price-only return can never silently compete with a total
# shareholder return.  Cash is deliberately separate: it is a funding asset, not an
# estimate competing with company returns.
RETURN_BASIS_VERIFIED_TOTAL = "verified_total_return"
RETURN_BASIS_CONDITIONAL_TOTAL = "conditional_total_return"
RETURN_BASIS_PRICE_ONLY = "price_only_return"
RETURN_BASIS_STRATEGIC = "strategic_asset_class_baseline"
RETURN_BASIS_GENERIC = "generic_market_baseline"
RETURN_BASIS_MISSING = "missing"
RETURN_BASIS_CASH = "cash"
CANONICAL_RETURN_BASES = (
    RETURN_BASIS_VERIFIED_TOTAL,
    RETURN_BASIS_CONDITIONAL_TOTAL,
    RETURN_BASIS_PRICE_ONLY,
    RETURN_BASIS_STRATEGIC,
    RETURN_BASIS_GENERIC,
    RETURN_BASIS_MISSING,
    RETURN_BASIS_CASH,
)
# Compatibility groups: verified and conditional totals both include distributions
# (conditional is flagged), so they describe the same economic quantity.  Price-only
# excludes distributions and is therefore incompatible with either total-return form.
RETURN_BASIS_GROUPS = {
    RETURN_BASIS_VERIFIED_TOTAL: "total_return",
    RETURN_BASIS_CONDITIONAL_TOTAL: "total_return",
    RETURN_BASIS_PRICE_ONLY: "price_only",
    RETURN_BASIS_STRATEGIC: RETURN_BASIS_STRATEGIC,
    RETURN_BASIS_GENERIC: RETURN_BASIS_GENERIC,
    RETURN_BASIS_MISSING: RETURN_BASIS_MISSING,
    RETURN_BASIS_CASH: RETURN_BASIS_CASH,
}


def canonical_return_basis(row: dict | None) -> str:
    """Map any expected-return row to the canonical basis vocabulary.

    Accepts the legacy shapes in circulation (``return_basis`` strings,
    ``total_return_conditional``, ``basis``, ``company_specific``,
    ``distribution_available``/``distribution_basis``) as well as rows that already
    carry a canonical name.  A missing rate is always ``missing`` — never zero and
    never re-labelled by a stale basis string.  Cash rows stay ``cash``.
    """
    if not row or not isinstance(row, dict):
        return RETURN_BASIS_MISSING
    basis = str(row.get("basis") or "")
    return_basis = str(row.get("return_basis") or row.get("canonical_return_basis") or "")
    combined = f"{basis} {return_basis}".lower()
    if basis == RETURN_BASIS_CASH or return_basis == RETURN_BASIS_CASH or row.get("is_cash"):
        return RETURN_BASIS_CASH
    rate = None
    for key in ("expected_return", "expected_return_annual", "cagr_central", "total_return_central"):
        rate = _num(row.get(key))
        if rate is not None:
            break
    if rate is None:
        return RETURN_BASIS_MISSING
    # Explicit canonical names pass through unchanged.
    for canonical in CANONICAL_RETURN_BASES:
        if basis == canonical or return_basis == canonical:
            return canonical
    if "strategic" in combined or "asset_class_baseline" in combined or row.get("provenance") == "asset_class_assumptions":
        return RETURN_BASIS_STRATEGIC
    if (
        row.get("fallback_applied")
        or basis in {"market_baseline_fallback", "market_baseline", "generic_market_baseline"}
        or return_basis in {"generic_market_baseline", "market_baseline", "generic_baseline"}
        or "market_baseline_fallback" in combined
        or "generic_market_baseline" in combined
    ):
        return RETURN_BASIS_GENERIC
    distribution_basis = str(row.get("distribution_basis") or "")
    if "conditional_implied_payout" in distribution_basis:
        return RETURN_BASIS_CONDITIONAL_TOTAL
    if "price_return_only" in combined or "price_only" in combined:
        return RETURN_BASIS_PRICE_ONLY
    if "conditional" in combined and "total" in combined:
        return RETURN_BASIS_CONDITIONAL_TOTAL
    if "price_return_plus_reported_dividends" in combined or "reported_dividends" in combined:
        return RETURN_BASIS_VERIFIED_TOTAL
    company_specific = bool(row.get("company_specific")) or basis in {
        "company_valuation",
        "dcf_roll_forward_company_valuation",
        "dcf_roll_forward",
    }
    if not company_specific:
        return RETURN_BASIS_GENERIC
    distribution_available = row.get("distribution_available", row.get("distributions_available"))
    total_conditional = row.get("total_return_conditional")
    if distribution_available is True and total_conditional is not True:
        return RETURN_BASIS_VERIFIED_TOTAL
    if total_conditional is True:
        # An explicit conditional flag with distributions included is a conditional
        # total; with distributions explicitly unavailable it is price-only.  The
        # production paths always carry distribution_available, so the unknown case
        # only affects legacy hand-built rows.
        return RETURN_BASIS_CONDITIONAL_TOTAL if distribution_available is not False else RETURN_BASIS_PRICE_ONLY
    if distribution_available is True:
        return RETURN_BASIS_VERIFIED_TOTAL
    # Company-specific estimate with no evidence that distributions are included:
    # it is a price return, and must be labelled as such.
    return RETURN_BASIS_PRICE_ONLY


def valuation_publication(analysis: dict | None) -> dict:
    """Affirmative publication evidence for a company-analysis valuation (Milestone 7.5 WP1).

    An authoritative valuation-derived company-specific expected return requires *positive*
    evidence that the point estimate is publishable.  A missing legacy publication field is
    never sufficient by itself, and a conditional/unresolved-claim valuation is diagnostic only
    even when a numeric value was computed.  Diagnostic calculations remain available for
    research under distinct, clearly labelled fields; they never enter the authoritative
    expected-return path.
    """
    analysis = analysis or {}
    valuation = analysis.get("valuation") or {}
    eligibility = analysis.get("eligibility") or {}
    publication = analysis.get("publication") or {}
    elig_flag = eligibility.get("point_estimate_publishable")
    pub_flag = publication.get("point_estimate_publishable")
    withholding_flag = (
        elig_flag is False
        or pub_flag is False
        or publication.get("authoritative_valuation_fields_withheld") is True
        or analysis.get("point_estimate_justified") is False
    )
    # A conditional claim bridge whose unresolved optional claims are explicitly bounded and
    # immaterial is publishable with disclosure (WP5 7.5); eligibility.bounded_claim_uncertainty
    # records that resolution while legacy/conditional eligibility still blocks publication.
    bounded_claim_uncertainty = bool(eligibility.get("bounded_claim_uncertainty"))
    conditional = bool(
        eligibility.get("conditional_valuation")
        or (
            not bounded_claim_uncertainty
            and (
                str(valuation.get("valuation_status") or "").lower().startswith("conditional")
                or str(publication.get("valuation_status") or "").lower().startswith("conditional")
            )
        )
    )
    affirmative: list[str] = []
    if elig_flag is True:
        affirmative.append("eligibility.point_estimate_publishable")
    if pub_flag is True and publication.get("authoritative_valuation_fields_withheld") is not True:
        affirmative.append("publication.point_estimate_publishable")
    has_valuation = bool(
        valuation.get("base_value_per_share") is not None
        or analysis.get("base_value_per_share_published") is not None
        or analysis.get("base_value_per_share_conditional") is not None
        or ((analysis.get("diagnostic_valuation") or {}).get("base_value_per_share") is not None)
    )
    publishable = bool(affirmative) and not withholding_flag and not conditional
    if publishable:
        status = "publishable"
        reason = None
    elif withholding_flag:
        status = "withheld"
        reason = "explicit_publication_gate"
    elif conditional:
        status = "conditional_not_publishable" if has_valuation else "no_valuation"
        reason = "conditional_on_unresolved_claims"
    elif has_valuation:
        status = "missing_publication_evidence"
        reason = "missing_legacy_publication_field"
    else:
        status = "no_valuation"
        reason = "no_valuation_calculation"
    withheld = (not publishable) and (withholding_flag or has_valuation)
    return {
        "publishable": publishable,
        "withheld": withheld,
        "status": status,
        "reason": reason,
        "affirmative_evidence": affirmative,
        "conditional": conditional,
        "has_valuation_calculation": has_valuation,
        "missing_legacy_field": elig_flag is None and pub_flag is None,
        "eligibility_flag": elig_flag,
        "publication_flag": pub_flag,
    }


def _is_valuation_withheld(analysis: dict, valuation: dict) -> bool:
    """True when the authoritative point estimate may not be published (WP1/WP3 gate)."""
    _ = valuation
    return bool(valuation_publication(analysis)["withheld"])


def _confidence_rank(label: str | None) -> float:
    return {"high": 0.85, "medium": 0.6, "low": 0.35}.get(str(label or "").lower(), 0.25)


def _cagr(total_growth: float, years: float) -> float | None:
    if years <= 0:
        return None
    base = 1.0 + total_growth
    if base <= 0:
        return -1.0 if years <= 1 else None
    return base ** (1.0 / years) - 1.0


def _share_count_audit(analysis: dict, profile: dict, denominator_shares, denominator_source, shares_growth) -> dict:
    """Preserve the analysis's own share-count distinctions (WP7 share-count integrity).

    The valuation denominator (the count the published per-share value was divided by,
    already expressed in listed-security units after any ADR/ADS ratio) is kept
    distinct from period-end current shares outstanding and from the latest diluted
    weighted-average count.  Nothing is re-derived or substituted here: when the
    analysis labels its denominator ``shares_outstanding_fallback`` that label and a
    warning are preserved instead of presenting the count as a weighted average.
    """
    bridge: dict = {}
    for candidate in (
        analysis.get("share_count_bridge"),
        profile.get("share_count_bridge"),
        (profile.get("actuals") or {}).get("share_count_bridge") if isinstance(profile.get("actuals"), dict) else None,
        (analysis.get("valuation") or {}).get("share_count_bridge") if isinstance(analysis.get("valuation"), dict) else None,
    ):
        if isinstance(candidate, dict) and candidate:
            bridge = candidate
            break
    actuals: dict = {}
    for candidate in (
        profile.get("actuals"),
        (((analysis.get("financial_package") or {}).get("company_inputs") or {}).get("actuals")) if isinstance(analysis.get("financial_package"), dict) else None,
        analysis.get("actuals"),
    ):
        if isinstance(candidate, dict) and candidate:
            actuals = candidate
            break
    denominator_basis = bridge.get("denominator_basis") or actuals.get("share_basis")
    outstanding = _num(bridge.get("shares_outstanding_period_end"))
    if outstanding is None:
        outstanding = _num(bridge.get("shares_outstanding")) or _num(actuals.get("shares_outstanding"))
    if denominator_basis and "shares_outstanding_fallback" in str(denominator_basis):
        weighted_average = None
    elif denominator_basis and "diluted_weighted_average" in str(denominator_basis):
        weighted_average = _num(actuals.get("diluted_shares")) or denominator_shares
    else:
        weighted_average = _num(actuals.get("diluted_shares"))
    ads = analysis.get("ads_ratio_estimate") if isinstance(analysis.get("ads_ratio_estimate"), dict) else {}
    adr_ratio = _num(ads.get("ratio")) or _num(analysis.get("adr_ratio")) or _num(profile.get("share_ratio")) or _num(bridge.get("ordinary_shares_per_unit"))
    forecast_diluted = {}
    if denominator_shares and shares_growth is not None:
        forecast_diluted = {str(h): round(denominator_shares * (1.0 + shares_growth) ** h, 6) for h in HORIZONS}
    if shares_growth is None:
        forecast_label = "unknown"
    elif shares_growth < 0:
        forecast_label = "buyback"
    elif shares_growth > 0:
        forecast_label = "dilution_or_issuance"
    else:
        forecast_label = "flat"
    warning = None
    if denominator_basis and "shares_outstanding_fallback" in str(denominator_basis):
        warning = (
            "Valuation denominator is period-end shares outstanding used as a fallback because no current "
            "diluted weighted-average count was available; it is labelled shares_outstanding_fallback and "
            "must not be described as diluted weighted-average shares."
        )
    note = None
    if outstanding is not None and weighted_average is not None and denominator_shares and abs(outstanding - weighted_average) / max(abs(weighted_average), 1e-9) > 0.02:
        note = "Current shares outstanding and the diluted weighted-average valuation denominator differ materially; both are preserved separately and are not interchangeable."
    return {
        "valuation_denominator_shares": denominator_shares,
        "denominator_basis": denominator_basis,
        "denominator_source": denominator_source,
        "current_shares_outstanding": outstanding,
        "weighted_average_diluted_shares": weighted_average,
        "prior_diluted_shares": _num(bridge.get("prior_diluted_shares")),
        "forecast_dilution_annual": shares_growth,
        "forecast_label": forecast_label,
        "forecast_diluted_shares": forecast_diluted,
        "adr_ratio_ordinary_shares_per_unit": adr_ratio,
        "denominator_units": "listed_security_units_as_published_by_valuation",
        "substitution_warning": warning,
        "note": note,
    }


def extract_valuation_inputs(analysis: dict | None, *, allow_diagnostic: bool = False) -> dict:
    """Pull the deterministic valuation primitives needed for expected returns.

    Returns explicit availability flags rather than silently substituting zero.  Missing inputs
    are listed so downstream code can refuse a credible return rather than fabricate one.
    ``allow_diagnostic`` is used only by research diagnostics: it lets a withheld/conditional
    point estimate be computed with ``diagnostic_only=True`` and is never the authoritative path.
    """
    analysis = analysis or {}
    valuation = analysis.get("valuation") or {}
    market = analysis.get("market") or {}
    profile = analysis.get("profile") or {}
    publication = valuation_publication(analysis)
    availability = {
        "analysis": bool(analysis),
        "base_value": False,
        "market_price": False,
        "shares": False,
        "wacc": False,
        "terminal_growth": False,
        "per_share_fcf": False,
    }
    # WP1/WP3 invariant: a withheld/diagnostic point estimate must never become an
    # actionable expected return, even if a diagnostic calculation is present under
    # valuation.* or diagnostic_valuation.*.
    valuation_withheld = bool(publication["withheld"])
    diagnostic_only = bool(allow_diagnostic and valuation_withheld)
    if valuation_withheld and not allow_diagnostic:
        base_value = None
    else:
        base_value = _num(valuation.get("base_value_per_share"))
        if base_value is None:
            base_value = _num(analysis.get("base_value_per_share_published"))
        if base_value is None and diagnostic_only:
            base_value = _num((analysis.get("diagnostic_valuation") or {}).get("base_value_per_share"))
        if base_value is None and diagnostic_only:
            base_value = _num(analysis.get("base_value_per_share_conditional"))
    if base_value is None or base_value <= 0:
        base_value = None
    else:
        availability["base_value"] = True

    price = _num(valuation.get("price")) or _num(market.get("price")) or _num(profile.get("price"))
    if price is None or price <= 0:
        price = None
    else:
        availability["market_price"] = True

    # Denominator in listed-security units, consistent with base_value_per_share.
    # The source is recorded (share-count audit) instead of collapsing every share
    # concept into one undifferentiated number; top-level production claims are a
    # legitimate fallback when valuation.claims is absent in legacy exports.
    shares = None
    shares_source = None
    for candidate, source in (
        ((valuation.get("claims") or {}).get("diluted_shares"), "valuation.claims.diluted_shares"),
        ((analysis.get("claims") or {}).get("diluted_shares"), "analysis.claims.diluted_shares"),
        (profile.get("shares"), "profile.shares"),
        (valuation.get("shares"), "valuation.shares"),
    ):
        value = _num(candidate)
        if value and value > 0:
            shares, shares_source = value, source
            break
    if shares and shares > 0:
        availability["shares"] = True

    cost_of_capital = valuation.get("cost_of_capital") or {}
    wacc = _num(cost_of_capital.get("wacc"))
    terminal_growth = _num(cost_of_capital.get("terminal_growth"))
    if wacc is None:
        wacc = _num((analysis.get("valuation_reliability") or {}).get("checks", {}).get("wacc"))
    if wacc and wacc > 0:
        availability["wacc"] = True

    per_share_fcf = _per_share_fcf(valuation)
    if per_share_fcf is not None and per_share_fcf > 0:
        availability["per_share_fcf"] = True

    model = dcf_parameters(valuation)
    shares_growth = _annual_share_growth(valuation)
    share_buyback = max(0.0, -shares_growth) if shares_growth is not None else None

    base_forecast_rows = (valuation.get("forecast") or valuation.get("base_forecast") or {}).get("rows") or []
    revenue_growth = _forecast_growth_stats(base_forecast_rows)["explicit_cagr"]

    confidence = analysis.get("confidence") or {}
    eligibility = analysis.get("eligibility") or {}
    uncertainty = {
        "confidence_label": confidence.get("confidence_label") or (valuation.get("confidence") or {}).get("confidence_label"),
        "confidence_score": _num(confidence.get("overall_score_0_100")),
        "valuation_confidence": _num((valuation.get("confidence") or {}).get("confidence_score")),
        "manual_review_required": eligibility.get("manual_review_required"),
        "conditional_valuation": eligibility.get("conditional_valuation"),
        "valuation_available": eligibility.get("valuation_available"),
    }
    # Terminal-growth availability uses the valuation model's terminal growth if the cost of
    # capital block does not report it.
    if terminal_growth is None:
        terminal_growth = _num((valuation.get("valuation_reliability") or {}).get("checks", {}).get("terminal_growth"))
    availability["terminal_growth"] = terminal_growth is not None

    availability["dcf_model"] = bool(model.get("available"))
    value_growth_factors = _value_growth_factors(model, {"terminal_growth": terminal_growth}) if model.get("available") else None
    share_count_audit = _share_count_audit(analysis, profile, shares, shares_source, shares_growth)
    return {
        "base_value_per_share": base_value,
        "market_price": price,
        "shares": shares,
        "shares_source": shares_source,
        "share_count_audit": share_count_audit,
        "shares_outstanding_current": share_count_audit["current_shares_outstanding"],
        "valuation_withheld": valuation_withheld,
        "diagnostic_only": diagnostic_only,
        "publication": publication,
        "point_estimate_publishable": bool(publication["publishable"]),
        "eligible_for_valuation_driven_allocation": eligibility.get("eligible_for_valuation_driven_allocation"),
        "wacc": wacc,
        "terminal_growth": terminal_growth,
        "per_share_fcf": per_share_fcf,
        "dcf_model": model,
        "_value_growth_factors": value_growth_factors,
        "dividend_yield": _num(analysis.get("dividend_yield")) if isinstance(analysis, dict) else None,
        "cost_of_equity": _num((analysis.get("cost_of_equity") if isinstance(analysis, dict) else None) or ((valuation.get("cost_of_capital") or {}).get("cost_of_equity"))),
        "allow_implied_payout": bool(analysis.get("allow_implied_payout")) if isinstance(analysis, dict) else False,
        "buyback_price_to_value": _num(analysis.get("buyback_price_to_value")) if isinstance(analysis, dict) else None,
        "share_buyback": share_buyback,
        "shares_growth_annual": shares_growth,
        "revenue_growth_cagr": revenue_growth,
        "valuation_currency": valuation.get("valuation_currency") or market.get("price_currency") or profile.get("price_currency"),
        "price_currency": market.get("price_currency") or profile.get("price_currency") or valuation.get("price_currency"),
        "valuation_status": valuation.get("valuation_status"),
        "method_combination": valuation.get("method_combination"),
        "uncertainty": uncertainty,
        "availability": availability,
    }


def _per_share_fcf(valuation: dict) -> float | None:
    """Deprecated shim kept for callers; returns median forecast FCFF per share (not an equity return).

    The economic model no longer uses this as a fundamental growth factor: FCFF belongs to all
    capital providers, so treating ``median FCFF / price`` as an equity return is invalid. See
    :func:`_dcf_parameters` and :func:`_noi_per_share`, which roll the DCF forward instead.
    """
    rows = (valuation.get("forecast") or valuation.get("base_forecast") or {}).get("rows") or []
    shares = _num((valuation.get("claims") or {}).get("diluted_shares")) or _num(valuation.get("shares"))
    if not rows or not shares or shares <= 0:
        return None
    values = [_num(row.get("fcff")) if _num(row.get("fcff")) is not None else _num(row.get("fcf")) for row in rows]
    values = [value for value in values if value is not None]
    if not values:
        return None
    values.sort()
    mid = values[len(values) // 2] if len(values) % 2 else 0.5 * (values[len(values) // 2 - 1] + values[len(values) // 2])
    return mid / shares


def _valid_dcf_anchor(rows, shares, ev, base_value) -> bool:
    return bool(rows) and bool(shares and shares > 0) and ev is not None and ev > 0 and base_value is not None and base_value > 0


def _dcf_discounting(valuation: dict) -> dict:
    """Extract the DCF's own explicit FCFF series, WACC, terminal value and discount factors.

    Used for a GENUINE enterprise-value roll-forward: EV(t) is rebuilt by discounting the *remaining*
    explicit FCFFs (years t+1..N) plus the terminal value (at year N) back to year t. This does not
    assume EV(t)/EV(0) = NOI(t)/NOI(0); it uses the actual forecast trajectory and terminal economics.
    """
    method = None
    for candidate in valuation.get("methods") or []:
        if "dcf" in str(candidate.get("template_id") or "") and (candidate.get("calculations") or {}).get("discounting"):
            method = candidate
            break
    if method is None:
        return {"available": False, "reason": "no_discounting_block"}
    calc = method.get("calculations") or {}
    disc = calc.get("discounting") or {}
    rows = calc.get("forecast_rows") or (valuation.get("forecast") or valuation.get("base_forecast") or {}).get("rows") or []
    fcff = [_num(r.get("fcff")) for r in rows]
    df = [_num(x) for x in (disc.get("discount_factors") or [])]
    tv = _num(disc.get("terminal_value"))
    if _incomplete_discounting(fcff, df, tv):
        return {"available": False, "reason": "incomplete_discounting"}
    wacc = df[0] - 1.0
    if not 0 < wacc < 1:
        return {"available": False, "reason": "invalid_wacc"}
    return {"available": True, "explicit_fcff": fcff, "wacc": wacc, "terminal_value": tv, "discount_factors": df}


def _incomplete_discounting(fcff, df, tv) -> bool:
    return not fcff or any(value is None for value in fcff) or not df or len(df) != len(fcff) or tv is None or tv <= 0


def dcf_parameters(valuation: dict) -> dict:
    """Extract the parameters of the M6 base-method DCF as anchored by ``value_fcff``.

    The base method publishes year-1 net operating income per share (NOPAT + D&A, before
    reinvestment) and the DCF-equivalent ratio ``NOI_per_share_base / EV_per_share_base``.  That
    ratio preserves the DCF's value/NOI relationship exactly, so rolling NOI forward with the
    explicit-forecast growth and re-capitalising at the anchor reproduces the DCF's own intrinsic
    value (validated against ``invest.valuation.dcf.value_fcff`` in the 7.3.1 tests).  This avoids
    treating FCFF as a distributable equity return.
    """
    forecast = valuation.get("forecast") or valuation.get("base_forecast") or {}
    rows = forecast.get("rows") or []
    bridge = _base_method_bridge(valuation)
    shares = _num(bridge.get("diluted_shares")) or _num((valuation.get("claims") or {}).get("diluted_shares")) or _num(valuation.get("shares"))
    ev = _num(bridge.get("enterprise_value"))
    equity = _num(bridge.get("equity_value"))
    base_value = _num(valuation.get("base_value_per_share"))
    if not _valid_dcf_anchor(rows, shares, ev, base_value):
        return {"available": False, "reason": "missing_dcf_anchor"}
    noi_ps = _noi_per_share(rows[0], shares)
    if noi_ps is None or noi_ps == 0:
        return {"available": False, "reason": "missing_noi"}
    ev_ps = ev / shares
    equity_ps = (equity / shares) if equity is not None else base_value
    # Net-debt/other-claim drag per share: applied from year 1 onward at the anchor (conservative).
    # Signed EV->equity adjustment per share: positive = net debt/other claims (subtract), negative
    # = net cash (add). Carried flat over the horizon so net cash benefits persist without growing.
    claim_drag_ps = ev_ps - equity_ps
    anchor_ratio = noi_ps / ev_ps
    growth_stats = _forecast_growth_stats(rows)
    noi_growth = _noi_path_growth(valuation)
    disc = _dcf_discounting(valuation)
    return {
        "available": True,
        "noi_per_share": noi_ps,
        "explicit_fcff": disc.get("explicit_fcff"),
        "wacc": disc.get("wacc"),
        "terminal_value": disc.get("terminal_value"),
        "discount_factors": disc.get("discount_factors"),
        "ev_rebuild_available": disc.get("available"),
        "enterprise_value_per_share": ev_ps,
        "equity_value_per_share": equity_ps,
        "claim_drag_per_share": claim_drag_ps,
        "anchor_ratio": anchor_ratio,
        "explicit_years": len(rows),
        "explicit_growth": noi_growth,
        "revenue_growth_cagr": growth_stats["explicit_cagr"],
        "long_run_growth": growth_stats["long_run_growth"],
        "growth_runway_years": growth_stats["runway_years"],
        "shares": shares,
        "shares_denominator_basis": "equity_bridge_diluted_shares",
        "currency": valuation.get("valuation_currency"),
        "archetype": valuation.get("archetype") or (valuation.get("method_combination") or {}).get("archetype"),
        "basis": "dcf_roll_forward",
    }


def _base_method_bridge(valuation: dict) -> dict:
    """Return the equity bridge of the base DCF method (largest DCF method by implied equity value)."""
    best = None
    best_ev = -1.0
    for method in valuation.get("methods") or []:
        template = str(method.get("template_id") or "")
        if "dcf" not in template:
            continue
        bridge = (method.get("calculations") or {}).get("equity_bridge") or {}
        ev = _num(bridge.get("enterprise_value"))
        if ev is not None and ev > best_ev:
            best_ev = ev
            best = bridge
    if best is None:
        # Fall back to the consolidated bridge inside the first method containing one.
        for method in valuation.get("methods") or []:
            bridge = (method.get("calculations") or {}).get("equity_bridge") or {}
            if bridge.get("enterprise_value") is not None:
                return bridge
        return {}
    return best


def _noi_per_share(row: dict, shares: float) -> float | None:
    """Net operating income per share for a forecast row: NOPAT + D&A (pre-reinvestment)."""
    if not row or not shares or shares <= 0:
        return None
    nopat = _num(row.get("nopat"))
    if nopat is None:
        ebit = _num(row.get("ebit"))
        tax_rate = _num(row.get("cash_tax_rate"))
        if ebit is not None and tax_rate is not None:
            nopat = ebit * (1.0 - tax_rate)
    da = _num(row.get("depreciation_amortization")) or 0.0
    if nopat is None:
        return None
    return (nopat + da) / shares


def _annual_share_growth(valuation: dict) -> float | None:
    """Annual share-count change from the DCF forecast (share_issuance/dilution), per year.

    Positive = dilution (shares grow), negative = buyback (shares shrink).  We annualise the average
    of the forecast rows; this captures management's planned buyback/dilution but never assumptions
    outside the DCF.
    """
    rows = (valuation.get("forecast") or valuation.get("base_forecast") or {}).get("rows") or []
    rates = [_num(row.get("share_dilution_pct")) for row in rows]
    rates = [r for r in rates if r is not None]
    if not rates:
        return None
    return sum(rates) / len(rates)


def _confidence_label(inputs: dict) -> str:
    uncertainty = inputs.get("uncertainty") or {}
    label = str(uncertainty.get("confidence_label") or "").lower()
    if uncertainty.get("manual_review_required"):
        return "low" if label in {"", "low"} else "medium"
    if label in {"high", "medium", "low"}:
        return label
    score = uncertainty.get("confidence_score")
    if score is None:
        return "low"
    if score >= 70:
        return "high"
    if score >= 50:
        return "medium"
    return "low"


def _uncertainty_band(inputs: dict) -> float:
    """Return a multiplicative intrinsic-value uncertainty band (fraction)."""
    uncertainty = inputs.get("uncertainty") or {}
    label = _confidence_label(inputs)
    base = {"high": 0.15, "medium": 0.30, "low": 0.45}.get(label, 0.45)
    if uncertainty.get("conditional_valuation"):
        base += 0.05
    return min(0.60, base)


def _forecast_growth_stats(rows: list[dict]) -> dict:
    """Revenue CAGR across the explicit forecast (diagnostic)."""
    revenues = [_num(row.get("revenue")) for row in rows]
    revenues = [value for value in revenues if value is not None and value > 0]
    explicit_cagr = None
    if len(revenues) >= 2:
        explicit_cagr = (revenues[-1] / revenues[0]) ** (1.0 / (len(revenues) - 1)) - 1.0
    return {"explicit_cagr": explicit_cagr, "long_run_growth": explicit_cagr, "runway_years": len(rows)}


def _noi_path_growth(valuation: dict) -> float | None:
    """NOI-per-share CAGR across the explicit forecast (NOPAT + D&A)."""
    forecast = valuation.get("forecast") or valuation.get("base_forecast") or {}
    rows = forecast.get("rows") or []
    bridge = _base_method_bridge(valuation)
    shares = _num(bridge.get("diluted_shares")) or _num((valuation.get("claims") or {}).get("diluted_shares")) or _num(valuation.get("shares"))
    if len(rows) < 2 or not shares:
        return 0.0
    first = _noi_per_share(rows[0], shares)
    last = _noi_per_share(rows[-1], shares)
    years = len(rows) - 1
    if not first or first <= 0 or last is None or years <= 0:
        return 0.0
    return (last / first) ** (1.0 / years) - 1.0


def _ev_at(model: dict, year: int) -> float | None:
    """Genuine DCF enterprise value at ``year`` from the actual remaining FCFFs + terminal value.

    EV(t) = ( sum_{k=t..N-1} FCFF_k / (1+WACC)^(k-t) ) + TV / (1+WACC)^(N-t). This is a real roll-forward
    of the DCF (not an NOI-ratio approximation). Returns the value at time ``year`` (0-indexed years
    consumed). Beyond the explicit forecast the value is the (fixed) terminal value grown at terminal
    growth if known, else held at the terminal value.
    """
    fcff = model.get("explicit_fcff")
    tv = _num(model.get("terminal_value"))
    wacc = _num(model.get("wacc"))
    df = model.get("discount_factors")
    if not model.get("ev_rebuild_available") or not fcff or tv is None or wacc is None or not df:
        return None
    n = len(fcff)
    if year <= n:
        pv0 = sum(fcff[k] / df[k] for k in range(year, n)) + tv / df[n - 1]
        return pv0 * (1.0 + wacc) ** year
    # Beyond the explicit forecast: terminal value grown at terminal growth from year n.
    ev_n = tv  # terminal value at year n
    g_t = _num(model.get("terminal_growth"))
    if g_t is None:
        g_t = 0.0
    return ev_n * (1.0 + g_t) ** (year - n)


def _value_growth_factors(model: dict, inputs: dict) -> list[float]:
    """Equity-value growth path value(h)/value(0), from a GENUINE DCF roll-forward when possible.

    Prefers :func:`_ev_at` (real remaining-FCFF + terminal roll-forward). Falls back to the NOI-ratio
    approximation ONLY when the full discounting series is unavailable, and the result is labelled as an
    approximation by the caller (``basis``). A genuine roll-forward correctly reflects finite explicit
    forecasts, changing margins and terminal economics; the NOI ratio does not.
    """
    max_h = HORIZONS[-1]
    factors = []
    if model.get("ev_rebuild_available"):
        ev0 = _ev_at(model, 0)
        if ev0 and ev0 > 0:
            for h in range(max_h + 1):
                ev_h = _ev_at(model, h)
                factors.append(ev_h / ev0 if ev_h else 1.0)
            return factors
    # NOI-ratio approximation fallback (labelled by the caller).
    n_explicit = int(model.get("explicit_years") or 0)
    g = _num(model.get("explicit_growth")) or 0.0
    g_t = _num(inputs.get("terminal_growth"))
    if g_t is None:
        g_t = 0.0
    if n_explicit <= 0:
        return [(1.0 + g_t) ** h for h in range(max_h + 1)]
    for h in range(max_h + 1):
        if h <= n_explicit:
            factors.append((1.0 + g) ** h)
        else:
            factors.append((1.0 + g) ** n_explicit * (1.0 + g_t) ** (h - n_explicit))
    return factors


def _future_intrinsic(inputs: dict, year: int, value_multiplier: float = 1.0) -> float | None:
    """Roll the DCF **equity** intrinsic value per share forward ``year`` years.

    The base DCF is homogeneous in NOI, so *enterprise* value grows by the NOI growth factor
    ``EV(t)/EV(0) = NOI(t)/NOI(0)`` (exact against ``value_fcff``).  Equity value per share is then
    ``EV(t)/shares - net_claim_per_share`` with the net debt/other claim held constant over the
    horizon (we do not model debt repayment, so this is the conservative, defensible treatment).
    Net cash (negative claim) therefore persists without growing, which keeps a zero-growth company
    priced at intrinsic returning exactly zero for any capital structure.  ``value_multiplier``
    scales the whole equity path (uniform valuation haircut).
    """
    model = inputs.get("dcf_model") or {}
    if not model.get("available"):
        return None
    ev_ps = _num(model.get("enterprise_value_per_share"))
    claim = _num(model.get("claim_drag_per_share")) or 0.0
    if ev_ps is None:
        return None
    factors = inputs.get("_value_growth_factors")
    if not factors:
        factors = _value_growth_factors(model, inputs)
    year = max(0, int(year))
    if year >= len(factors):
        extra = year - (len(factors) - 1)
        g_t = _num(inputs.get("terminal_growth")) or 0.0
        ev_t = ev_ps * factors[-1] * (1.0 + g_t) ** extra
    else:
        ev_t = ev_ps * factors[year]
    equity_t = ev_t - claim
    return equity_t * value_multiplier


def _cumulative_buyback(inputs: dict, year: int) -> float:
    """Per-share intrinsic-value effect of net buybacks/dilution over ``year`` years.

    Share-count reduction is NOT free shareholder wealth. Buying back a fraction ``b`` of shares costs
    ``b * shares * price`` in cash, which reduces enterprise/equity value by the same amount. Per-share
    value after a repurchase at price ``p`` against intrinsic ``v``:
        value_new = (v - b*p) / (1 - b)
    so at a FAIR-value repurchase (p == v) value_new == v (value-neutral, NO free wealth); only a
    repurchase BELOW intrinsic (p < v) is accretive. ``buyback_price_to_value`` (default 1.0 = fair
    value) sets p/v; a value > 1 (buying dear) is dilutive. Dilution (positive share growth) reduces
    per-share value. Returned as a per-share multiplicative factor minus 1.
    """
    growth = inputs.get("shares_growth_annual")
    if not growth:
        return 0.0
    if growth >= 0.0:
        # Dilution: shares issued; per-share value shrinks (no cash inflow modelled).
        return 1.0 / ((1.0 + growth) ** year) - 1.0
    # Net buyback: b per year retired; p/v ratio controls accretion.
    b = -growth
    price_to_value = _num(inputs.get("buyback_price_to_value"))
    if price_to_value is None:
        price_to_value = 1.0  # fair-value default: value-neutral
    factor = ((1.0 - b * price_to_value) / (1.0 - b)) ** year - 1.0
    return factor


def _convergence_cap(years: int, inputs: dict) -> float:
    """Fraction of the current price-to-value gap that valuation convergence can legitimately close.

    Convergence is *pricing*, not growth. Inside the explicit forecast the DCF already carries the
    forecast, so the full gap may converge. Beyond the explicit forecast the rolled-forward intrinsic
    value is dominated by the terminal value, which already assumes the market capitalises the
    business at intrinsic — i.e. the gap is effectively assumed closed by the terminal DCF. Claiming
    additional convergence on top of that double-counts, so the cap is zero beyond the forecast. This
    keeps convergence symmetric (discounts and premiums alike) and consistent at every horizon.
    """
    model = inputs.get("dcf_model") or {}
    explicit = int(model.get("explicit_years") or 0)
    if explicit <= 0:
        return 1.0
    return 1.0 if years <= explicit else 0.0


def _distribution_yield(inputs: dict, price: float, horizon: int) -> dict:
    """Annual cash DIVIDEND yield to the shareholder (per remaining share).

    Evidence-first: use reported ``dividend_yield`` when available. Per-share buybacks are NOT added
    here (buybacks change the share count and are captured by the share-count factor on price; adding
    a buyback yield on top would double count). A Gordon-style ``cost_of_equity - growth`` implied
    payout is NEVER manufactured by default: it is only produced when the caller explicitly opts in
    (``allow_implied_payout``) AND a cost of equity is available, and it is labelled a conditional
    assumption. WACC is an enterprise discount rate and is NOT used as a proxy for the equity-holder
    payout. When no reported dividend exists, the distribution yield is ``unavailable`` and total
    return cannot be claimed (price-return only is exposed).
    """
    explicit = _num(inputs.get("dividend_yield"))
    if explicit is not None:
        return {"annual_yield": max(0.0, explicit), "basis": "reported_distribution", "explicit": True, "available": True}
    if not inputs.get("allow_implied_payout"):
        return {"annual_yield": None, "basis": "unavailable_no_reported_distribution", "explicit": False, "available": False}
    coe = _num(inputs.get("cost_of_equity"))
    factors = inputs.get("_value_growth_factors") or []
    growth = factors[horizon] ** (1.0 / horizon) - 1.0 if (factors and 0 < horizon < len(factors) and factors[0]) else None
    if coe is None or growth is None:
        return {"annual_yield": None, "basis": "unavailable_implied_payout_requires_cost_of_equity_and_growth", "explicit": False, "available": False}
    # CONDITIONAL implied payout (Gordon, on cost of equity, not WACC). Applies only to a stable
    # constant-growth firm priced near intrinsic; flagged as an assumption requiring verification.
    return {
        "annual_yield": max(0.0, coe - growth),
        "basis": "conditional_implied_payout_gordon_cost_of_equity",
        "explicit": False,
        "available": True,
        "caveat": "conditional assumption (cost of equity - growth); requires stable growth and near-intrinsic pricing; verify against reported dividends",
    }


def scenario_return(inputs: dict, horizon: int, convergence_fraction: float) -> dict:
    """One horizon/convergence return triple (bear, central, bull) from a DCF roll-forward.

    Economics (all in the valuation currency, per share, nominal, no double counting):

    * ``P0`` = current price; ``V0`` = current intrinsic value per share.
    * ``V_h`` = intrinsic value rolled forward ``h`` years via NOI growth (explicit forecast, then a
      linear taper to terminal growth); this already embeds business growth, reinvestment, capex
      and working capital via the DCF, so it is **not** multiplied by a separate FCF/price yield.
    * ``V_h *= breakeven-share factor`` for net buyback/dilution embedded in the forecast.
    * Valuation convergence closes a fraction ``c`` of the current *multiplicative* mispricing
      ``r0 = P0 / V0`` toward 1, symmetrically for discounts and premiums:
      ``r_h = r0 + c * cap * (1 - r0)`` and ``P_h = V_h * r_h``.
    * Total return = ``P_h / P0 - 1``; CAGR = ``(1 + total) ** (1/h) - 1``.

    With no growth (V_h == V0) and no buyback this reduces exactly to the hand-solvable cases:
    P0=100, V0=120 -> 0%:100, 50%:110, 100%:120; and P0=120, V0=100 -> 100%:100.
    """
    base_value = _num(inputs.get("base_value_per_share"))
    price = _num(inputs.get("market_price"))
    years = int(horizon)
    model = inputs.get("dcf_model") or {}
    if not base_value or not price or base_value <= 0 or price <= 0 or not model.get("available"):
        return {"horizon_years": years, "available": False, "convergence_fraction": convergence_fraction}
    band = _uncertainty_band(inputs)
    cap = _convergence_cap(years, inputs)
    dist_info = _distribution_yield(inputs, price, years)
    dist_yield = dist_info["annual_yield"]

    def total_return(value_multiplier: float, convergence: float) -> tuple[float, dict]:
        # Future intrinsic value via NOI growth (already includes reinvestment), share effect applied.
        future_intrinsic = _future_intrinsic(inputs, years, value_multiplier)
        if future_intrinsic is None:
            return float("nan"), {}
        buyback_factor = 1.0 + _cumulative_buyback(inputs, years)
        future_intrinsic *= buyback_factor
        # Symmetric multiplicative convergence of the price-to-value ratio toward 1. ``cap`` is the
        # fraction of the gap available at this horizon; beyond the explicit forecast the DCF terminal
        # already assumes intrinsic capitalisation, so a ``cap`` of 0 means the horizon value is the
        # (fully-converged) intrinsic value and the *full* remaining gap is realised via the value path
        # — expressed as ratio 1.0. Inside the forecast, convergence closes ``convergence * cap``.
        ratio_now = price / (base_value * value_multiplier)
        # Past the explicit forecast (cap 0) the DCF terminal already assumes intrinsic capitalisation:
        # positive convergence closes the full remaining gap via the value path; persistent (0) keeps
        # the gap open; contraction widens it. Inside the forecast only ``convergence * cap`` closes.
        ratio_future = ratio_now + convergence * (1.0 - ratio_now) if cap <= 0.0 else ratio_now + convergence * cap * (1.0 - ratio_now)
        end_price = future_intrinsic * ratio_future
        price_total = end_price / price - 1.0
        # Total shareholder return = price change + cumulative cash dividends, BOTH relative to the
        # initial price (simple, cash-flow based). A one-year 100->105 with a 3 dividend returns
        # (105 + 3)/100 - 1 = 8%. Distributions accumulate (not compounded) to match the cash-flow
        # definition; per-share buybacks are already reflected in price via the share-count factor, so
        # they are NOT added again here (no double counting).
        dist_return = dist_yield * years if dist_yield is not None else 0.0
        price_and_dist_total = price_total + dist_return
        # Total return is only CLAIMED when distributions are available; otherwise expose price-return
        # and mark total as unavailable (do not manufacture distributions to force WACC).
        total = price_and_dist_total if dist_info.get("available") else price_total
        detail = {
            "future_intrinsic": future_intrinsic,
            "ratio_now": ratio_now,
            "ratio_future": ratio_future,
            "end_price": end_price,
            "buyback_factor": buyback_factor,
            "price_total": price_total,
            "distribution_total": dist_return,
            "total_is_conditional": (not dist_info.get("available")) or (not dist_info.get("explicit", False)),
        }
        return total, detail

    central_total, central_detail = total_return(1.0, convergence_fraction)
    bear_total, _ = total_return(1.0 - band, convergence_fraction - 1.0)
    if bear_total > central_total:
        # Bear construction artifact: when the impaired price-to-value ratio exceeds 1
        # (overvalued/at-value assets), negative convergence widens the premium enough
        # to invert the downside case above central.  Fall back to the value-impaired
        # bear case at central convergence; the downside case must remain the downside.
        bear_total, _ = total_return(1.0 - band, convergence_fraction)
    if bear_total > central_total:
        bear_total = central_total
    bull_total, _ = total_return(1.0 + band, 1.0)
    if not math.isfinite(central_total):
        return {"horizon_years": years, "available": False, "reason": "noise_or_missing_inputs", "convergence_fraction": convergence_fraction}

    def _annual(total: float) -> float:
        base = 1.0 + total
        if base <= -1.0:
            return -1.0
        return base ** (1.0 / years) - 1.0

    # Fundamental-only return: growth + buyback with NO convergence (ratio held at today's).
    fundamental_path_total, _ = total_return(1.0, 0.0)
    if dist_info.get("explicit"):
        row_return_basis = "price_return_plus_reported_dividends"
    elif dist_info.get("available"):
        row_return_basis = "conditional_total_return_implied_payout"
    else:
        row_return_basis = "price_return_only_distributions_unavailable"
    row_canonical_basis = canonical_return_basis(
        {
            "expected_return": central_total,
            "company_specific": True,
            "return_basis": row_return_basis,
            "distribution_basis": dist_info["basis"],
            "distribution_available": bool(dist_info.get("available")),
            "total_return_conditional": bool(central_detail.get("total_is_conditional")) if central_detail else True,
        }
    )
    return {
        "horizon_years": years,
        "available": True,
        "convergence_fraction": convergence_fraction,
        "convergence_cap": cap,
        "cagr_bear": round(_annual(bear_total), 6),
        "cagr_central": round(_annual(central_total), 6),
        "cagr_bull": round(_annual(bull_total), 6),
        "cagr_fundamental_only": round(_annual(fundamental_path_total), 6),
        "cagr_convergence_component": round(_annual(central_total) - _annual(fundamental_path_total), 6),
        "total_return_central": round(central_total, 6),
        "total_return_bear": round(bear_total, 6),
        "total_return_bull": round(bull_total, 6),
        "end_price_central": round(central_detail.get("end_price", float("nan")), 6) if central_detail else None,
        "future_intrinsic_value": round(central_detail.get("future_intrinsic", float("nan")), 6) if central_detail else None,
        "price_to_value_ratio_now": round(central_detail.get("ratio_now", float("nan")), 6) if central_detail else None,
        "price_to_value_ratio_future": round(central_detail.get("ratio_future", float("nan")), 6) if central_detail else None,
        "permanent_loss_if_bear": round(max(0.0, -(1.0 + bear_total) + 1.0), 6),
        "undiscounted_gap_pct": round((base_value / price - 1.0), 6),
        "distribution_yield_annual": round(dist_yield, 6) if dist_yield is not None else None,
        "distribution_basis": dist_info["basis"],
        "distribution_available": bool(dist_info.get("available")),
        "total_return_conditional": bool(central_detail.get("total_is_conditional")) if central_detail else True,
        "price_return_total_central": round(central_detail.get("price_total", float("nan")), 6) if central_detail else None,
        "distribution_return_central": round(central_detail.get("distribution_total", 0.0), 6) if central_detail else None,
        # WP7 horizons: annualized and cumulative forms are both exposed, with the
        # downside/central/upside triple, uncertainty and source provenance.
        "annualized_return_bear": round(_annual(bear_total), 6),
        "annualized_return_central": round(_annual(central_total), 6),
        "annualized_return_bull": round(_annual(bull_total), 6),
        "cumulative_return_bear": round(bear_total, 6),
        "cumulative_return_central": round(central_total, 6),
        "cumulative_return_bull": round(bull_total, 6),
        "cumulative_price_return_central": round(central_detail.get("price_total", float("nan")), 6) if central_detail else None,
        "uncertainty_band": round(band, 6),
        "return_basis": row_return_basis,
        "canonical_return_basis": row_canonical_basis,
        "source_provenance": {
            "distribution_basis": dist_info["basis"],
            "dcf_model_basis": model.get("basis"),
            "confidence_label": _confidence_label(inputs),
            "convergence_fraction": convergence_fraction,
        },
    }


def investment_return_scenarios(
    analysis: dict | None,
    *,
    inflation: float | None = None,
    convergence_cases: dict | None = None,
    primary_case: str = "partial",
    allow_diagnostic: bool = False,
) -> dict:
    """Build conditional investment-return scenarios for 1/3/5/10 years.

    ``inflation`` (annual, e.g. 0.02 for 2%) optionally converts compound returns to real terms.
    ``primary_case`` selects the convergence assumption used as the headline expected return for
    downstream sizing; the other cases remain available for sensitivity.  ``allow_diagnostic``
    permits computing a clearly-labelled diagnostic scenario from a non-publishable valuation;
    the default authoritative path refuses it.
    """
    inputs = extract_valuation_inputs(analysis, allow_diagnostic=allow_diagnostic)
    availability = inputs["availability"]
    cases = convergence_cases or CONVERGENCE_CASES
    result = {
        "base_value_per_share": inputs["base_value_per_share"],
        "market_price": inputs["market_price"],
        "currency": inputs["price_currency"],
        "valuation_currency": inputs["valuation_currency"],
        "confidence": _confidence_label(inputs),
        "uncertainty_band": _uncertainty_band(inputs),
        "fundamental_fcf_per_share": inputs["per_share_fcf"],
        "fundamental_fcf_yield": (inputs["per_share_fcf"] / inputs["market_price"]) if inputs["per_share_fcf"] and inputs["market_price"] else None,
        "revenue_growth_forecast_cagr": inputs["revenue_growth_cagr"],
        "valuation_status": inputs["valuation_status"],
        "uncertainty": inputs["uncertainty"],
        "inflation": inflation,
        "primary_case": primary_case,
        "convergence_cases": cases,
        "distributions_available": inputs.get("dividend_yield") is not None,
        "distribution_available": inputs.get("dividend_yield") is not None,
        "dividend_yield_used": _num(inputs.get("dividend_yield")),
        "buybacks_available": inputs.get("shares_growth_annual") is not None,
        "buyback_applied": bool(inputs.get("shares_growth_annual")),
        "dcf_model": inputs.get("dcf_model"),
        "share_count_audit": inputs.get("share_count_audit"),
        "valuation_withheld": bool(inputs.get("valuation_withheld")),
        "diagnostic_only": bool(inputs.get("diagnostic_only")),
        "publication": inputs.get("publication"),
        "point_estimate_publishable": inputs.get("point_estimate_publishable"),
        "eligible_for_valuation_driven_allocation": inputs.get("eligible_for_valuation_driven_allocation"),
        "horizons_supported": list(HORIZONS),
        "canonical_return_basis": RETURN_BASIS_MISSING,
        "return_basis": "price_return_plus_reported_dividends" if inputs.get("dividend_yield") is not None else "price_return_only_distributions_unavailable",
        "distributions_gap_note": (
            "Price return is the DCF roll-forward of retained operating cash flow (reinvestment, capex, working capital and "
            "taxes embedded) plus valuation convergence; retained cash is counted exactly once via value growth. Reported cash "
            "dividends are added when available (simple additivity: (P_h + dividends)/P_0 - 1). Per-share buybacks affect "
            "price via the share-count factor and are not added again. When no dividend is reported, total return is NOT "
            "claimed (price-return only, flagged conditional); distributions are never manufactured. A conditional implied "
            "payout (cost of equity - growth) is produced only if explicitly opted in."
        ),
        "results": {},
        "horizons": {},
    }
    if not (availability["base_value"] and availability["market_price"] and availability.get("dcf_model")):
        missing = [key for key, value in availability.items() if not value]
        result["status"] = "insufficient_evidence"
        if inputs.get("valuation_withheld"):
            result["refusal_reason"] = "valuation_withheld_not_publishable"
        elif not availability["base_value"]:
            result["refusal_reason"] = "no_credible_valuation"
        elif not availability["market_price"]:
            result["refusal_reason"] = "missing_market_price"
        else:
            result["refusal_reason"] = (inputs.get("dcf_model") or {}).get("reason") or "missing_dcf_roll_forward"
        result["missing_inputs"] = missing
        result["fallback"] = {
            "applied": False,
            "note": "No defensible expected return is produced. The position remains in the portfolio model with an explicit insufficient-evidence status rather than a fabricated forecast.",
        }
        return result
    per_case: dict[str, dict[int, dict]] = {name: {} for name in cases}
    for name, spec in cases.items():
        for horizon in HORIZONS:
            row = scenario_return(inputs, horizon, float(spec["fraction"]))
            if inflation is not None and row.get("available"):
                for key in ("cagr_bear", "cagr_central", "cagr_bull", "cagr_fundamental_only"):
                    value = row.get(key)
                    if value is not None:
                        row[f"{key}_real"] = round((1.0 + value) / (1.0 + inflation) - 1.0, 6)
            per_case[name][horizon] = row
    result["results"] = {name: [per_case[name][h] for h in HORIZONS] for name in cases}
    primary = per_case.get(primary_case) or per_case.get("partial") or {}
    result["horizons"] = {str(h): primary.get(h, {"horizon_years": h, "available": False}) for h in HORIZONS}
    headline = primary.get(5) or primary.get(3) or primary.get(1)
    if headline and headline.get("available"):
        result["status"] = "available"
        result["expected_return_annual"] = headline["cagr_central"]
        result["expected_return_real_annual"] = headline.get("cagr_central_real")
        result["downside_return_annual"] = headline["cagr_bear"]
        result["upside_return_annual"] = headline["cagr_bull"]
        result["expected_return_cumulative"] = headline["total_return_central"]
        result["downside_return_cumulative"] = headline["total_return_bear"]
        result["upside_return_cumulative"] = headline["total_return_bull"]
        result["fundamental_component"] = headline["cagr_fundamental_only"]
        result["convergence_component"] = headline["cagr_convergence_component"]
        result["headline_horizon_years"] = headline["horizon_years"]
        result["canonical_return_basis"] = headline.get("canonical_return_basis") or canonical_return_basis(
            {"expected_return": headline["cagr_central"], "company_specific": True, "return_basis": headline.get("return_basis")}
        )
        if headline.get("return_basis"):
            result["return_basis"] = headline["return_basis"]
        result["distribution_basis"] = headline.get("distribution_basis")
        result["sensitivity"] = _sensitivity(result["results"], headline)
    else:
        result["status"] = "insufficient_evidence"
        result["refusal_reason"] = "no_defensible_scenario"
        result["missing_inputs"] = []
    return result


def _sensitivity(results: dict[str, list[dict]], headline: dict) -> dict:
    """Report how the expected return depends on convergence vs fundamentals."""
    horizon = headline["horizon_years"]
    central_by_case = {}
    for name, rows in results.items():
        for row in rows:
            if row.get("horizon_years") == horizon and row.get("available"):
                central_by_case[name] = row.get("cagr_central")
    spread = None
    values = [v for v in central_by_case.values() if v is not None]
    if len(values) >= 2:
        spread = max(values) - min(values)
    return {
        "convergence_case_range": {"low": min(values) if values else None, "high": max(values) if values else None, "spread": spread},
        "fundamental_component": headline.get("cagr_fundamental_only"),
        "convergence_component": headline.get("cagr_convergence_component"),
        "share_from_fundamentals": _share(headline.get("cagr_fundamental_only"), headline.get("cagr_central")),
        "valuation_gap_pct": headline.get("undiscounted_gap_pct"),
        "note": "The convergence case spread shows how strongly the expected return depends on an unverifiable assumption; the fundamental component is the defensible core.",
    }


def _share(numerator, denominator):
    numerator = _num(numerator)
    denominator = _num(denominator)
    if numerator is None or denominator is None or abs(denominator) < 1e-9:
        return None
    return round(numerator / denominator, 6)


def bounded_expected_return(scenarios: dict, *, max_return: float = DEFAULT_MAX_EXPECTED_RETURN, min_return: float = DEFAULT_MIN_EXPECTED_RETURN) -> dict:
    """Return a capped expected return usable by the position sizer.

    Unreliable or extreme estimates are capped, never silently trusted. A refusal returns
    ``available=False`` with a fallback to the market baseline and a widened uncertainty so
    sizing cannot turn a missing valuation into a fabricated opportunity.
    """
    annual = scenarios.get("expected_return_annual")
    if annual is None:
        return {
            "available": False,
            "reason": scenarios.get("refusal_reason") or "no_expected_return",
            "expected_return": None,
            "capped": False,
            "confidence": scenarios.get("confidence"),
            "company_specific": False,
            "basis": "refused",
            "return_basis": RETURN_BASIS_MISSING,
            "canonical_return_basis": RETURN_BASIS_MISSING,
            "total_return_conditional": False,
            "distribution_available": False,
        }
    capped = max(min_return, min(max_return, float(annual)))
    headline_row = (scenarios.get("horizons") or {}).get(str(scenarios.get("headline_horizon_years"))) or {}
    canonical = scenarios.get("canonical_return_basis") or canonical_return_basis(
        {
            "expected_return": float(annual),
            "company_specific": True,
            "return_basis": scenarios.get("return_basis"),
            "distribution_basis": headline_row.get("distribution_basis") or scenarios.get("distribution_basis"),
            "distribution_available": scenarios.get("distribution_available", scenarios.get("distributions_available")),
            "total_return_conditional": _headline_conditional(scenarios),
        }
    )
    return {
        "available": True,
        "expected_return": round(capped, 6),
        "uncapped": round(float(annual), 6),
        "capped": abs(capped - float(annual)) > 1e-9,
        "cap": max_return,
        "floor": min_return,
        "confidence": scenarios.get("confidence"),
        "downside": scenarios.get("downside_return_annual"),
        "upside": scenarios.get("upside_return_annual"),
        "fundamental_component": scenarios.get("fundamental_component"),
        "convergence_component": scenarios.get("convergence_component"),
        "company_specific": True,
        "basis": "dcf_roll_forward_company_valuation",
        # Basis propagation: distinguish a complete TOTAL-return estimate from a PRICE-ONLY estimate
        # (distributions unavailable). Downstream must not present price-only as total return.
        "return_basis": scenarios.get("return_basis"),
        "canonical_return_basis": canonical,
        "horizon_years": scenarios.get("headline_horizon_years"),
        "distribution_basis": headline_row.get("distribution_basis") or scenarios.get("distribution_basis"),
        "distribution_available": scenarios.get("distribution_available", scenarios.get("distributions_available")),
        "total_return_conditional": _headline_conditional(scenarios),
    }


def _headline_conditional(scenarios: dict) -> bool:
    """True when the headline expected return excludes unverified distributions (price-only/conditional)."""
    horizon = scenarios.get("headline_horizon_years")
    if horizon is None:
        horizons = scenarios.get("horizons") or {}
        horizon = 5 if "5" in horizons else (next(iter(horizons), None))
    row = (scenarios.get("horizons") or {}).get(str(horizon)) if horizon is not None else None
    if row is None:
        return not bool(scenarios.get("distribution_available", scenarios.get("distributions_available")))
    return bool(row.get("total_return_conditional"))


def market_baseline_fallback(expected_return: float) -> dict:
    """Explicit fallback used when no credible valuation exists: a wide-uncertainty baseline.

    The baseline is *available* for the portfolio model but cannot outrank a valued security:
    its low confidence and wide uncertainty make the optimiser shrink it toward the cross-section
    mean and apply a larger risk penalty.
    """
    return {
        "expected_return": round(expected_return, 6),
        "uncapped": round(expected_return, 6),
        "available": True,
        "capped": False,
        "basis": "market_baseline_fallback",
        "company_specific": False,
        "return_basis": RETURN_BASIS_GENERIC,
        "canonical_return_basis": RETURN_BASIS_GENERIC,
        "total_return_conditional": False,
        "distribution_available": False,
        "confidence": "low",
        "uncertainty": 0.5,
        "downside": expected_return - 0.15,
        "upside": expected_return + 0.15,
        "fallback_applied": True,
        "note": "No credible valuation; a broad market baseline with wide uncertainty is used so the holding stays in the portfolio model but cannot outrank a valued security.",
    }


def cagr_from_total(total_return: float, years: int) -> float | None:
    """Compound annual growth from a total horizon return."""
    if years <= 0:
        return None
    base = 1.0 + float(total_return)
    if base < 0:
        return -1.0
    return base ** (1.0 / years) - 1.0


def inflation_adjust(annual_return: float, inflation: float) -> float:
    """Exact Fisher conversion of a nominal return to real."""
    return (1.0 + annual_return) / (1.0 + inflation) - 1.0


def cost_of_capital_gap(inputs: dict) -> float | None:
    """Return WACC - terminal growth where both are known (used in reliability diagnostics)."""
    wacc = inputs.get("wacc")
    growth = inputs.get("terminal_growth")
    if wacc is None or growth is None:
        return None
    return wacc - growth


__all__ = [
    "CANONICAL_RETURN_BASES",
    "CONVERGENCE_CASES",
    "DEFAULT_MAX_EXPECTED_RETURN",
    "DEFAULT_MIN_EXPECTED_RETURN",
    "HORIZONS",
    "RETURN_BASIS_CASH",
    "RETURN_BASIS_CONDITIONAL_TOTAL",
    "RETURN_BASIS_GENERIC",
    "RETURN_BASIS_GROUPS",
    "RETURN_BASIS_MISSING",
    "RETURN_BASIS_PRICE_ONLY",
    "RETURN_BASIS_STRATEGIC",
    "RETURN_BASIS_VERIFIED_TOTAL",
    "bounded_expected_return",
    "cagr_from_total",
    "canonical_return_basis",
    "cost_of_capital_gap",
    "extract_valuation_inputs",
    "inflation_adjust",
    "investment_return_scenarios",
    "market_baseline_fallback",
    "scenario_return",
    "valuation_publication",
]


def _guard_math():
    # Kept for static checkers that flag an unused import when math is only used defensively.
    return math.inf
