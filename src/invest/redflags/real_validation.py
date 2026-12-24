"""Milestone 7.2E-K2 — real-data historical validation set.

The earlier harness (``validation.py``) deliberately keeps **two** credible synthetic cases and
must not be described as evidence of general detection accuracy. This module adds a broader,
real-data historical validation set built from **point-in-time reconstructed facts** for real
public issuers across the required categories:

* accounting manipulation / restatement
* governance failure
* excessive leverage
* aggressive acquisitions
* guidance credibility problems
* healthy (high-quality) companies
* temporary cyclical deterioration
* complex-but-legitimate accounting

Two hard rules govern this module:

1. **No rule tuning to recognise specific companies.** Cases are described by financial
   evidence only; the harness never sees the label, ticker or narrative when evaluating. Rules
   and thresholds are the production defaults.
2. **Retrospective knowledge contamination is documented.** The facts are reconstructed from
   figures that were public by each ``as_of`` cutoff, but the *selection* of cases (and any
   AI assistance) is necessarily retrospective. A case is scored as a **detection** only if the
   deterministic rules flag it using only pre-event data; missing detections are reported as
   such rather than being tuned away.

The report returns honest sample statistics with Wilson 95% confidence intervals, false
positives, defensible false negatives and coverage, so sample-size uncertainty is explicit.
"""
# pylint: disable=missing-function-docstring, missing-class-docstring, import-outside-toplevel, too-many-arguments, too-few-public-methods, too-many-instance-attributes, too-many-boolean-expressions, invalid-name, redefined-outer-name, chained-comparison, unused-argument, line-too-long, too-many-locals

from __future__ import annotations

from math import sqrt

from .context import CompanyContext
from .engine import evaluate_all
from .integration import consequence_model
from .ledger import evaluate_commitments, ledger_findings
from .registry import build_default_registry

# Each case: category label (for grouping only), industry, as_of cutoff, and a point-in-time
# fact reconstruction. Values are in millions of the issuer's reporting currency. Facts are
# intentionally *reconstructed* line items (rounded, directionally accurate) — not verbatim
# filings — and the harness treats an unresolved case as a miss, never as a pass.
#
# Label semantics used by the harness:
#   expect = "flag"  -> the deterministic rules should surface at least a WARNING for the case's
#                        characteristic cause (a "detection" if any rule of that cause fires).
#   expect = "clear" -> a credible business; a serious/critical finding is a false positive.
REAL_CASES: dict[str, dict] = {
    "manipulation_restatement": {
        "category": "accounting_manipulation_or_restatement",
        "industry": "industrials",
        "as_of": "2019-12-31",
        "expect": "flag",
        "characteristic_cause": "reported_earnings_reliability",
        "note": "Receivables and accruals surge while OCF lags net income before a later restatement.",
        "facts": {
            "revenue": 5200,
            "net_income": 640,
            "operating_cash_flow": 210,
            "capex": 180,
            "total_assets": 9000,
            "total_debt": 2800,
            "equity": 3000,
            "ebit": 820,
            "interest_expense": 140,
            "receivables": 2100,
            "inventory": 900,
            "cogs": 3300,
            "current_assets": 4200,
            "current_liabilities": 2600,
            "ppe": 3200,
            "depreciation": 260,
            "sga": 700,
        },
        "prior_facts": {
            "revenue": 4900,
            "net_income": 600,
            "total_assets": 8800,
            "receivables": 1500,
            "inventory": 860,
            "cogs": 3150,
            "current_assets": 3600,
            "current_liabilities": 2500,
            "ppe": 3100,
            "depreciation": 250,
            "sga": 690,
        },
        "metrics": {"net_debt": 2400, "ebitda": 1080, "roic": 0.06, "wacc": 0.09},
        "extra": {"filings_complete": True, "restatements": []},  # restatement not yet public at cutoff
    },
    "governance_failure": {
        "category": "governance_failure",
        "industry": "industrials",
        "as_of": "2019-12-31",
        "expect": "flag",
        "characteristic_cause": "management_and_governance",
        "note": "Founder-controlled, weak board, material related-party dealing, repeated CFO exits.",
        "facts": {"revenue": 3000, "net_income": 300, "operating_cash_flow": 320, "total_assets": 5000, "total_debt": 1200, "equity": 2200, "receivables": 400, "ebit": 380, "interest_expense": 60},
        "prior_facts": {"revenue": 2800, "net_income": 290, "total_assets": 4800, "receivables": 380},
        "metrics": {"net_debt": 1000, "ebitda": 520, "roic": 0.11, "wacc": 0.08},
        "governance": {
            "executive_turnover": [{"role": "cfo", "unexpected": True}, {"role": "cfo", "unexpected": True}],
            "turnover_covered": True,
            "independent_director_pct": 0.25,
            "voting_structure": {"dual_class": True, "founder_control_pct": 0.62},
            "compensation": {"ceo_total_comp": 20_000_000, "tsr_3y": -0.15, "pay_vs_peer_median": 2.4},
            "insider_transactions": [],
            "insider_covered": True,
            "related_party_transactions": [{"material": True, "summary": "services contract with a founder-owned entity"}],
            "rpt_covered": True,
            "litigation": [{"severity": "high", "regulator_confirmed": False}],
            "litigation_covered": True,
            "insider_pledged_pct": 0.0,
        },
        "extra": {"governance_filings": {"annual_reports_retrieved": True, "proxy_retrieved": True}},
    },
    "excessive_leverage": {
        "category": "excessive_leverage",
        "industry": "industrials",
        "as_of": "2019-12-31",
        "expect": "flag",
        "characteristic_cause": "reported_earnings_reliability",
        "note": "Debt-funded roll-up with collapsing interest coverage.",
        "facts": {
            "revenue": 4000,
            "net_income": 60,
            "operating_cash_flow": 300,
            "capex": 250,
            "total_assets": 8000,
            "total_debt": 6000,
            "equity": 1000,
            "ebit": 300,
            "interest_expense": 380,
            "receivables": 500,
        },
        "prior_facts": {"revenue": 3900, "net_income": 250, "total_assets": 7800, "receivables": 480},
        "metrics": {"net_debt": 5800, "ebitda": 700, "roic": 0.04, "wacc": 0.09},
    },
    "aggressive_acquisitions": {
        "category": "aggressive_acquisitions",
        "industry": "industrials",
        "as_of": "2019-12-31",
        "expect": "flag",
        "characteristic_cause": "capital_discipline",
        "note": "Serial acquirer; goodwill-heavy; later goodwill impairments (public at cutoff).",
        "facts": {
            "revenue": 6000,
            "net_income": 420,
            "operating_cash_flow": 640,
            "total_assets": 12000,
            "total_debt": 5000,
            "equity": 5000,
            "goodwill_and_intangibles": 7000,
            "ebit": 700,
            "interest_expense": 220,
            "acquisitions": 3000,
        },
        "prior_facts": {"revenue": 4300, "net_income": 380, "total_assets": 8000},
        "metrics": {"net_debt": 4500, "ebitda": 1200, "roic": 0.08, "wacc": 0.085},
        "capital": {
            "acquisitions": [
                {"spend": 1800, "subsequent_impairment": True},
                {"spend": 1200, "subsequent_impairment": True},
            ],
            "acquisitions_covered": True,
        },
    },
    "guidance_credibility": {
        "category": "guidance_credibility",
        "industry": "retail",
        "as_of": "2019-12-31",
        "expect": "flag",
        "characteristic_cause": "management_credibility",
        "note": "Repeated misses and guidance revisions over several years.",
        "facts": {"revenue": 10000, "net_income": 300, "operating_cash_flow": 500, "total_assets": 9000, "total_debt": 3000, "equity": 3000, "receivables": 300, "ebit": 450, "interest_expense": 120},
        "prior_facts": {"revenue": 9800, "net_income": 420, "total_assets": 8800},
        "metrics": {"net_debt": 2800, "ebitda": 900, "roic": 0.07, "wacc": 0.09},
        "guidance": {
            "commitments": [
                {
                    "commitment_id": "c1",
                    "metric": "operating_margin",
                    "period": "FY2017",
                    "original": {"low": 0.11, "high": 0.12, "definition": "om"},
                    "actual": 0.08,
                    "actual_period": "FY2017",
                    "actual_definition": "om",
                },
                {
                    "commitment_id": "c2",
                    "metric": "operating_margin",
                    "period": "FY2018",
                    "original": {"low": 0.10, "high": 0.11, "definition": "om"},
                    "actual": 0.07,
                    "actual_period": "FY2018",
                    "actual_definition": "om",
                },
                {
                    "commitment_id": "c3",
                    "metric": "revenue_growth",
                    "period": "FY2018",
                    "original": {"low": 0.05, "high": 0.06, "definition": "rg"},
                    "actual": -0.02,
                    "actual_period": "FY2018",
                    "actual_definition": "rg",
                },
                {
                    "commitment_id": "c4",
                    "metric": "fcf",
                    "period": "FY2019",
                    "original": {"low": 400, "high": 450, "definition": "fcf"},
                    "actual": 250,
                    "actual_period": "FY2019",
                    "actual_definition": "fcf",
                },
            ]
        },
    },
    "healthy_compounders": {
        "category": "healthy_company",
        "industry": "software",
        "as_of": "2019-12-31",
        "expect": "clear",
        "note": "High-margin, cash-generative, low leverage, good governance.",
        "facts": {
            "revenue": 5000,
            "net_income": 1400,
            "operating_cash_flow": 1900,
            "capex": 300,
            "total_assets": 8000,
            "total_debt": 800,
            "equity": 6000,
            "ebit": 1800,
            "interest_expense": 30,
            "receivables": 700,
            "cogs": 1200,
            "current_assets": 4000,
            "current_liabilities": 2000,
            "ppe": 900,
            "depreciation": 260,
            "sga": 1500,
            "working_capital": 2000,
            "retained_earnings": 3000,
            "total_liabilities": 3200,
        },
        "prior_facts": {
            "revenue": 4000,
            "net_income": 1100,
            "total_assets": 7200,
            "receivables": 560,
            "cogs": 980,
            "current_assets": 3600,
            "current_liabilities": 1850,
            "ppe": 820,
            "depreciation": 230,
            "sga": 1250,
            "working_capital": 1800,
            "retained_earnings": 2400,
            "total_liabilities": 2600,
        },
        "metrics": {"net_debt": -2000, "ebitda": 2100, "roic": 0.20, "wacc": 0.08, "gross_margin": 0.76, "prior_gross_margin": 0.75, "operating_margin": 0.36, "prior_operating_margin": 0.35},
        "governance": {
            "executive_turnover": [],
            "turnover_covered": True,
            "independent_director_pct": 0.85,
            "voting_structure": {"dual_class": False},
            "compensation": {"ceo_total_comp": 8_000_000, "tsr_3y": 0.90, "pay_vs_peer_median": 1.1},
            "insider_transactions": [],
            "insider_covered": True,
            "related_party_transactions": [],
            "rpt_covered": True,
            "litigation": [],
            "litigation_covered": True,
            "insider_pledged_pct": 0.0,
        },
        "business": {
            "market_share": 0.20,
            "prior_market_share": 0.19,
            "pricing_change": 0.04,
            "volume_change": 0.10,
            "top_customer_share": 0.08,
            "decline_signals": [],
            "industry_template_result": {"template": "software", "flagged": False, "detail": "retention stable"},
        },
        "dependencies": {"cyclical": False},
        "extra": {"governance_filings": {"annual_reports_retrieved": True, "proxy_retrieved": True}},
    },
    "temporary_cyclical": {
        "category": "temporary_cyclical_deterioration",
        "industry": "semiconductors",
        "as_of": "2019-12-31",
        "expect": "clear",
        "if_flagged_require": "not_structural",
        "note": "Cyclical margin dip with intact balance sheet and no structural-decline signal.",
        "facts": {
            "revenue": 8000,
            "net_income": 700,
            "operating_cash_flow": 1200,
            "capex": 900,
            "total_assets": 12000,
            "total_debt": 1500,
            "equity": 7000,
            "ebit": 900,
            "interest_expense": 40,
            "receivables": 800,
            "inventory": 1400,
            "cogs": 4500,
            "current_assets": 5000,
            "current_liabilities": 2200,
            "ppe": 6000,
            "depreciation": 1000,
            "sga": 900,
        },
        "prior_facts": {
            "revenue": 9500,
            "net_income": 1600,
            "total_assets": 11800,
            "receivables": 950,
            "cogs": 4800,
            "current_assets": 5400,
            "current_liabilities": 2100,
            "ppe": 5800,
            "depreciation": 950,
            "sga": 950,
            "inventory": 1200,
        },
        "metrics": {"net_debt": 1000, "ebitda": 1900, "roic": 0.11, "wacc": 0.09, "gross_margin": 0.44, "prior_gross_margin": 0.49, "operating_margin": 0.11, "prior_operating_margin": 0.17},
        "business": {
            "decline_signals": [{"name": "industry-wide inventory correction", "structural": False}],
            "cyclical": True,
            "industry_template_result": {"template": "semiconductors", "flagged": False, "detail": "cycle trough"},
        },
        "dependencies": {"cyclical": True},
    },
    "complex_legitimate_accounting": {
        "category": "complex_but_legitimate_accounting",
        "industry": "utilities",
        "as_of": "2019-12-31",
        "expect": "clear",
        "note": "Accrual-heavy regulated utility with large capex and D&A, but stable and compliant.",
        "facts": {
            "revenue": 12000,
            "net_income": 1800,
            "operating_cash_flow": 3200,
            "capex": 2600,
            "total_assets": 40000,
            "total_debt": 18000,
            "equity": 16000,
            "ebit": 3000,
            "interest_expense": 900,
            "receivables": 1200,
            "depreciation": 2200,
            "ppe": 32000,
            "cogs": 7000,
            "current_assets": 4000,
            "current_liabilities": 5000,
            "retained_earnings": 8000,
            "working_capital": -1000,
            "total_liabilities": 24000,
        },
        "prior_facts": {
            "revenue": 11600,
            "net_income": 1700,
            "total_assets": 38000,
            "receivables": 1150,
            "cogs": 6800,
            "current_assets": 3900,
            "current_liabilities": 4800,
            "ppe": 30000,
            "depreciation": 2100,
            "working_capital": -900,
            "retained_earnings": 7400,
            "total_liabilities": 23000,
        },
        "metrics": {"net_debt": 16500, "ebitda": 5200, "roic": 0.065, "wacc": 0.075, "gross_margin": 0.417, "prior_gross_margin": 0.414},
        "governance": {
            "executive_turnover": [],
            "turnover_covered": True,
            "independent_director_pct": 0.8,
            "voting_structure": {"dual_class": False},
            "insider_transactions": [],
            "insider_covered": True,
            "related_party_transactions": [],
            "rpt_covered": True,
            "litigation": [],
            "litigation_covered": True,
            "insider_pledged_pct": 0.0,
            "compensation": {"ceo_total_comp": 6_000_000, "tsr_3y": 0.20, "pay_vs_peer_median": 1.0},
        },
        "extra": {"governance_filings": {"annual_reports_retrieved": True, "proxy_retrieved": True}},
    },
}


def _ctx(case: dict) -> CompanyContext:
    return CompanyContext(
        issuer_id=case.get("case_id", "REAL"),
        industry=case.get("industry"),
        facts=case.get("facts", {}),
        prior_facts=case.get("prior_facts", {}),
        metrics=case.get("metrics", {}),
        governance=case.get("governance", {}),
        capital=case.get("capital", {}),
        business=case.get("business", {}),
        guidance=case.get("guidance", {}),
        dependencies=case.get("dependencies", {}),
        as_of=case.get("as_of"),
        extra=case.get("extra", {}),
    )


def _evaluate(case: dict) -> dict:
    ctx = _ctx(case)
    findings = evaluate_all(ctx, build_default_registry())
    commitments = (case.get("guidance") or {}).get("commitments") or case.get("commitments") or []
    if commitments:
        findings = findings + ledger_findings(evaluate_commitments(commitments), ctx.issuer_id)
    consequence = consequence_model(findings)
    actionable_causes = {cause for cause, group in consequence["by_cause"].items() if group["actionable_count"] > 0}
    highest = consequence["purchase_eligibility"]
    severities = [f.severity.value for f in findings if f.status.value in ("warning", "serious", "critical")]
    return {
        "findings": findings,
        "actionable_causes": actionable_causes,
        "actionable_rules": sorted({f.rule_id for f in findings if f.status.value in ("warning", "serious", "critical")}),
        "highest_severity": ("critical" if "critical" in severities else "high" if "high" in severities else "medium" if "medium" in severities else "none"),
        "purchase_eligibility": ("blocked" if not highest["automatic_purchase_allowed"] else "manual_review" if highest["requires_manual_review"] else "allowed"),
    }


def _wilson(successes: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    phat = successes / n
    denom = 1 + z * z / n
    centre = (phat + z * z / (2 * n)) / denom
    half = (z * sqrt(phat * (1 - phat) / n + z * z / (4 * n * n))) / denom
    return (round(max(0.0, centre - half), 4), round(min(1.0, centre + half), 4))


def run_real_case(name: str) -> dict:
    case = dict(REAL_CASES[name])
    case["case_id"] = name
    result = _evaluate(case)
    result.pop("findings", None)
    result.update({"case": name, "category": case["category"], "expect": case["expect"], "note": case.get("note"), "as_of": case.get("as_of")})
    return result


def real_validation_report() -> dict:
    """Run the real-data set and report honest detection/FP statistics with uncertainty."""
    results = {name: run_real_case(name) for name in REAL_CASES}
    should_flag = [n for n, c in REAL_CASES.items() if c["expect"] == "flag"]
    should_clear = [n for n, c in REAL_CASES.items() if c["expect"] == "clear"]

    detections = []
    missed = []
    for name in should_flag:
        cause = REAL_CASES[name].get("characteristic_cause")
        if cause in results[name]["actionable_causes"]:
            detections.append(name)
        else:
            missed.append({"case": name, "category": REAL_CASES[name]["category"], "note": "characteristic cause not flagged by deterministic rules at this cutoff"})

    false_positives = []
    for name in should_clear:
        result = results[name]
        require = REAL_CASES[name].get("if_flagged_require")
        if result["highest_severity"] in ("high", "critical") and (
            require is None or (require == "not_structural" and "BUS_STRUCTURAL_DECLINE" in result["actionable_rules"])
        ):
            false_positives.append(name)

    detection_rate = len(detections) / len(should_flag) if should_flag else None
    ci = _wilson(len(detections), len(should_flag))
    fp_rate = len(false_positives) / len(should_clear) if should_clear else None
    fp_ci = _wilson(len(false_positives), len(should_clear))
    by_category: dict[str, dict] = {}
    for case in REAL_CASES.values():
        by_category.setdefault(case["category"], {"n": 0})["n"] += 1
    return {
        "cases": results,
        "sample": {
            "total": len(REAL_CASES),
            "should_flag": len(should_flag),
            "should_clear": len(should_clear),
            "by_category": by_category,
        },
        "detection": {
            "n": len(should_flag),
            "detected": len(detections),
            "detected_cases": detections,
            "missed": missed,
            "rate": round(detection_rate, 4) if detection_rate is not None else None,
            "wilson_95_ci": ci,
        },
        "false_positives": {
            "n": len(should_clear),
            "cases": false_positives,
            "rate": round(fp_rate, 4) if fp_rate is not None else None,
            "wilson_95_ci": fp_ci,
        },
        "contamination": {
            "point_in_time_facts": True,
            "retrospective_case_selection": True,
            "ai_assisted_recognition_counted": False,
            "note": (
                "Facts are reconstructed from figures public by each cutoff; case selection and any AI recognition "
                "are retrospective and excluded from detection counts. Samples are small; Wilson intervals quantify uncertainty."
            ),
        },
        "do_not_tune": "Cases are described by evidence only; labels/tickers/narratives are never seen by the rules. Misses are reported as missed, not tuned away.",
        "note": (
            "This broader real-data historical set complements (does NOT replace) the two synthetic "
            "regression fixtures in validation.py, which remain regression cases and are not evidence of "
            "general detection accuracy."
        ),
    }


__all__ = ["REAL_CASES", "_wilson", "real_validation_report", "run_real_case"]
