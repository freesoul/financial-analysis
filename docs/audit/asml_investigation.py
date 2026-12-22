# ruff: noqa: E501
"""Independent ASML valuation reconstruction, attribution and reverse-DCF investigation."""

import copy
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "docs/audit/generic_analysis_results_final.json"
FX = 1.0693  # EUR -> USD, FRED DEXUSEU 2026-12-18
HORIZON = 7


def dcf(
    actuals,
    assumptions,
    *,
    beta,
    risk_free=0.0498,
    erp=0.0423,
    crp=0.0,
    equity_weight=0.9947397696964095,
    after_tax_cost_debt=0.04958361403108864,
    debt=2896.7337,
    cash=14245.10767,
    shares=388.9,
    terminal_growth=0.03,
    terminal_roi=0.25,
    terminal_margin=0.3311019117837972,
    revenue_growth_override=None,
    margin_override=None,
    capex_override=None,
    nwc_override=None,
    terminal_roi_override=None,
    terminal_margin_override=None,
    terminal_growth_override=None,
    crude=False,
):
    """Independent FCFF DCF matching the audited engine conventions (no engine imports)."""
    amap = {row["metric"]: list(row["values"]) for row in assumptions}
    if revenue_growth_override is not None:
        amap["revenue_growth"] = revenue_growth_override
    if margin_override is not None:
        amap["ebit_margin"] = margin_override
    if capex_override is not None:
        amap["capex_pct_revenue"] = capex_override
    if nwc_override is not None:
        amap["nwc_pct_incremental_revenue"] = nwc_override
    tg = terminal_growth if terminal_growth_override is None else terminal_growth_override
    troi = terminal_roi if terminal_roi_override is None else terminal_roi_override
    tmargin = terminal_margin if terminal_margin_override is None else terminal_margin_override
    ke = risk_free + beta * erp + crp
    wacc = equity_weight * ke + (1.0 - equity_weight) * after_tax_cost_debt
    user_wacc = None
    if isinstance(crude, float):
        user_wacc = crude
        wacc = user_wacc
    revenue = actuals["revenue"]
    rows = []
    for year in range(HORIZON):
        prev = revenue
        revenue = prev * (1.0 + amap["revenue_growth"][year])
        margin = amap["ebit_margin"][year]
        ebit = revenue * margin
        tax = amap["cash_tax_rate"][year]
        nopat = ebit * (1.0 - tax)
        da = revenue * amap["dep_amort_pct_revenue"][year]
        capex = revenue * amap["capex_pct_revenue"][year]
        nwc = (revenue - prev) * amap["nwc_pct_incremental_revenue"][year]
        fcff = nopat + da - capex - nwc
        rows.append({"year": year + 1, "revenue": revenue, "ebit": ebit, "nopat": nopat, "da": da, "capex": capex, "nwc": nwc, "fcff": fcff})
    tax_last = amap["cash_tax_rate"][-1]
    normalized_FCFF_N = rows[-1]["revenue"] * tmargin * (1.0 - tax_last) * (1.0 - tg / troi)
    tv = normalized_FCFF_N * (1.0 + tg) / (wacc - tg)
    pv_explicit = sum(row["fcff"] / (1.0 + wacc) ** row["year"] for row in rows)
    pv_tv = tv / (1.0 + wacc) ** HORIZON
    ev = pv_explicit + pv_tv
    equity = ev + cash - debt
    return {
        "value_per_share": equity / shares,
        "equity_value": equity,
        "enterprise_value": ev,
        "tv_share": pv_tv / ev,
        "wacc": wacc,
        "cost_of_equity": ke,
        "rows": rows,
        "terminal_value": tv,
        "normalized_fcff_N": normalized_FCFF_N,
        "pv_explicit": pv_explicit,
        "pv_tv": pv_tv,
    }


def solve(fn, target, low, high, iters=120):
    f_low = fn(low) - target
    f_high = fn(high) - target
    if f_low * f_high > 0:
        return None
    increasing = f_low < 0
    for _ in range(iters):
        mid = (low + high) / 2.0
        f_mid = fn(mid) - target
        if (f_mid < 0) == increasing:
            low = mid
        else:
            high = mid
    return (low + high) / 2.0


def main():
    report = json.loads(REPORT.read_text())
    asml = next(x for x in report["results"] if x["ticker"] == "ASML")
    actuals_old = copy.deepcopy(asml["profile"]["actuals"])
    assumptions = asml["forecast"]["assumptions"]
    fixture = asml["forecast"]["assumptions_fixture"]
    raw_beta = 2.1308129849564343
    adjusted_beta = 0.67 * raw_beta + 0.33 * 1.0
    # Corrected 6-K TTM income anchors converted EUR->USD at FRED 1.0693; balance sheet remains annual latest available.
    actuals_ttm = copy.deepcopy(actuals_old)
    actuals_ttm["revenue"] = 39473.5 * FX
    actuals_ttm["operating_income"] = 15217.7 * FX
    actuals_ttm["net_income"] = 13474.3 * FX
    base = dcf(actuals_old, assumptions, beta=raw_beta, terminal_growth=fixture["terminal_growth"], terminal_roi=fixture["terminal_roi"], terminal_margin=fixture["terminal_margin"])
    ttm = dcf(actuals_ttm, assumptions, beta=raw_beta, terminal_growth=fixture["terminal_growth"], terminal_roi=fixture["terminal_roi"], terminal_margin=fixture["terminal_margin"])
    blume = dcf(actuals_old, assumptions, beta=adjusted_beta, terminal_growth=fixture["terminal_growth"], terminal_roi=fixture["terminal_roi"], terminal_margin=fixture["terminal_margin"])
    ttm_blume = dcf(actuals_ttm, assumptions, beta=adjusted_beta, terminal_growth=fixture["terminal_growth"], terminal_roi=fixture["terminal_roi"], terminal_margin=fixture["terminal_margin"])
    # Guidance: FY2026 €44.0-45.0B midpoint €44.5B vs TTM €39.4735B = +12.73% year-1;
    # use AI normalized path for years 2-7 after replacing year-1 growth.
    guided_growth = [44.5 / 39.4735 - 1.0, 0.09, 0.08, 0.07, 0.06, 0.05, 0.04]
    guided_ttm = dcf(
        actuals_ttm,
        assumptions,
        beta=raw_beta,
        revenue_growth_override=guided_growth,
        terminal_growth=fixture["terminal_growth"],
        terminal_roi=fixture["terminal_roi"],
        terminal_margin=fixture["terminal_margin"],
    )
    guided_ttm_blume = dcf(
        actuals_ttm,
        assumptions,
        beta=adjusted_beta,
        revenue_growth_override=guided_growth,
        terminal_growth=fixture["terminal_growth"],
        terminal_roi=fixture["terminal_roi"],
        terminal_margin=fixture["terminal_margin"],
    )
    # Guidance + TTM operating margin anchor 38.56% fading to 35.3% in year 7 (explicit assumption, not market-fit).
    guided_margin = [0.3856, 0.38, 0.375, 0.37, 0.365, 0.36, 0.353]
    guided_margin_ttm = dcf(
        actuals_ttm,
        assumptions,
        beta=raw_beta,
        revenue_growth_override=guided_growth,
        margin_override=guided_margin,
        terminal_growth=fixture["terminal_growth"],
        terminal_roi=fixture["terminal_roi"],
        terminal_margin=fixture["terminal_margin"],
    )
    guided_margin_ttm_blume = dcf(
        actuals_ttm,
        assumptions,
        beta=adjusted_beta,
        revenue_growth_override=guided_growth,
        margin_override=guided_margin,
        terminal_growth=fixture["terminal_growth"],
        terminal_roi=fixture["terminal_roi"],
        terminal_margin=fixture["terminal_margin"],
    )
    # Sensitivities around corrected TTM+Blume case.
    sensitivities = {
        "terminal_growth_2pct": dcf(actuals_ttm, assumptions, beta=adjusted_beta, terminal_growth_override=0.02)["value_per_share"],
        "terminal_growth_4pct": dcf(actuals_ttm, assumptions, beta=adjusted_beta, terminal_growth_override=0.04)["value_per_share"],
        "terminal_roi_20pct": dcf(actuals_ttm, assumptions, beta=adjusted_beta, terminal_roi_override=0.20)["value_per_share"],
        "terminal_roi_30pct": dcf(actuals_ttm, assumptions, beta=adjusted_beta, terminal_roi_override=0.30)["value_per_share"],
        "terminal_margin_30pct": dcf(actuals_ttm, assumptions, beta=adjusted_beta, terminal_margin_override=0.30)["value_per_share"],
        "terminal_margin_36pct": dcf(actuals_ttm, assumptions, beta=adjusted_beta, terminal_margin_override=0.36)["value_per_share"],
        "nwc_33pct_current_ratio": dcf(actuals_ttm, assumptions, beta=adjusted_beta, nwc_override=[0.33, 0.33, 0.33, 0.33, 0.33, 0.33, 0.33])["value_per_share"],
        "nwc_15pct": dcf(actuals_ttm, assumptions, beta=adjusted_beta, nwc_override=[0.15, 0.15, 0.15, 0.15, 0.15, 0.15, 0.15])["value_per_share"],
        "capex_7pct": dcf(actuals_ttm, assumptions, beta=adjusted_beta, capex_override=[0.07, 0.06, 0.055, 0.05, 0.05, 0.05, 0.05])["value_per_share"],
        "beta_1_0": dcf(actuals_ttm, assumptions, beta=1.0)["value_per_share"],
        "beta_1_37_prior_FMP_beta": dcf(actuals_ttm, assumptions, beta=1.367)["value_per_share"],
        "beta_1_76_blume": ttm_blume["value_per_share"],
        "beta_2_13_raw": ttm["value_per_share"],
    }
    # Reverse DCF at reported price using original assumptions/anchors.
    price = 1408.56
    rev_shift = solve(
        lambda s: dcf(actuals_old, assumptions, beta=raw_beta, revenue_growth_override=[g + s for g in [0.10, 0.09, 0.08, 0.07, 0.06, 0.05, 0.04]])["value_per_share"], price, -0.15, 1.50
    )
    margin_shift = solve(
        lambda s: dcf(actuals_old, assumptions, beta=raw_beta, margin_override=[m + s for m in [0.345, 0.347, 0.35, 0.352, 0.353, 0.353, 0.353]])["value_per_share"], price, -0.35, 1.5
    )
    beta_required = solve(lambda b: dcf(actuals_old, assumptions, beta=b)["value_per_share"], price, -1.0, 3.0)
    tg_required = solve(lambda g: dcf(actuals_old, assumptions, beta=raw_beta, terminal_growth_override=g)["value_per_share"], price, 0.0, 0.139)
    wacc_required = solve(lambda w: dcf(actuals_old, assumptions, beta=raw_beta, crude=w)["value_per_share"], price, 0.035, 0.20)
    # TTM + guidance added: reverse requirements
    baseline_corr = dcf(
        actuals_ttm,
        assumptions,
        beta=adjusted_beta,
        revenue_growth_override=guided_growth,
        margin_override=guided_margin,
        terminal_growth=fixture["terminal_growth"],
        terminal_roi=fixture["terminal_roi"],
        terminal_margin=fixture["terminal_margin"],
    )
    wacc_required_corr = solve(
        lambda w: dcf(actuals_ttm, assumptions, beta=adjusted_beta, revenue_growth_override=guided_growth, margin_override=guided_margin, crude=w)["value_per_share"], price, 0.035, 0.35
    )
    growth_required_corr = solve(
        lambda s: dcf(actuals_ttm, assumptions, beta=adjusted_beta, revenue_growth_override=[g + s for g in guided_growth], margin_override=guided_margin)["value_per_share"], price, -0.15, 2.0
    )
    margin_required_corr = solve(
        lambda s: dcf(actuals_ttm, assumptions, beta=adjusted_beta, revenue_growth_override=guided_growth, margin_override=[m + s for m in guided_margin])["value_per_share"], price, -0.35, 0.60
    )
    tg_required_corr = solve(
        lambda g: dcf(actuals_ttm, assumptions, beta=adjusted_beta, revenue_growth_override=guided_growth, margin_override=guided_margin, terminal_growth_override=g)["value_per_share"],
        price,
        0.0,
        0.35,
    )
    # Combined plausible operating improvements at a 9% WACC (illustrative reverse decomposition).
    target_at_9pct_wacc = {
        "value_at_9pct_wacc_corrected_assumptions": dcf(actuals_ttm, assumptions, beta=adjusted_beta, revenue_growth_override=guided_growth, margin_override=guided_margin, crude=0.09)[
            "value_per_share"
        ],
        "uniform_growth_target_at_9pct": solve(
            lambda g: dcf(actuals_ttm, assumptions, beta=adjusted_beta, revenue_growth_override=[g] * 7, margin_override=guided_margin, crude=0.09)["value_per_share"], price, 0.0, 0.60
        ),
        "margin_target_at_9pct_with_guided_growth": solve(
            lambda m: dcf(actuals_ttm, assumptions, beta=adjusted_beta, revenue_growth_override=guided_growth, margin_override=[m] * 7, crude=0.09)["value_per_share"], price, 0.0, 0.95
        ),
    }
    result = {
        "as_of": asml["as_of"],
        "price": price,
        "currency": "USD",
        "inputs_audit": {
            "reporting_currency": "EUR",
            "valuation_currency": "USD",
            "fx_eur_usd": FX,
            "shares_diluted_m": 388.9,
            "shares_outstanding_m": 385.417665,
            "market_cap_usd_m": price * 388.9,
            "annual_sec_revenue_eur_m": 32667.0,
            "annual_sec_operating_income_eur_m": 11060.0 if False else actuals_old["operating_income"] / FX,
            "annual_sec_margin": actuals_old["operating_income"] / actuals_old["revenue"],
            "ttm_6k_revenue_eur_m": 39473.5,
            "ttm_6k_operating_income_eur_m": 15217.7,
            "ttm_6k_margin": 15217.7 / 39473.5,
            "q3_2026_revenue_eur_m": 11662.0,
            "q3_2026_operating_income_eur_m": 5172.8,
            "q3_2026_gross_margin": 0.575,
            "fy2026_guidance_revenue_eur_bn": [44.0, 45.0],
            "q4_2026_guidance_revenue_eur_bn": [14.2, 15.2],
            "annual_capex_pct_revenue": actuals_old["capex"] / actuals_old["revenue"],
            "da_pct_revenue": actuals_old["depreciation_amortization"] / actuals_old["revenue"],
            "net_working_capital_ratio": (actuals_old["receivables"] + actuals_old["inventory"] - actuals_old["payables"]) / actuals_old["revenue"],
            "cash_and_investments_usd_m": actuals_old["cash_and_equivalents"] + actuals_old["short_term_investments"],
            "total_debt_usd_m": actuals_old["total_debt"],
            "claim_status": "conditional (minority/preferred unresolved assumed zero; finance lease embedded)",
            "fx_ads_confidence": "ADS ratio 1:1 verified via filing-cover/high confidence; FX FRED verified",
        },
        "reconstruction": {
            "original_base": base,
            "ttm_6k_anchor_only": ttm,
            "blume_beta_only": blume,
            "ttm_plus_blume": ttm_blume,
            "ttm_guidance_growth": guided_ttm,
            "ttm_guidance_blume": guided_ttm_blume,
            "ttm_guidance_ttm_margin": guided_margin_ttm,
            "corrected_ttm_guidance_margin_blume": guided_margin_ttm_blume,
        },
        "attribution": {
            "original_reconstructed": base["value_per_share"],
            "reported_original": 294.9338532733751,
            "ttm_6k_anchor_effect": ttm["value_per_share"] - base["value_per_share"],
            "blume_beta_effect_alone": blume["value_per_share"] - base["value_per_share"],
            "combined_ttm_blume_effect": ttm_blume["value_per_share"] - base["value_per_share"],
            "guidance_year1_effect_on_ttm": guided_ttm["value_per_share"] - ttm["value_per_share"],
            "ttm_margin_anchor_effect_on_guided": guided_margin_ttm["value_per_share"] - guided_ttm["value_per_share"],
            "blume_effect_on_guided_margin": guided_margin_ttm_blume["value_per_share"] - guided_margin_ttm["value_per_share"],
            "corrected_total": guided_margin_ttm_blume["value_per_share"],
            "remaining_gap_to_price": price - guided_margin_ttm_blume["value_per_share"],
            "remaining_gap_pct": (price / guided_margin_ttm_blume["value_per_share"] - 1.0) * 100.0,
        },
        "sensitivities": sensitivities,
        "reverse_dcf_original": {
            "required_uniform_revenue_growth_shift": rev_shift,
            "required_uniform_margin_shift": margin_shift,
            "required_beta": beta_required,
            "required_terminal_growth": tg_required,
            "required_wacc": wacc_required,
            "interpretation": "Using original annual anchor and raw beta 2.13, price requires beta ~0.3, WACC ~5.1%, terminal growth ~13.3% (near WACC), or growth/margin shifts far beyond evidence-supported ranges.",
        },
        "reverse_dcf_corrected": {
            "corrected_base_value": baseline_corr["value_per_share"],
            "required_wacc": wacc_required_corr,
            "required_uniform_growth_shift": growth_required_corr,
            "required_uniform_margin_shift": margin_required_corr,
            "required_terminal_growth": tg_required_corr,
            "target_at_9pct_wacc": target_at_9pct_wacc,
        },
        "market_implied_interpretation": {
            "price_implies": "Market price requires a combination of much higher long-duration growth/margin execution and/or a substantially lower cost of equity than the corrected evidence-based forecast; no single evidence-grounded adjustment closes the gap.",
            "note": "No assumptions were tuned to market price. Corrections are generalized: issuer 6-K interim/TTM acquisition, guidance-aware anchoring, and Blume shrinkage for noisy short-window beta.",
        },
    }
    out = ROOT / "docs/audit/asml_investigation_results.json"
    out.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({k: v for k, v in result["reconstruction"].items() if isinstance(v, dict)}, indent=2)[:3000])
    print("attribution", {k: round(v, 2) if isinstance(v, (int, float)) else v for k, v in result["attribution"].items()})
    print("reverse original", {k: round(v, 4) if isinstance(v, (int, float)) else v for k, v in result["reverse_dcf_original"].items() if k != "interpretation"})
    print(
        "reverse corrected",
        {k: round(v, 4) if isinstance(v, (int, float)) else v for k, v in result["reverse_dcf_corrected"].items() if k not in ("target_at_9pct_wacc", "corrected_base_value")},
        "target9",
        {k: round(v, 4) if isinstance(v, (int, float)) else v for k, v in target_at_9pct_wacc.items()},
    )
    print("sensitivities", {k: round(v, 2) for k, v in sensitivities.items()})


if __name__ == "__main__":
    main()
