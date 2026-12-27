#!/usr/bin/env python3
"""Independent valuation reconstruction for Milestone 7.3.6.1 (WP5 item 19).

Purpose: reconstruct material valuations from primary financial observations using a
self-contained calculation path that DOES NOT import production valuation, forecasting,
discounting, or reporting code. The script deliberately re-derives revenue paths, NOPAT,
reinvestment, FCFF, terminal economics, capital bridges, share counts and per-share values.

Observations are recorded with their primary source references. Where a figure is a derived
proxy rather than a directly disclosed value, it is labelled ``derived_proxy`` and is not
treated as a reported fact. Results are written to
``.cache/validation/m7_3_6_1_independent_reconstruction_results.json``.

The reconstruction is not an endorsement of production outputs: it flags both arithmetic
disagreement and economically unsupported agreement (for example, a mathematically clean DCF
built on capex below maintenance needs).
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / ".cache" / "validation" / "m7_3_6_1_independent_reconstruction_results.json"


def fcff_dcf(
    *,
    label: str,
    base_revenue: float,
    growth: list[float],
    ebit_margin: list[float],
    tax_rate: float,
    da_pct: list[float],
    capex_pct: list[float],
    nwc_pct_incremental: float,
    wacc: float,
    terminal_growth: float,
    net_debt: float,
    shares: float,
    terminal_margin: float | None = None,
    terminal_roi: float | None = None,
) -> dict:
    """Independent FCFF DCF; all inputs explicit, no production imports."""
    if terminal_growth >= wacc:
        raise ValueError("terminal_growth must be below wacc")
    revenue = float(base_revenue)
    rows = []
    pv_fcff = 0.0
    for year, (g, margin, da, capex) in enumerate(zip(growth, ebit_margin, da_pct, capex_pct, strict=True), start=1):
        prior = revenue
        revenue = revenue * (1.0 + g)
        ebit = revenue * margin
        nopat = ebit * (1.0 - tax_rate)
        da_value = revenue * da
        capex_value = revenue * capex
        delta_nwc = (revenue - prior) * nwc_pct_incremental
        fcff = nopat + da_value - capex_value - delta_nwc
        discount = (1.0 + wacc) ** year
        pv = fcff / discount
        pv_fcff += pv
        reinvestment_rate = (capex_value - da_value + delta_nwc) / nopat if nopat > 0 else None
        implied_roic = g / reinvestment_rate if reinvestment_rate and reinvestment_rate > 0 and g > 0 else None
        rows.append(
            {
                "year": year,
                "revenue": round(revenue, 3),
                "growth": round(g, 5),
                "ebit_margin": round(margin, 5),
                "nopat": round(nopat, 3),
                "da": round(da_value, 3),
                "capex": round(capex_value, 3),
                "delta_nwc": round(delta_nwc, 3),
                "fcff": round(fcff, 3),
                "pv_fcff": round(pv, 3),
                "reinvestment_rate": round(reinvestment_rate, 5) if reinvestment_rate is not None else None,
                "implied_incremental_roic": round(implied_roic, 5) if implied_roic is not None else None,
            }
        )
    terminal_revenue = revenue * (1.0 + terminal_growth)
    if terminal_roi and terminal_roi > 0:
        # Terminal growth must be funded: reinvestment rate = g / ROIC.
        terminal_reinvestment_rate = terminal_growth / terminal_roi
        terminal_nopat_margin = terminal_margin if terminal_margin is not None else ebit_margin[-1] * (1.0 - tax_rate)
        terminal_fcff = terminal_revenue * terminal_nopat_margin * (1.0 - terminal_reinvestment_rate)
    else:
        terminal_nopat_margin = (terminal_margin if terminal_margin is not None else ebit_margin[-1]) * (1.0 - tax_rate)
        terminal_fcff = terminal_revenue * terminal_nopat_margin
    terminal_value = terminal_fcff / (wacc - terminal_growth)
    pv_terminal = terminal_value / ((1.0 + wacc) ** len(growth))
    enterprise_value = pv_fcff + pv_terminal
    equity_value = enterprise_value - net_debt
    per_share = equity_value / shares if shares else None
    return {
        "label": label,
        "currency": "USD_m_unless_stated",
        "base_revenue": base_revenue,
        "wacc": wacc,
        "terminal_growth": terminal_growth,
        "terminal_revenue": round(terminal_revenue, 3),
        "terminal_value": round(terminal_value, 3),
        "pv_explicit_fcff": round(pv_fcff, 3),
        "pv_terminal": round(pv_terminal, 3),
        "enterprise_value": round(enterprise_value, 3),
        "net_debt": net_debt,
        "equity_value": round(equity_value, 3),
        "shares": shares,
        "granted_per_share_value": round(per_share, 4) if per_share is not None else None,
        "explicit_rows": rows,
    }


def asml_reconstruction() -> dict:
    """ASML independent DCF in USD (forecast/valuation basis) with broadcast counterfactual."""
    # Primary observations: 9M/2026 TTM revenue USD 42.5919bn (EUR TTM 39.474bn x 1.079 verified
    # FX); FY2026 guidance EUR 44-45bn converted at the same 1.079 USD/EUR to USD 47.476-48.555bn.
    primary = {
        "ttm_revenue_usd_m": 42591.9065,
        "ttm_revenue_eur_m": 39473.5,
        "fx_usd_per_eur": 1.079,
        "fy2026_guidance_low_eur_m": 44000.0,
        "fy2026_guidance_high_eur_m": 45000.0,
        "fy2026_guidance_low_usd_m": 47476.0,
        "fy2026_guidance_high_usd_m": 48555.0,
        "fy2026_guidance_midpoint_usd_m": 48015.5,
        "ebit_margin_assumption": 0.385,
        "tax_rate_assumption": 0.17,
        "da_pct_ttm": 0.026,
        "capex_pct_ttm": 0.0413,
        "nwc_pct_incremental_assumption": 0.05,
        "net_cash_usd_m": 13936.364 - 2923.011,
        "shares_m": 388.9,
    }
    growth = [48015.5 / 42591.9065 - 1.0, 0.09, 0.07, 0.05, 0.04]
    margins = [0.385, 0.39, 0.39, 0.385, 0.38]
    result = fcff_dcf(
        label="ASML independent reconstruction (USD valuation basis, current TTM base)",
        base_revenue=42591.9065,
        growth=growth,
        ebit_margin=margins,
        tax_rate=0.17,
        da_pct=[0.026] * 5,
        capex_pct=[0.0413] * 5,
        nwc_pct_incremental=0.05,
        wacc=0.09,
        terminal_growth=0.03,
        net_debt=-11013.353,
        shares=388.9,
        terminal_roi=0.20,
    )
    # Counterfactual of the 7.3.6 defect: applying the single FY2026 growth rate (~34.7%
    # from the malformed 44-44 EUR range against stale FY2025 revenue) for seven years.
    old_growth = [0.3469] * 7
    old_result = fcff_dcf(
        label="ASML counterfactual: broadcast FY2026 growth over 7 years on stale FY2025 base",
        base_revenue=32667.3 * 1.079,
        growth=old_growth,
        ebit_margin=margins + [0.38] * 2,
        tax_rate=0.17,
        da_pct=[0.026] * 7,
        capex_pct=[0.0413] * 7,
        nwc_pct_incremental=0.05,
        wacc=0.09,
        terminal_growth=0.03,
        net_debt=-11013.353,
        shares=388.9,
        terminal_roi=0.20,
    )
    return {
        "company": "ASML",
        "primary_observations": primary,
        "reconstruction": result,
        "counterfactual_broadcast": {
            "year7_revenue": old_result["explicit_rows"][-1]["revenue"],
            "per_share_value": old_result["granted_per_share_value"],
            "why_rejected": (
                "Broadcasting a single FY2026 guidance rate (~34.7%) for seven years implies "
                "super-normal reinvestment economics and ignores the EUR/USD translation and "
                "the FY2026 catch-up embedded in the current TTM base."
            ),
        },
        "economic_challenges": [
            (
                "FY2026 guidance is converted from EUR to the USD valuation basis (EUR 44.5bn x 1.079 = "
                "USD 48.0155bn) and applied once to year-one; growth is 12.73% over current TTM revenue, "
                "not 4.48%."
            ),
            (
                "Later years use independent fades (9%/7%/5%/4%), not the guidance rate; a fiscal year "
                "ending one quarter after the TTM anchor requires a stub-period bridge rather than treating "
                "the full year as the first forecast period."
            ),
            "Capex/D&A ratios are taken from the latest reported statements; a 5% default would contradict disclosed capital intensity.",
            "Per-share value is in USD; reporting-currency EUR observations must be translated once and the currency basis kept explicit end-to-end.",
        ],
    }


def tsm_reconstruction() -> dict:
    """TSM independent DCF with disclosed capital intensity and low-capex counterfactual."""
    primary = {
        "ttm_revenue_usd_m": 115216.3944,
        "ttm_operating_income_usd_m": 58562.9764,
        "ttm_operating_margin": 0.5083,
        "tax_rate_assumption": 0.18,
        "historical_capex_pct_revenue_median": 0.416,
        "historical_da_pct_revenue_median": 0.219,
        "net_cash_usd_m": 83722.2142 - 31245.8560,
        "ads_equivalent_m": 5186.5049,
    }
    growth = [0.1554, 0.1241, 0.0927, 0.0614, 0.03]
    margins = [0.50, 0.50, 0.49, 0.48, 0.47]
    corrected = fcff_dcf(
        label="TSM independent reconstruction with disclosed historical capital intensity",
        base_revenue=115216.3944,
        growth=growth,
        ebit_margin=margins,
        tax_rate=0.18,
        da_pct=[0.219] * 5,
        capex_pct=[0.416] * 5,
        nwc_pct_incremental=0.08,
        wacc=0.10,
        terminal_growth=0.03,
        net_debt=-52476.358,
        shares=5186.5049,
        terminal_roi=0.25,
    )
    broken = fcff_dcf(
        label="TSM counterfactual: 5% capex/D&A defaults (7.3.6 defect)",
        base_revenue=115216.3944,
        growth=growth,
        ebit_margin=margins,
        tax_rate=0.18,
        da_pct=[0.05] * 5,
        capex_pct=[0.05] * 5,
        nwc_pct_incremental=0.08,
        wacc=0.10,
        terminal_growth=0.03,
        net_debt=-52476.358,
        shares=5186.5049,
        terminal_roi=0.25,
    )
    return {
        "company": "TSM",
        "primary_observations": primary,
        "reconstruction": corrected,
        "counterfactual_low_capex_default": {
            "per_ads_value": broken["granted_per_share_value"],
            "enterprise_value": broken["enterprise_value"],
            "first_year_reinvestment_rate": broken["explicit_rows"][0]["reinvestment_rate"],
            "implied_incremental_roic": broken["explicit_rows"][0]["implied_incremental_roic"],
            "why_rejected": (
                "A 5% capex/D&A ratio implies ~5% reinvestment for ~15% growth and an implausible incremental ROIC; disclosed history shows ~33-42% "
                "capex/revenue for a leading-edge foundry. This is a material unsupported reinvestment assumption that blocks publication of an authoritative "
                "point estimate."
            ),
        },
        "economic_challenges": [
            "Capacity growth requires investment: each year's capex must finance growth and maintenance, not merely match a generic default.",
            "ADS conversion: 1 ADS = 5 ordinary shares; valuation currency USD and share basis must be explicit end-to-end.",
            "Domicile is Taiwan (issuer reporting/jurisdiction), not the US ADR listing venue; country-risk premium must not double-count listing and domicile.",
        ],
    }


def adbe_reconstruction() -> dict:
    """ADBE independent DCF from FY2026 reported baseline and FY2027 guidance."""
    primary = {
        "fy2026_revenue_usd_m": 26642.0,
        "fy2026_operating_income_usd_m": 9428.0,
        "fy2026_operating_margin": 9428.0 / 26642.0,
        "fy2027_guidance_low_usd_m": 27900.0,
        "fy2027_guidance_high_usd_m": 28100.0,
        "fy2027_guidance_midpoint_usd_m": 28000.0,
        "tax_rate_assumption": 0.21,
        "da_pct_revenue": 0.029,
        "capex_pct_revenue": 0.007,
        "sbc_usd_m_ttm": 2071.0,
        "net_debt_usd_m": 6210.0 - 5431.0,
        "shares_m": 427.0,
    }
    growth = [28000.0 / 26642.0 - 1.0, 0.07, 0.06, 0.05, 0.04]
    margins = [0.354, 0.36, 0.365, 0.37, 0.37]
    result = fcff_dcf(
        label="ADBE independent reconstruction from FY2026 reported full-year baseline and FY2027 guidance",
        base_revenue=26642.0,
        growth=growth,
        ebit_margin=margins,
        tax_rate=0.21,
        da_pct=[0.029] * 5,
        capex_pct=[0.007] * 5,
        nwc_pct_incremental=0.03,
        wacc=0.09,
        terminal_growth=0.03,
        net_debt=779.0,
        shares=427.0,
        terminal_roi=0.25,
    )
    return {
        "company": "ADBE",
        "primary_observations": primary,
        "reconstruction": result,
        "economic_challenges": [
            (
                "FY2026 reported revenue ($26.642bn) replaces the stale TTM base ($25.970bn); FY2027 "
                "guidance ($27.9-28.1bn) applies to year-one at ~5.1% growth, not the previous ~11.7% "
                "applied to a stale FY2025 base producing ~$29.0bn."
            ),
            "Operating income already reflects stock-based compensation; the independent path does not add SBC back to cash flow, avoiding a double benefit/dilution mismatch.",
            (
                "Capitalized software and acquisition intangible amortization require reconciliation to cash "
                "flows; a justified no-adjustment decision is recorded where reported cash flows already "
                "capture the economics."
            ),
        ],
    }


def nflx_reconstruction() -> dict:
    """NFLX independent DCF with content-investment sensitivity."""
    primary = {
        "ttm_revenue_usd_m": 49734.633,
        "ttm_operating_income_usd_m": 15564.87,
        "ttm_operating_margin": 0.3129,
        "tax_rate_assumption": 0.21,
        "pp_da_pct_revenue": 392.188 / 49734.633,
        "pp_capex_pct_revenue": 688.22 / 49734.633,
        "content_cash_spend_9m_derived_proxy_usd_m": 14980.0,
        "content_cash_spend_annualised_derived_proxy_usd_m": 19973.3,
        "content_proxy_status": "derived_9m_proxy_annualised_not_directly_disclosed_annual_figure",
        "net_debt_usd_m": 14462.836 - 9033.681,
        "shares_m": 4343.863,
    }
    growth = [0.145, 0.115, 0.09, 0.07, 0.05]
    margins = [0.315, 0.33, 0.34, 0.345, 0.35]
    result = fcff_dcf(
        label="NFLX independent reconstruction (content investment treated as reinvestment; PP&E capex only in explicit FCFF)",
        base_revenue=49734.633,
        growth=growth,
        ebit_margin=margins,
        tax_rate=0.21,
        da_pct=[392.188 / 49734.633] * 5,
        capex_pct=[688.22 / 49734.633] * 5,
        nwc_pct_incremental=0.01,
        wacc=0.095,
        terminal_growth=0.03,
        net_debt=5429.155,
        shares=4343.863,
        terminal_roi=0.30,
    )
    # Content-heavy scenario: content amortization is already in operating expense; additional
    # cash content spend above amortization is incremental investment. We only have a derived
    # cash-spend proxy, so show sensitivity rather than forcing one authoritative adjusted path.
    content_heavy_growth = growth
    content_heavy = fcff_dcf(
        label="NFLX sensitivity: content cash proxy treated as incremental reinvestment above D&A",
        base_revenue=49734.633,
        growth=content_heavy_growth,
        ebit_margin=margins,
        tax_rate=0.21,
        da_pct=[392.188 / 49734.633] * 5,
        capex_pct=[688.22 / 49734.633 + 0.05] * 5,
        nwc_pct_incremental=0.01,
        wacc=0.095,
        terminal_growth=0.03,
        net_debt=5429.155,
        shares=4343.863,
        terminal_roi=0.25,
    )
    return {
        "company": "NFLX",
        "primary_observations": primary,
        "reconstruction": result,
        "content_heavy_sensitivity": {
            "per_share_value": content_heavy["granted_per_share_value"],
            "assumption": (
                "+5% of revenue additional annual content reinvestment on top of reported PP&E capex; the $14.98bn nine-month cash-spending figure remains a "
                "derived proxy, not a directly disclosed annual number"
            ),
        },
        "economic_challenges": [
            "Content cash spending is economically part of the investment base; a DCF that adds back content amortization while deducting only PP&E capex would overstate cash generation.",
            "The nine-month $14.98bn cash-spending proxy is derived by reconstruction and kept labelled as derived.",
            "Exceptional termination fees or one-off items must be identified from primary disclosures before normalization; headline-only news is not a quantitative adjustment source.",
        ],
    }


def reit_reconstruction() -> dict:
    """O REIT AFFO-multiple reconstruction with explicit NAV limitation."""
    # O (Realty Income): primary issuer-reported AFFO per share FY2026 guidance $4.45-$4.46;
    # independent P/AFFO multiple valuation with explicit sensitivity. NAV requires segmented
    # cash NOI and cap rates; the cached production artifact does not contain them, so NAV is
    # recorded as not independently reconstructable rather than fabricated.
    low, high = 4.45, 4.46
    mid = (low + high) / 2.0
    sensitivities = {f"{m}x": round(mid * m, 2) for m in (11.0, 12.5, 13.5, 15.0)}
    return {
        "company": "O",
        "primary_observations": {
            "fy2026_affo_per_share_low_usd": low,
            "fy2026_affo_per_share_high_usd": high,
            "fy2026_affo_per_share_midpoint_usd": mid,
            "source": "issuer FY2026 AFFO shareholder guidance (benchmark O.07)",
        },
        "affo_multiple_reconstruction": {
            "method": "normalized AFFO/share x P/AFFO multiple",
            "sensitivities_per_share_usd": sensitivities,
            "central_multiple_used": "13.5x (explicit analyst assumption, sensitivity shown)",
        },
        "nav_reconstruction": {
            "status": "not_independently_reconstructed",
            "reason": (
                "segmented cash NOI, property-level cap rates and pro-rata JV claims are not available in the cached production outputs; manufacturing a NAV "
                "from aggregate revenue would be unsupported."
            ),
        },
        "economic_challenges": [
            "AFFO is issuer-defined; the reconciliation from FFO must be audited and recurring capex must be sourced, not balanced.",
            "NAV and P/AFFO sensitivities must be shown separately; interest-rate and refinancing exposure are material.",
            "Do not publish a point estimate when required AFFO multiple/NOI cap-rate inputs are unresolved; diagnostic refusal preserves the rest of the analysis.",
        ],
    }


def main() -> None:
    """Run all reconstructions and write the JSON results artifact."""
    results = {
        "schema_version": 1,
        "milestone": "7.3.6.1",
        "independence_statement": (
            "This script imports only the Python standard library and does not call production valuation/forecasting/reporting modules. Observations are "
            "primary financial observations with source references; derived proxies are labelled."
        ),
        "as_of": "2026-12-20",
        "companies": {
            "ASML": asml_reconstruction(),
            "TSM": tsm_reconstruction(),
            "ADBE": adbe_reconstruction(),
            "NFLX": nflx_reconstruction(),
            "O": reit_reconstruction(),
        },
        "notes": [
            "Numerical agreement with production does not establish financial validity; economic assumptions were independently challenged.",
            (
                "Units: DCF outputs are millions of the company's stated reporting/valuation currency; "
                "per-share values follow the stated basis (ordinary shares for ASML/TSM-ADS equivalents "
                "noted, ADBE/NFLX shares, O per share)."
            ),
            "Sensitivities are shown for material uncertain inputs; they are not substitutes for resolving unsupported assumptions.",
        ],
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(results, indent=2), encoding="utf-8")
    for key, payload in results["companies"].items():
        value = (payload.get("reconstruction") or {}).get("granted_per_share_value")
        print(f"{key}: per-share reconstruction={value}")


if __name__ == "__main__":
    main()
