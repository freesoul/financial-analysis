"""Milestone 7.2E-B — established accounting-diagnostic models.

Formulas follow the original published definitions. Each model exposes the raw components,
the score, an interpretation band and an applicability ``refused`` reason when the firm is
outside the model's population or the inputs are incomplete. A breach is a *statistical
anomaly*, never proof of fraud.

References (definitions transcribed, not paraphrased from memory):

* Beneish (1999) "The Detection of Earnings Manipulation", Financial Analysts Journal —
  8-variable probit/linear M-Score.
* Altman (1968) Z-Score (public manufacturers); Altman (1983) Z' (private);
  Altman (1995) Z'' (non-manufacturers / emerging markets).
* Piotroski (2000) "Value Investing: The Use of Historical Financial Statement Information",
  Journal of Accounting Research — 9 binary signals.
* Sloan (1996) accrual anomaly; balance-sheet accrual ratio (Richardson et al. 2005).
"""
# pylint: disable=missing-function-docstring, missing-class-docstring, import-outside-toplevel, too-many-arguments, too-few-public-methods, too-many-instance-attributes, too-many-boolean-expressions, invalid-name, redefined-outer-name, chained-comparison, unused-argument, line-too-long

from __future__ import annotations

from .context import safe_div

FINANCIAL_INDUSTRIES = frozenset({"bank", "insurance", "reit", "financial"})


def _is_financial(industry: str | None) -> bool:
    return (industry or "").strip().lower() in FINANCIAL_INDUSTRIES


def beneish_m_score(f: dict, p: dict, *, industry: str | None = None) -> dict:
    """Beneish 8-variable M-Score.

    Variables (current ``f`` vs prior ``p``):
      DSRI = (Receivables/Revenue)_t / (Receivables/Revenue)_{t-1}
      GMI  = GM_{t-1} / GM_t   (GM = (Revenue-COGS)/Revenue)
      AQI  = AQ_t / AQ_{t-1},  AQ = 1 - (CurrentAssets + PPE)/TotalAssets
      SGI  = Revenue_t / Revenue_{t-1}
      DEPI = DepRate_{t-1} / DepRate_t, DepRate = Depreciation/(Depreciation+PPE)
      SGAI = (SGA/Revenue)_t / (SGA/Revenue)_{t-1}
      LVGI = Lev_t / Lev_{t-1}, Lev = (CurrentLiab + TotalDebt)/TotalAssets
      TATA = (NetIncome - CashFlowOps)/TotalAssets
    M = -4.84 + 0.920*DSRI + 0.528*GMI + 0.404*AQI + 0.892*SGI + 0.115*DEPI
        - 0.172*SGAI + 4.679*TATA - 0.327*LVGI
    Threshold: M > -1.78 suggests a possible manipulator (anomaly, not proof).
    """
    if _is_financial(industry):
        return {"status": "refused", "reason": "Beneish M-Score is not applicable to financial firms (banks/insurers/REITs)."}
    need_cur = ("receivables", "revenue", "cogs", "current_assets", "ppe", "depreciation", "sga", "current_liabilities", "total_debt", "total_assets", "net_income", "operating_cash_flow")
    need_prior = ("receivables", "revenue", "cogs", "current_assets", "ppe", "depreciation", "sga", "current_liabilities", "total_debt", "total_assets")
    missing = [k for k in need_cur if f.get(k) is None] + [f"prior_{k}" for k in need_prior if p.get(k) is None]
    if missing:
        return {"status": "refused", "reason": f"insufficient inputs: {', '.join(missing)}"}

    # ratios current
    def dsri(cur, pri):
        return safe_div(safe_div(cur["receivables"], cur["revenue"]), safe_div(pri["receivables"], pri["revenue"]))

    def gm(d):
        return safe_div(d["revenue"] - d["cogs"], d["revenue"])

    def aq(d):
        return 1.0 - safe_div((d["current_assets"] + d["ppe"]), d["total_assets"])

    def dep_rate(d):
        return safe_div(d["depreciation"], d["depreciation"] + d["ppe"])

    def lev(d):
        return safe_div(d["current_liabilities"] + d["total_debt"], d["total_assets"])

    variables = {}
    variables["DSRI"] = dsri(f, p)
    variables["GMI"] = safe_div(gm(p), gm(f))
    variables["AQI"] = safe_div(aq(f), aq(p))
    variables["SGI"] = safe_div(f["revenue"], p["revenue"])
    variables["DEPI"] = safe_div(dep_rate(p), dep_rate(f))
    variables["SGAI"] = safe_div(safe_div(f["sga"], f["revenue"]), safe_div(p["sga"], p["revenue"]))
    variables["LVGI"] = safe_div(lev(f), lev(p))
    variables["TATA"] = safe_div(f["net_income"] - f["operating_cash_flow"], f["total_assets"])
    if any(v is None for v in variables.values()):
        return {"status": "refused", "reason": "a ratio is undefined (zero base)"}
    m = (
        -4.84
        + 0.920 * variables["DSRI"]
        + 0.528 * variables["GMI"]
        + 0.404 * variables["AQI"]
        + 0.892 * variables["SGI"]
        + 0.115 * variables["DEPI"]
        - 0.172 * variables["SGAI"]
        + 4.679 * variables["TATA"]
        - 0.327 * variables["LVGI"]
    )
    return {
        "status": "ok",
        "score": round(m, 4),
        "threshold": -1.78,
        "band": "possible_manipulator" if m > -1.78 else "no_anomaly",
        "variables": {k: round(v, 4) for k, v in variables.items()},
        "interpretation": "An M-Score above -1.78 is a statistical anomaly requiring investigation; it is not evidence of fraud.",
    }


def altman_z_score(f: dict, *, industry: str | None = None, variant: str = "public_manufacturing", market_value_equity: float | None = None) -> dict:
    """Altman Z-Score with selectable variant.

    public_manufacturing (1968):
      X1 = WC/TA, X2 = RE/TA, X3 = EBIT/TA, X4 = MVE/TL, X5 = Sales/TA
      Z = 1.2*X1 + 1.4*X2 + 3.3*X3 + 0.6*X4 + 1.0*X5
      bands: Z>2.99 safe, 1.81..2.99 grey, <1.81 distress.
    private (1983, Z'): X4 uses book equity; coefficients 0.717,0.847,3.107,0.420,0.998;
      bands >2.90 safe, 1.23..2.90 grey, <1.23 distress.
    non_manufacturer/emerging (Z''): drops X5; coefficients 6.56,3.26,6.72,1.05;
      bands >2.60 safe, 1.10..2.60 grey, <1.10 distress.
    """
    if _is_financial(industry):
        return {"status": "refused", "reason": "Altman Z-Score is not applicable to financial firms."}
    need = ["working_capital", "total_assets", "retained_earnings", "ebit", "total_liabilities", "revenue"]
    missing = [k for k in need if f.get(k) is None]
    if variant in ("public_manufacturing", "private") and f.get("total_liabilities") in (None, 0):
        missing.append("total_liabilities(nonzero)")
    if missing:
        return {"status": "refused", "reason": f"insufficient inputs: {', '.join(missing)}"}
    ta = f["total_assets"]
    x1 = safe_div(f["working_capital"], ta)
    x2 = safe_div(f["retained_earnings"], ta)
    x3 = safe_div(f["ebit"], ta)
    x5 = safe_div(f["revenue"], ta)
    if variant == "non_manufacturer_emerging":
        equity = market_value_equity if market_value_equity is not None else f.get("equity")
        x4 = safe_div(equity, f["total_liabilities"])
        z = 6.56 * x1 + 3.26 * x2 + 6.72 * x3 + 1.05 * x4
        bands = (2.60, 1.10)
    elif variant == "private":
        x4 = safe_div(f.get("equity"), f["total_liabilities"])
        z = 0.717 * x1 + 0.847 * x2 + 3.107 * x3 + 0.420 * x4 + 0.998 * x5
        bands = (2.90, 1.23)
    else:
        mve = market_value_equity if market_value_equity is not None else f.get("equity")
        x4 = safe_div(mve, f["total_liabilities"])
        z = 1.2 * x1 + 1.4 * x2 + 3.3 * x3 + 0.6 * x4 + 1.0 * x5
        bands = (2.99, 1.81)
    if z is None:
        return {"status": "refused", "reason": "score undefined (zero-denominator)"}
    safe, distress = bands
    band = "safe" if z > safe else ("distress" if z < distress else "grey")
    return {"status": "ok", "variant": variant, "score": round(z, 4), "safe_threshold": safe, "distress_threshold": distress, "band": band}


def piotroski_f_score(f: dict, p: dict, *, industry: str | None = None) -> dict:
    """Piotroski (2000) 9-signal F-Score (0-9). Requires prior-year comparatives.

    Profitability: ROA>0; CFO>0; ΔROA>0; CFO>ROA (accrual). Leverage/liquidity/source:
    Δ(long-term debt)/TA<0; Δcurrent ratio>0; no new equity. Operating efficiency:
    Δgross margin>0; Δasset turnover>0.
    """
    if _is_financial(industry):
        return {"status": "refused", "reason": "Piotroski F-Score is designed for non-financial firms."}
    need_cur = ("net_income", "total_assets", "operating_cash_flow", "long_term_debt", "current_assets", "current_liabilities", "revenue", "cogs")
    need_prior = ("net_income", "total_assets", "long_term_debt", "current_assets", "current_liabilities", "revenue", "cogs", "equity")
    missing = [k for k in need_cur if f.get(k) is None] + [f"prior_{k}" for k in need_prior if p.get(k) is None]
    if missing:
        return {"status": "refused", "reason": f"insufficient inputs: {', '.join(missing)}"}
    roa = safe_div(f["net_income"], f["total_assets"])
    roa_p = safe_div(p["net_income"], p["total_assets"])
    cfo = f["operating_cash_flow"]
    cr = safe_div(f["current_assets"], f["current_liabilities"])
    cr_p = safe_div(p["current_assets"], p["current_liabilities"])
    gm = safe_div(f["revenue"] - f["cogs"], f["revenue"])
    gm_p = safe_div(p["revenue"] - p["cogs"], p["revenue"])
    at = safe_div(f["revenue"], f["total_assets"])
    at_p = safe_div(p["revenue"], p["total_assets"])
    if None in (roa, roa_p, cr, cr_p, gm, gm_p, at, at_p):
        return {"status": "refused", "reason": "a ratio is undefined (zero base)"}
    signals = {
        "roa_positive": roa > 0,
        "cfo_positive": cfo > 0,
        "roa_increase": roa > roa_p,
        "cfo_exceeds_roa": cfo > f["net_income"],  # CFO/TA > ROA  <=>  CFO > NI
        "leverage_decrease": safe_div(f["long_term_debt"] - p["long_term_debt"], f["total_assets"]) < 0,
        "current_ratio_increase": cr > cr_p,
        "no_equity_issue": f.get("equity", 0) <= p.get("equity", 0) + 1e-9,
        "gross_margin_increase": gm > gm_p,
        "asset_turnover_increase": at > at_p,
    }
    score = sum(1 for v in signals.values() if v)
    band = "strong" if score >= 7 else ("weak" if score <= 3 else "average")
    return {"status": "ok", "score": score, "band": band, "signals": signals}


def accrual_ratios(f: dict, p: dict) -> dict:
    """Sloan / balance-sheet accrual measures (higher = lower earnings quality)."""
    ni, cfo, ta = f.get("net_income"), f.get("operating_cash_flow"), f.get("total_assets")
    ta_p = p.get("total_assets")
    cash_flow_accrual = safe_div((ni - cfo), ta) if None not in (ni, cfo, ta) else None
    bs_accrual = safe_div((ni - cfo), ta_p) if None not in (ni, cfo, ta_p) else None
    return {
        "cash_flow_accrual_ratio": round(cash_flow_accrual, 6) if cash_flow_accrual is not None else None,
        "balance_sheet_accrual_ratio": round(bs_accrual, 6) if bs_accrual is not None else None,
        "note": "(NetIncome - CFO)/TotalAssets; a positive value means earnings exceed cash and may reflect accruals.",
    }
