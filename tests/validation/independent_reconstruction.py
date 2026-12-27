# ruff: noqa: B007, E401, I001, F401, PTH123, SIM115
import json, math
from pathlib import Path
from invest.cases.valuation_report import build_valuation_report

r = build_valuation_report()
fx = json.load(open("fixtures/real/valuation/valuation_assumptions.json"))
out = {}


def dcf(
    cid,
    *,
    double_growth=False,
    lease_override=None,
    debt_override=None,
    minority_override=None,
    preferred_override=None,
    shares_override=None,
    wacc_override=None,
    capex_mult=1.0,
    assumptions_override=None,
):
    c = r["companies"][cid]
    p = c["profile"]
    ac = p["actuals"]
    cl = dict(c["claims"])
    cc = c["cost_of_capital"]
    f = fx["companies"][cid]
    ass = assumptions_override or c["assumptions"]
    amap = {a["metric"]: a["values"] for a in ass}
    shares = float(shares_override if shares_override is not None else cl["diluted_shares"])
    wacc = float(wacc_override if wacc_override is not None else cc["wacc"])
    rev = float(ac["revenue"])
    rows = []
    sbc_addback_flag = False
    for t in range(5):
        prev = rev
        rev = prev * (1 + float(amap["revenue_growth"][t]))
        ebit = rev * float(amap["ebit_margin"][t])
        tax = float(amap["cash_tax_rate"][t])
        nopat = ebit * (1 - tax)
        da = rev * float(amap["dep_amort_pct_revenue"][t])
        capex = rev * float(amap["capex_pct_revenue"][t]) * capex_mult
        nwc = (rev - prev) * float(amap["nwc_pct_incremental_revenue"][t])
        sbc = rev * float(amap.get("sbc_pct_revenue", [0] * 5)[t]) if sbc_addback_flag else 0.0
        fcff = nopat + da - capex - nwc + sbc
        rows.append(dict(rev=rev, ebit=ebit, nopat=nopat, fcff=fcff))
    g = float(f["terminal_growth"])
    roi = float(f["terminal_roi"])
    tm = float(f.get("terminal_margin") or 0)
    term_margin = tm if tm > 0 else rows[-1]["ebit"] / rows[-1]["rev"]
    taxlast = float(amap["cash_tax_rate"][-1])
    norm = rows[-1]["rev"] * term_margin * (1 - taxlast) * (1 - g / roi)
    tv = norm * ((1 + g) ** 2 if double_growth else (1 + g)) / (wacc - g)
    pv_explicit = sum(row["fcff"] / (1 + wacc) ** (i + 1) for i, row in enumerate(rows))
    pv_tv = tv / (1 + wacc) ** 5
    ev = pv_explicit + pv_tv
    leases = float(lease_override if lease_override is not None else cl["leases"])
    debt = float(debt_override if debt_override is not None else cl["total_debt"])
    minority = float(minority_override if minority_override is not None else cl["minority_interest"])
    preferred = float(preferred_override if preferred_override is not None else cl.get("preferred_stock", 0))
    other = float(cl.get("other_claims", 0))
    eq = ev + float(cl["excess_cash"]) - debt - leases - minority - preferred - other
    return dict(ps=eq / shares, ev=ev, equity=eq, tvshare=pv_tv / ev, tv=tv, norm=norm, pv_explicit=pv_explicit, pv_tv=pv_tv, shares=shares, wacc=wacc)


def assumptions_with_capex(cid, factor):
    rows = json.loads(json.dumps(r["companies"][cid]["assumptions"]))
    for row in rows:
        if row["metric"] == "capex_pct_revenue":
            row["values"] = [v * factor for v in row["values"]]
    return rows


for cid in ["microsoft", "ferrari", "delta", "tsmc", "xom", "salesforce", "caterpillar"]:
    c = r["companies"][cid]
    base = dcf(cid)
    variants = {
        "double_growth": dcf(cid, double_growth=True)["ps"],
        "no_lease_claim": dcf(cid, lease_override=0)["ps"],
        "no_minority": dcf(cid, minority_override=0)["ps"],
        "no_preferred": dcf(cid, preferred_override=0)["ps"],
        "no_dilution_share_factor": dcf(cid, shares_override=c["profile"]["shares"])["ps"],
    }
    if cid == "ferrari":
        variants["tangible_only_capex"] = dcf(cid, capex_mult=485.21 / 943.186)["ps"]
        old_ke = c["cost_of_capital"]["risk_free_rate"] + 0.4452213869 * c["cost_of_capital"]["equity_risk_premium"] + c["cost_of_capital"]["country_risk_premium_weighted"]
        cs = c["cost_of_capital"]["capital_structure"]
        old_wacc = cs["equity_weight"] * old_ke + cs["debt_weight"] * c["cost_of_capital"]["after_tax_cost_of_debt"]
        variants["old_beta_0.4452"] = dcf(cid, wacc_override=old_wacc)["ps"]
    out[cid] = {"base_reconstruct": base, "report_base": c["base_value_per_share"], "variants": variants}
    print(
        cid,
        "report",
        round(c["base_value_per_share"], 2),
        "independent",
        round(base["ps"], 2),
        "tvshare",
        round(base["tvshare"] * 100, 1),
        "variants",
        {k: round(v, 2) for k, v in variants.items() if v is not None},
    )

# JPM independent residual income
j = r["companies"]["jpmorgan"]
ac = j["profile"]["actuals"]
cl = j["claims"]
cc = j["cost_of_capital"]
ass = j["assumptions"]


def bank(coe_override=None, preferred_override=None, shares_override=None):
    coe = coe_override if coe_override is not None else cc["cost_of_equity"]
    bv0 = float(ac["stockholders_equity"]) - float(preferred_override if preferred_override is not None else cl.get("preferred_stock", 0)) - float(cl.get("minority_interest", 0))
    roe_path = ass["roe_path"]
    troe = ass["terminal_roe"]
    g = ass["terminal_growth"]
    payout = ass["payout_ratio"]
    bv = bv0
    pv = 0
    for t, roe in enumerate(roe_path, 1):
        eps = bv * roe
        bv = bv + eps - eps * payout
        pv += (roe - coe) * bv0 if False else 0
    # recompute correctly with beginning book
    bv = bv0
    pv = 0
    for t, roe in enumerate(roe_path, 1):
        ri = (roe - coe) * bv
        pv += ri / (1 + coe) ** t
        eps = bv * roe
        bv = bv + eps - eps * payout
    rv = (troe - coe) * bv
    pv_t = rv / (coe - g) / (1 + coe) ** len(roe_path)
    eq = bv0 + pv + pv_t
    sh = float(shares_override if shares_override is not None else cl["diluted_shares"])
    return dict(ps=eq / sh, eq=eq, bv0=bv0, pv_ri=pv, pv_t=pv_t, tvshare=pv_t / eq, coe=coe)


jb = bank()
out["jpmorgan"] = {
    "base_reconstruct": jb,
    "report_base": j["base_value_per_share"],
    "variants": {
        "coe_old_0.487_beta": bank(coe_override=cc["risk_free_rate"] + 0.4868437145 * cc["equity_risk_premium"] + cc["country_risk_premium_weighted"])["ps"],
        "preferred_ignored": bank(preferred_override=0)["ps"],
        "shares_diluted_2781": bank(shares_override=2781.5)["ps"],
    },
}
print(
    "jpmorgan",
    "report",
    round(j["base_value_per_share"], 2),
    "independent",
    round(jb["ps"], 2),
    "tvshare",
    round(jb["tvshare"] * 100, 1),
    "variants",
    {k: round(v, 2) for k, v in out["jpmorgan"]["variants"].items()},
)
out_path = Path(".cache/validation/independent_reconstruction_results.json")
out_path.parent.mkdir(parents=True, exist_ok=True)
out_path.write_text(json.dumps(out, indent=2))
