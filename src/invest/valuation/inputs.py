"""Generic valuation inputs: currency translation, claim bridges with observation status, and cost of capital."""

from __future__ import annotations

import copy

from ..data.market_reference import assert_no_country_double_count
from ..errors import ValidationError
from .common import finite_float as _finite
from .cost_of_capital import WaccInputs, bottom_up_beta, calculate_wacc, cost_of_equity
from .jurisdiction import resolve_cost_of_debt, resolve_tax_rate

MONETARY_KEYS = {
    "revenue",
    "operating_income",
    "operating_profit",
    "pretax_income",
    "net_income",
    "income_tax_expense",
    "cash_taxes_paid",
    "depreciation_amortization",
    "capex",
    "capex_tangible",
    "capex_intangible",
    "content_production",
    "content_amortization",
    "content_cash_additions",
    "content_cash_payments",
    "content_liability_change",
    "content_liabilities",
    "content_liabilities_current",
    "content_liabilities_noncurrent",
    "content_other_cash_adjustments",
    "content_assets",
    "content_assets_net",
    "content_assets_noncurrent",
    "content_commitments",
    "content_cash_derived_from_additions",
    "content_liability_balance_change",
    "content_asset_rollforward_residual",
    "purchase_obligations",
    "purchase_obligations_unrecognized",
    "purchase_obligations_due_next_twelve_months",
    "purchase_obligations_due_second_and_third_year",
    "purchase_obligations_due_fourth_and_fifth_year",
    "purchase_obligations_due_after_fifth_year",
    "purchase_obligations_due_other",
    "purchase_obligations_unrecognized_first_anniversary",
    "purchase_obligations_unrecognized_second_anniversary",
    "purchase_obligations_unrecognized_third_anniversary",
    "purchase_obligations_unrecognized_fourth_anniversary",
    "purchase_obligations_unrecognized_fifth_anniversary",
    "purchase_obligations_unrecognized_due_after",
    "software_additions",
    "software_amortization",
    "software_capitalized_net",
    "software_capitalized_gross",
    "software_cash_payments",
    "payments_to_develop_software",
    "payments_to_acquire_intangible_assets",
    "amortization_intangible_assets",
    "intangible_assets_net",
    "rd_expense",
    "deferred_revenue",
    "deferred_revenue_current",
    "deferred_revenue_noncurrent",
    "deferred_revenue_change",
    "contract_liability_revenue_recognized",
    "rpo",
    "depreciation_amortization_inline",
    "operating_cash_flow",
    "cash_and_equivalents",
    "cash_and_investments",
    "short_term_investments",
    "short_term_borrowings",
    "total_debt",
    "lease_liabilities",
    "operating_lease_liabilities",
    "finance_lease_liabilities",
    "stockholders_equity",
    "total_assets",
    "preferred_stock",
    "minority_interest",
    "interest_expense",
    "sbc",
    "receivables",
    "inventory",
    "payables",
    "dividends_paid",
    "buybacks",
    "nwc_change",
    "nonoperating_income",
    "nonoperating_assets",
    "other_claims",
}
CLAIM_STATUS_VALUES = {
    "verified",
    "verified_zero",
    "missing_unresolved",
    "missing_immaterial",
    "unavailable_assumed_zero",
    "immaterial_assumed_zero",
}
FINANCIAL_ARCHETYPE_TOKENS = ("bank", "insurer", "insurance", "financial")
UNRESOLVED_CLAIM_STATUSES = {
    "missing_unresolved",
    "missing_immaterial",
    "unavailable_assumed_zero",
    "immaterial_assumed_zero",
    "no_disclosure_detected",
    "incomplete_document_extraction",
    "unresolved_material_uncertainty",
    "conflicting",
    "stale",
}
RESOLVED_NON_DEDUCTING_STATUSES = {
    "explicitly_zero",
    "verified_zero",
    "economically_inapplicable",
    "evidence_bounded_immaterial",
    "already_included_elsewhere",
    "independently_corroborated_absence",
}


def _verified_status(status: str | None) -> bool:
    return status not in UNRESOLVED_CLAIM_STATUSES and status not in {None, "missing", "unresolved"}


def _status(actuals: dict, key: str) -> str:
    statuses = actuals.get("claim_statuses") or {}
    if key in statuses:
        return statuses[key]
    if actuals.get(key) is None:
        return "missing_unresolved"
    return "verified" if float(actuals[key]) != 0 else "verified_zero"


def _require_verified(actuals: dict, key: str, label: str) -> float:
    status = _status(actuals, key)
    if status in UNRESOLVED_CLAIM_STATUSES or actuals.get(key) is None:
        raise ValidationError(f"{label} is missing/unresolved; refusing an EV-to-equity bridge rather than defaulting to zero")
    return _finite(actuals[key], label)


def _convert_price(price: float, price_currency: str, valuation_currency: str, cap_data: dict, pair: str | None, reference=None, as_of=None) -> tuple[float, float | None]:
    if price_currency == valuation_currency:
        return price, None
    fx = cap_data.get("fx_rates", {}) or {}
    pair = pair or f"{valuation_currency}{price_currency}"
    if pair in fx:
        rate = float(fx[pair]["rate"])
        if price_currency == valuation_currency:  # pragma: no cover - guarded above
            return price, rate
        if pair.startswith(valuation_currency):
            return price / rate, rate
        return price * rate, rate
    reverse = f"{price_currency}{valuation_currency}"
    if reverse in fx:
        rate = float(fx[reverse]["rate"])
        return price * rate, rate
    # Fall back to the verified market-reference service for uncached pairs.
    if reference is not None and price_currency and valuation_currency:
        moment = as_of if as_of is not None else _utc_now()
        resolved = reference.fx_rate(price_currency, valuation_currency, moment)
        return price * float(resolved["rate"]), float(resolved["rate"])
    raise ValidationError(f"no FX rate for price currency {price_currency} to valuation currency {valuation_currency}")


def build_claims(actuals: dict, shares: float) -> dict:
    """Build an equity bridge only from identified claims and expose their observation status.

    US GAAP operating leases remain operating expenses in EBIT and are not EV debt. Finance leases
    are debt-like unless already embedded in reported total debt. IFRS 16 lease liabilities are
    debt-like. Missing material claims never silently become zero.
    """
    standard = str(actuals.get("reporting_standard") or "US_GAAP")
    cash = _require_verified(actuals, "cash_and_equivalents", "cash_and_equivalents")
    short_inv = actuals.get("short_term_investments")
    short_status = _status(actuals, "short_term_investments")
    cash_total = cash + _finite(short_inv, "short_term_investments") if _verified_status(short_status) and short_inv is not None else cash
    total_debt = _require_verified(actuals, "total_debt", "total_debt")
    finance_lease = actuals.get("finance_lease_liabilities")
    operating_lease = actuals.get("operating_lease_liabilities")
    if standard == "IFRS":
        if "lease_liabilities" in actuals and _verified_status(_status(actuals, "lease_liabilities")):
            lease_claim = _finite(actuals["lease_liabilities"], "lease_liabilities")
            lease_status = "verified"
        elif _status(actuals, "lease_liabilities") == "missing_immaterial":
            lease_claim, lease_status = 0.0, "missing_immaterial"
        else:
            lease_claim, lease_status = 0.0, "missing_unresolved"
        debt_claim = total_debt
    else:
        embedded = bool(actuals.get("debt_includes_finance_leases"))
        if finance_lease is not None and _verified_status(_status(actuals, "finance_lease_liabilities")):
            lease_claim = 0.0 if embedded else _finite(finance_lease, "finance_lease_liabilities")
            lease_status = "verified" if not embedded else "verified_embedded_in_total_debt"
        elif _status(actuals, "finance_lease_liabilities") == "missing_immaterial":
            lease_claim, lease_status = 0.0, "missing_immaterial"
        else:
            lease_claim, lease_status = 0.0, "missing_unresolved"
        debt_claim = total_debt
    minority = _claim_value(actuals, "minority_interest")
    preferred = _claim_value(actuals, "preferred_stock")
    nonoperating = _claim_value(actuals, "nonoperating_assets")
    other_claims = _claim_value(actuals, "other_claims")
    statuses = {
        "cash_and_equivalents": _status(actuals, "cash_and_equivalents"),
        "short_term_investments": short_status,
        "total_debt": _status(actuals, "total_debt"),
        "lease_claim": lease_status,
        "operating_lease_liabilities": _status(actuals, "operating_lease_liabilities"),
        "minority_interest": _status(actuals, "minority_interest"),
        "preferred_stock": _status(actuals, "preferred_stock"),
        "nonoperating_assets": _status(actuals, "nonoperating_assets"),
        "other_claims": _status(actuals, "other_claims"),
    }
    warnings = []
    unresolved_claims = []
    for key, status in statuses.items():
        if status in UNRESOLVED_CLAIM_STATUSES:
            warnings.append(f"claim_status:{key}:{status}")
        if (
            status in UNRESOLVED_CLAIM_STATUSES
            and key != "operating_lease_liabilities"
            and key
            not in {
                "nonoperating_assets",
                "other_claims",
            }
        ):
            unresolved_claims.append(key)
    bridge_conditional = bool(unresolved_claims)
    return {
        "excess_cash": cash_total,
        "cash_and_equivalents": cash,
        "short_term_investments": short_inv if _verified_status(short_status) and short_inv is not None else 0.0,
        "nonoperating_assets": nonoperating,
        "total_debt": debt_claim,
        "leases": lease_claim,
        "finance_lease_liabilities": finance_lease if finance_lease is not None else 0.0,
        "operating_lease_liabilities": operating_lease if operating_lease is not None else 0.0,
        "minority_interest": minority,
        "preferred_stock": preferred,
        "other_claims": other_claims,
        "diluted_shares": shares,
        "debt_includes_finance_leases": bool(actuals.get("debt_includes_finance_leases")),
        "lease_policy": actuals.get("lease_policy", "US_GAAP_operating_expense_finance_lease_debt"),
        "claim_statuses": statuses,
        "bridge_conditional": bridge_conditional,
        "unresolved_claims": unresolved_claims,
        "valuation_status": "conditional_on_unresolved_claims" if bridge_conditional else "complete_claims_observed",
        "warnings": warnings,
    }


def _claim_value(actuals: dict, key: str) -> float:
    status = _status(actuals, key)
    if status in UNRESOLVED_CLAIM_STATUSES or status in RESOLVED_NON_DEDUCTING_STATUSES:
        return 0.0
    if actuals.get(key) is None:
        return 0.0
    return _finite(actuals[key], key)


def build_profile(company: dict, assumptions: dict, cap_data: dict, *, company_id: str | None = None, ticker: str | None = None, reference=None, as_of=None) -> dict:
    """Prepare a valuation profile from company inputs without company-specific branches."""
    cid = company_id or company.get("company_id") or ticker or company.get("ticker")
    ticker_value = ticker or company.get("ticker") or cid
    currency = str(company.get("reporting_currency") or "USD")
    actuals = copy.deepcopy(company.get("actuals") or {})
    valuation_currency = str(company.get("valuation_currency") or currency)
    unit = f"{valuation_currency}_m"
    market = company.get("market") or {}
    price = _finite(market.get("price"), "market.price")
    price_currency = str(market.get("price_currency") or valuation_currency)
    notes = []
    fx_translation = company.get("fx_translation") or {}
    reporting_to_valuation_rate = 1.0
    if valuation_currency != currency:
        rate = fx_translation.get("reporting_per_valuation")
        if rate is None:
            # fall back to explicit cap-data pair reporting/valuation
            fx = cap_data.get("fx_rates", {}) or {}
            pair = f"{currency}{valuation_currency}"
            if pair in fx:
                rate = float(fx[pair]["rate"])
            else:
                if reference is not None:
                    moment = as_of if as_of is not None else _utc_now()
                    resolved = reference.fx_rate(currency, valuation_currency, moment)
                    # fx_rate returns valuation units per 1 reporting unit; build_profile
                    # divides by reporting-per-valuation, so take the reciprocal.
                    val_per_reporting = float(resolved["rate"])
                    if val_per_reporting <= 0:
                        raise ValidationError(f"non-positive FX rate {currency}->{valuation_currency} for {cid}")
                    rate = 1.0 / val_per_reporting
                else:
                    raise ValidationError(f"no FX translation available from {currency} to {valuation_currency} for {cid}")
        rate = _finite(rate, "FX translation rate")
        if rate <= 0:
            raise ValidationError("FX translation rate must be positive")
        reporting_to_valuation_rate = rate
        for key in list(actuals):
            if key in MONETARY_KEYS and isinstance(actuals[key], (int, float)):
                actuals[key] = actuals[key] / rate
        notes.append(f"Financial statements translated from {currency} to {valuation_currency} at {rate:.4f} {currency} per {valuation_currency}.")
    price, price_rate = _convert_price(price, price_currency, valuation_currency, cap_data, company.get("price_fx_pair"), reference=reference, as_of=as_of)
    if price_rate is not None:
        notes.append(f"Listing price converted from {price_currency} to {valuation_currency} at FX {price_rate:.4f}; converted reference price {price:.2f} {valuation_currency}.")
        price_currency = valuation_currency
    share_ratio = float(company.get("share_ratio") or 1.0)
    if share_ratio <= 0:
        raise ValidationError("share_ratio must be positive")
    raw_shares = actuals.get("diluted_shares")
    if raw_shares is None:
        raw_shares = actuals.get("shares_outstanding")
    if raw_shares is None:
        raise ValidationError(f"verified share count missing for {cid}")
    shares = _finite(raw_shares, "shares") / share_ratio
    shares_outstanding = actuals.get("shares_outstanding")
    share_basis = str(actuals.get("share_basis") or ("diluted_weighted_average" if actuals.get("diluted_shares") is not None else "shares_outstanding"))
    bridge_input = dict(actuals.get("share_count_bridge") or {})
    share_count_bridge = {
        **bridge_input,
        "valuation_denominator_shares": shares,
        "denominator_basis": share_basis,
        "shares_outstanding_period_end": shares_outstanding,
        "period_alignment": (
            "latest reported diluted weighted-average share count is used for the current valuation denominator; a stale prior-year weighted average is not substituted for it"
            if "diluted" in share_basis
            else "shares outstanding used as current denomination basis"
        ),
        "subsequent_evidence_backed_targets": list(bridge_input.get("subsequent_evidence_backed_targets") or []),
        "buyback_double_count_policy": (
            "Negative net share-count changes from buybacks are not applied to the valuation denominator unless buyback cash outflow "
            "is explicitly modeled/deducted; positive dilution is applied only when SBC is added back to FCFF."
        ),
    }
    current_diluted = actuals.get("diluted_shares")
    if shares_outstanding is not None and current_diluted is not None and abs(float(shares_outstanding) - float(current_diluted)) / max(float(current_diluted), 1e-9) > 0.02:
        notes.append(
            f"Share-count basis: valuation uses {shares:.3f}m current diluted weighted-average shares; period-end shares outstanding are "
            f"{float(shares_outstanding):.3f}m. Weighted-average diluted and period-end basic counts are not interchangeable; current count is used "
            "and future buyback targets are not applied without modeled buyback cash outflow."
        )
    if share_ratio != 1.0:
        notes.append(f"{int(share_ratio) if share_ratio.is_integer() else share_ratio} ordinary shares per listed security/ADR; share count converted to {shares:.3f}m.")
    market_cap = price * shares
    claims = build_claims(actuals, shares)
    notes.extend(claims["warnings"])
    return {
        "company_id": cid,
        "ticker": ticker_value,
        "name": company.get("entity_name") or market.get("company_name") or ticker_value,
        "archetype": assumptions.get("archetype", "operating company"),
        "reporting_currency": currency,
        "valuation_currency": valuation_currency,
        "unit": unit,
        "price": price,
        "price_currency": price_currency,
        "shares": shares,
        "share_count_bridge": share_count_bridge,
        "market_cap": market_cap,
        "market_cap_provider": market.get("market_cap"),
        "market_source": market,
        "actuals": actuals,
        "claims": claims,
        "notes": company.get("notes", ""),
        "derived_notes": company.get("derived_notes", []),
        "fx_notes": notes,
        "reporting_to_valuation_rate": reporting_to_valuation_rate,
        "reit_inputs": company.get("reit_inputs"),
        "annual_filing": company.get("annual_filing"),
        "derived_currency": valuation_currency,
    }


def synthetic_cost_of_debt(actuals: dict, risk_free_rate: float) -> dict:
    """Coverage-based bounded assumption; the reported yield remains a cross-check."""
    interest = float(actuals.get("interest_expense", 0.0) or 0.0)
    debt = float(actuals.get("total_debt", 0.0) or 0.0)
    leases = float(actuals.get("lease_liabilities", actuals.get("finance_lease_liabilities", 0.0)) or 0.0)
    ebit = float(actuals.get("operating_income", actuals.get("operating_profit", 0.0)) or 0.0)
    reported_yield = interest / (debt + leases) if (debt + leases) > 0 and interest > 0 else None
    coverage = ebit / interest if interest > 0 and ebit > 0 else None
    resolved = resolve_cost_of_debt(risk_free_rate=risk_free_rate, coverage=coverage)
    return {
        "selected_pre_tax_cost_of_debt": resolved["rate"],
        "synthetic_spread": resolved["spread"],
        "basis": resolved["basis"] + "; synthetic credit-spread table anchored on currency risk-free rate",
        "tier": resolved["tier"],
        "reported_interest_yield": reported_yield,
        "interest_coverage": coverage,
        "interest_expense_present": interest > 0,
    }


def _is_financial(archetype: str) -> bool:
    normalized = str(archetype or "").lower()
    return any(token in normalized for token in FINANCIAL_ARCHETYPE_TOKENS)


def _is_reit(archetype: str) -> bool:
    return "reit" in str(archetype or "").lower()


def _resolve_risk_free(cap_data: dict, currency: str, reference, as_of) -> dict:
    """Resolve the sovereign risk-free rate for ``currency``.

    When a :class:`~invest.data.market_reference.MarketReference` is supplied and
    the currency is not already cached in ``cap_data``, the rate is fetched from
    a verified provider (with provenance). Otherwise the fixture value is used,
    preserving the deterministic USD/EUR path. A currency present in neither is
    a hard refusal — no silent default.
    """
    cached = (cap_data.get("risk_free_rates") or {}).get(currency)
    if cached is not None:
        return cached
    if reference is not None:
        resolved = as_of if as_of is not None else _utc_now()
        return reference.risk_free_rate(currency, resolved)
    raise ValidationError(f"no risk-free rate available for {currency!r}: not in snapshot and no market-reference service provided")


def _utc_now():
    from datetime import UTC, datetime

    return datetime.now(UTC)


def build_cost_of_capital(  # pylint: disable=too-many-branches,too-many-statements
    profile: dict,
    cap_data: dict,
    *,
    company_id: str | None = None,
    exposures: dict[str, float] | None = None,
    exposure_basis: str | None = None,
    beta_data: dict | None = None,
    reference=None,
    as_of=None,
) -> dict:
    """Transparent cost of capital with financial-institution and noisy-peer beta safeguards."""
    cid = company_id or profile.get("company_id")
    currency = profile["valuation_currency"]
    rf_info = _resolve_risk_free(cap_data, currency, reference, as_of)
    rf = float(rf_info["value_pct"]) / 100.0
    erp = float(cap_data["damodaran"]["ctryprem"]["mature_market_erp"])
    country_table = cap_data["damodaran"]["ctryprem"]["country_table"]
    if not exposures:
        exposures = {"United States": 1.0} if currency == "USD" else {}
    if not exposures:
        raise ValidationError(f"country exposures required for {cid}")
    crp_by_country = {country: float(country_table[country]["country_risk_premium"]) for country in exposures}
    # Explicit, single-sourced country-risk placement: CRP enters the discount
    # rate only. If a caller already embedded country risk in projected cash
    # flows, refuse rather than double-count (see market_reference contract).
    country_risk_in_cash_flows = bool((cap_data.get("country_risk") or {}).get("reflected_in_cash_flows", False))
    # If the risk-free is a sovereign-yield proxy that already embeds sovereign
    # credit spreads (e.g. the euro-area aggregate), adding the full country risk
    # premium would double-count it: zero the CRP and disclose.
    proxy_warnings = []
    if rf_info.get("status") == "verified_sovereign_proxy" or rf_info.get("sovereign_spread_warning"):
        if any(abs(v) > 1e-12 for v in crp_by_country.values()):
            proxy_warnings.append("country_risk_zeroed:risk_free_is_sovereign_proxy_with_embedded_spread to avoid double counting")
            crp_by_country = {country: 0.0 for country in exposures}
        country_risk_in_cash_flows = False
    assert_no_country_double_count(crp_by_country=crp_by_country, country_risk_in_cash_flows=country_risk_in_cash_flows)
    beta_data = beta_data or {}
    own_beta = float(beta_data["company_beta"]["beta"]) if beta_data.get("company_beta") and beta_data["company_beta"].get("beta") is not None else None
    peers = beta_data.get("peers", []) or []
    tax_resolution = resolve_tax_rate(historical_effective=profile["actuals"].get("cash_tax_rate"))
    if tax_resolution["refused"]:
        # No tax evidence: use a disclosed conditional estimate (broad band midpoint)
        # rather than aborting the whole analysis. The conditional basis is surfaced.
        tax_resolution = resolve_tax_rate(historical_effective=profile["actuals"].get("cash_tax_rate"), scenario_range=(0.15, 0.35))
        tax_resolution["conditional"] = True
        tax_resolution["warning"] = "cash tax rate unavailable; conditional estimate from a 15%-35% jurisdiction band; treat WACC as conditional"
    tax_rate = tax_resolution["rate"]
    tax_rate = min(0.35, max(0.0, tax_rate))
    market_equity = profile["market_cap"]
    market_debt = profile["claims"]["total_debt"] + profile["claims"]["leases"]
    target_de = market_debt / market_equity if market_equity > 0 else 0.0
    valid_peers = []
    excluded_peers = []
    for peer in peers:
        if peer.get("debt_to_equity") is None or float(peer["debt_to_equity"]) < 0:
            excluded_peers.append({"peer": peer.get("peer"), "reason": "negative or missing peer debt-to-equity; excluded from bottom-up beta"})
            continue
        valid_peers.append(peer)
    bottom_up = None
    beta_warnings = []
    if valid_peers:
        bottom_up = bottom_up_beta(
            [{"peer_id": p["peer"], "levered_beta": p["beta"], "tax_rate": p.get("tax_rate", tax_rate), "debt_to_equity": p.get("debt_to_equity", 0.0)} for p in valid_peers],
            target_tax_rate=tax_rate,
            target_debt_to_equity=target_de,
        )
        beta_warnings.extend(bottom_up["warnings"])
    if excluded_peers:
        beta_warnings.append("excluded_beta_peers:" + ",".join(str(item["peer"]) for item in excluded_peers))
    financial = _is_financial(profile.get("archetype", ""))
    peer_equity_median = None
    if valid_peers:
        betas = sorted(float(p["beta"]) for p in valid_peers)
        n = len(betas)
        peer_equity_median = betas[n // 2] if n % 2 else (betas[n // 2 - 1] + betas[n // 2]) / 2.0
    beta_choice_basis = ""
    beta_policy_warnings = []
    if financial:
        if own_beta is not None:
            beta_selected = own_beta
            beta_choice_basis = "financial_institution_company_equity_beta; industrial Hamada relevering not applied to bank/insurer balance sheets"
        elif peer_equity_median is not None:
            beta_selected = peer_equity_median
            beta_choice_basis = "financial_institution_peer_equity_beta_median; industrial Hamada not applied"
        else:
            beta_selected = own_beta
        beta_policy_warnings.append("financial_institution_beta_policy:industrial_debt_relevering_not_appropriate_deposits_and_regulatory_leverage")
        if bottom_up:
            beta_policy_warnings.append(f"industrial_relevered_bottom_up_beta_reported_for_cross_check_only:{bottom_up['relevered_beta']:.4f}")
    elif bottom_up is not None:
        rel_diff = abs(bottom_up["relevered_beta"] - own_beta) / abs(own_beta) if own_beta else None
        if own_beta is not None and (bottom_up["sample_size"] < 3 or (rel_diff is not None and rel_diff > 0.35)):
            # Credibility weighting avoids making either a noisy peer sample or a single regression
            # beta the sole determinant when the two disagree materially.
            own_weight = 0.67 if bottom_up["sample_size"] < 3 else 0.50
            beta_selected = own_weight * own_beta + (1.0 - own_weight) * bottom_up["relevered_beta"]
            reason = "fewer_than_three_peers" if bottom_up["sample_size"] < 3 else f"bottom_up_vs_company_beta_difference_{rel_diff:.0%}"
            beta_choice_basis = f"credibility-weighted beta: {own_weight:.0%} company beta + {1.0 - own_weight:.0%} bottom-up peer beta because {reason}; no single noisy beta dominates"
            beta_policy_warnings.append(f"beta_policy:{reason}:credibility_blend_company_{own_beta:.4f}_bottom_up_{bottom_up['relevered_beta']:.4f}->{beta_selected:.4f}")
        else:
            beta_selected = bottom_up["relevered_beta"]
            beta_choice_basis = "bottom-up peer beta (median unlevered relevered to target market D/E); peer count >=3 and within 35% of company beta"
    else:
        beta_selected = own_beta
        beta_choice_basis = "company beta fallback; no usable peer beta set"
    if beta_selected is None:
        raise ValidationError(f"no beta available for {cid}")
    if financial or _is_reit(profile.get("archetype", "")):
        cost_debt_info = {
            "selected_pre_tax_cost_of_debt": rf + 0.012,
            "synthetic_spread": 0.012,
            "basis": "financial/REIT illustrative spread; WACC not primary valuation basis (cost of equity/cap rate drive specialized model)",
            "reported_interest_yield": (float(profile["actuals"].get("interest_expense", 0.0)) / profile["claims"]["total_debt"]) if profile["claims"]["total_debt"] else None,
            "interest_coverage": None,
            "interest_expense_present": bool(profile["actuals"].get("interest_expense")),
            "tier": "tier_7",
            "assumption": "bounded assumption (financial/REIT illustrative, not credit-specific)",
            "warnings": ["Replace illustrative spread with observable debt yield when available; retained for baseline compatibility."],
        }
        observed = cost_debt_info["reported_interest_yield"]
        if cost_debt_info["interest_expense_present"] and observed == rf + 0.012:
            cost_debt_info["tier"] = "tier_1"
            cost_debt_info["basis"] = "observable reported interest yield"
            cost_debt_info["warnings"] = []
    else:
        cost_debt_info = synthetic_cost_of_debt(profile["actuals"], rf)
        if profile["actuals"].get("interest_expense") is None:
            beta_policy_warnings.append("interest_expense_missing:cost_of_debt_uses_250bp_conservative_spread")
    wacc_inputs = WaccInputs(
        risk_free_rate=rf,
        equity_risk_premium=erp,
        beta=beta_selected,
        pre_tax_cost_of_debt=cost_debt_info["selected_pre_tax_cost_of_debt"],
        tax_rate=tax_rate,
        market_value_equity=market_equity,
        market_value_debt=max(market_debt, 1e-6),
        target_debt_weight=None,
        target_equity_weight=None,
        debt_beta=0.0,
        country_exposures=exposures,
        crp_by_country=crp_by_country,
        include_country_risk_in_discount_rate=True,
        country_risk_reflected_in_cash_flows=False,
        currency=currency,
    )
    wacc_result = calculate_wacc(wacc_inputs)
    ke_result = cost_of_equity(
        risk_free_rate=rf,
        equity_risk_premium=erp,
        beta=beta_selected,
        country_exposures=exposures,
        crp_by_country=crp_by_country,
        include_country_risk_in_discount_rate=True,
        country_risk_reflected_in_cash_flows=False,
    )
    base_detail = dict(beta_data.get("company_beta") or {})
    base_range = dict(beta_data.get("beta_uncertainty_range") or base_detail.get("uncertainty_range") or {})
    if base_range:
        base_range["company_own_base"] = base_range.get("base")
        base_range["base"] = beta_selected
        base_range["low"] = min(float(base_range.get("low", beta_selected)), float(beta_selected), float(own_beta if own_beta is not None else beta_selected))
        base_range["high"] = max(float(base_range.get("high", beta_selected)), float(beta_selected), float(own_beta if own_beta is not None else beta_selected))
        base_range["includes_final_selected_beta"] = True
        base_detail["uncertainty_range"] = base_range
        beta_data = {**beta_data, "beta_uncertainty_range": base_range}
    base_detail["selected_cost_of_capital_beta"] = beta_selected
    base_detail["selected_beta_basis"] = beta_choice_basis
    if not base_detail.get("selection_basis"):
        base_detail["selection_basis"] = beta_choice_basis
    beta_data = {**beta_data, "company_beta": base_detail}
    beta_reliability_detail = beta_data.get("beta_reliability") or {}
    beta_reliability_detail = beta_data.get("beta_reliability") or {}
    if not beta_reliability_detail:
        detail = beta_data.get("company_beta") or {}
        detail_reliability = detail.get("reliability") or detail.get("status") or "unknown"
        beta_reliability_detail = {
            "status": detail_reliability,
            "raw_company_beta": detail.get("raw_beta", own_beta),
            "selected_company_beta": beta_selected,
            "uncertainty_range": base_range or detail.get("uncertainty_range"),
            "selection_basis": detail.get("selection_basis") or beta_choice_basis,
            "warnings": list(detail.get("warnings") or []),
        }
    beta_reliability_detail = {
        **beta_reliability_detail,
        "selected_company_beta": beta_selected,
        "uncertainty_range": base_range or beta_reliability_detail.get("uncertainty_range"),
    }
    if beta_reliability_detail.get("status") in {"low", "unreliable", "unavailable"}:
        beta_policy_warnings.append(f"beta_reliability_{beta_reliability_detail.get('status')}:central estimate requires peer/forecast consistency checks")
    if "domicile" in str(exposure_basis or "").lower():
        beta_policy_warnings.append("country_risk_premium_uses_domicile_exposure_proxy_not_revenue_or_asset_mix")
    if abs(sum(float(v) for v in exposures.values()) - 1.0) > 1e-6:
        beta_policy_warnings.append("country_exposure_weights_do_not_sum_to_one")
    warnings = list(wacc_result.get("warnings", [])) + beta_warnings + beta_policy_warnings + list(profile["claims"].get("warnings", [])) + proxy_warnings
    return {
        "company_id": cid,
        "currency": currency,
        "risk_free_rate": rf,
        "risk_free_source": rf_info,
        "equity_risk_premium": erp,
        "erp_source": cap_data["damodaran"]["ctryprem"]["source"],
        "country_exposures": exposures,
        "country_exposure_basis": exposure_basis or "explicit economic exposure weights supplied to valuation engine",
        "country_risk_premium_weighted": ke_result["country_risk_premium_in_discount_rate"],
        "country_risk_detail": ke_result["country_risk_detail"],
        "company_beta": own_beta,
        "company_beta_detail": beta_data.get("company_beta"),
        "beta_reliability": beta_reliability_detail,
        "beta_uncertainty_range": beta_data.get("beta_uncertainty_range") or ((beta_data.get("company_beta") or {}).get("uncertainty_range")),
        "beta_candidates": beta_data.get("beta_candidates") or ((beta_data.get("company_beta") or {}).get("candidates") or []),
        "beta_selection_basis": beta_data.get("selection_basis") or beta_choice_basis,
        "bottom_up_beta": bottom_up,
        "peer_equity_beta_median": peer_equity_median,
        "excluded_beta_peers": excluded_peers,
        "selected_beta": beta_selected,
        "beta_choice_basis": beta_choice_basis,
        "tax_rate": tax_rate,
        "tax_basis": {k: tax_resolution.get(k) for k in ("tier", "basis", "conditional", "warning") if tax_resolution.get(k) is not None},
        "cost_of_debt": cost_debt_info,
        "capital_structure": {
            "market_equity": market_equity,
            "market_debt": market_debt,
            "debt_weight": wacc_result["debt_weight"],
            "equity_weight": wacc_result["equity_weight"],
            "target_debt_to_equity": target_de,
            "basis": "current market-value capital structure; no separate target override",
        },
        "cost_of_equity": wacc_result["cost_of_equity"],
        "after_tax_cost_of_debt": wacc_result["after_tax_cost_of_debt"],
        "wacc": wacc_result["wacc"],
        "warnings": warnings,
    }


def apply_capex_accounting_correction(assumptions_rows: list[dict], profile: dict, horizon: int) -> tuple[list[dict], list[dict]]:
    """Scale a tangible-only capex forecast when material capitalised intangibles were omitted.

    If the forecast capex ratio equals the historical tangible-only ratio while the filer reports
    material intangible/software capex, the assumption is rescaled to the total-capex basis.
    """
    actuals = profile["actuals"]
    tangible = actuals.get("capex_tangible")
    intangible = actuals.get("capex_intangible")
    total = actuals.get("capex")
    revenue = actuals.get("revenue")
    if not tangible or intangible is None or total is None or not revenue or float(intangible) <= 0.1 * float(tangible):
        return assumptions_rows, []
    tangible_ratio = float(tangible) / float(revenue)
    total_ratio = float(total) / float(revenue)
    scale = float(total) / float(tangible)
    adjusted = []
    rows = copy.deepcopy(assumptions_rows)
    for row in rows:
        if row.get("metric") != "capex_pct_revenue":
            continue
        values = [float(v) for v in row.get("values", [])]
        if not values:
            continue
        mean_value = sum(values) / len(values)
        if abs(mean_value - tangible_ratio) <= 0.15 * tangible_ratio:
            row["values"] = [v * scale for v in values]
            row["rationale"] = (
                row.get("rationale", "") + " Deterministic accounting correction: forecast matched tangible-only capex ratio "
                f"{tangible_ratio:.2%} while total capex incl. capitalised intangibles is {total_ratio:.2%}; scaled by {scale:.3f}x."
            ).strip()
            row["accounting_correction"] = {"tangible_capex_ratio": tangible_ratio, "total_capex_ratio": total_ratio, "scale": scale, "horizon": horizon}
            adjusted.append({"metric": "capex_pct_revenue", "scale": scale, "tangible_capex_ratio": tangible_ratio, "total_capex_ratio": total_ratio, "new_values": row["values"]})
    return rows, adjusted
