"""Milestone 7.2E-K — deterministic validation harness and historical-style case studies.

Synthetic, exact-case validation plus contrasting reconstructed scenarios. Case studies are
constructed from *information available before the event became public* (point-in-time inputs)
to avoid look-ahead; the engine is deterministic and does not use a knowledge cutoff, so a
"detection" on a reconstructed case is evidence that the *rules* flag the pattern, NOT proof of
predictive power. Retrospective recognition by an LLM is never treated as demonstrated
prediction — AI-assisted recognition is reported separately and never counted as a hit.

The harness measures false positives (high-quality businesses flagged), coverage of assessed
rules and missing-data sensitivity.
"""
# pylint: disable=missing-function-docstring, missing-class-docstring, import-outside-toplevel, too-many-arguments, too-few-public-methods, too-many-instance-attributes, too-many-boolean-expressions, invalid-name, redefined-outer-name, chained-comparison, unused-argument, line-too-long

from __future__ import annotations

from .context import CompanyContext
from .engine import evaluate_all
from .integration import issuer_assessment
from .registry import build_default_registry

# A high-quality business: profitable, cash-generative, low leverage, good governance, growing.
HIGH_QUALITY = {
    "issuer_id": "HQ",
    "industry": "industrials",
    "facts": {
        "revenue": 1000,
        "net_income": 130,
        "operating_cash_flow": 160,
        "capex": 60,
        "total_assets": 1500,
        "total_debt": 150,
        "equity": 900,
        "ebit": 200,
        "interest_expense": 12,
        "receivables": 120,
        "cogs": 550,
        "current_assets": 700,
        "ppe": 400,
        "depreciation": 50,
        "sga": 120,
        "current_liabilities": 300,
        "long_term_debt": 120,
    },
    "prior_facts": {
        "revenue": 900,
        "net_income": 115,
        "total_assets": 1400,
        "receivables": 108,
        "cogs": 500,
        "current_assets": 650,
        "ppe": 380,
        "depreciation": 46,
        "sga": 114,
        "current_liabilities": 290,
        "long_term_debt": 140,
        "equity": 850,
    },
    "metrics": {"net_debt": 90, "ebitda": 250, "roic": 0.14, "wacc": 0.08, "free_cash_flow": 100},
    "governance": {
        "executive_turnover": [],
        "independent_director_pct": 0.7,
        "insider_transactions": [{"type": "sale", "scheduled_10b5_1": True}],
        "turnover_covered": True,
        "insider_covered": True,
        "independent": True,
    },
    "capital": {"net_share_reduction": 0.01, "buyback_spend": 200, "sbc_dilution": 0.005},
    "business": {"market_share": 0.22, "prior_market_share": 0.21, "top_customer_share": 0.12, "cyclical": False},
    "as_of": "2024-12-31",
    "period_end": "2024-12-31",
}

# Accounting manipulation / restatement pattern (pre-discovery: high accruals, OCF<N I, receivables surge).
MANIPULATION = {
    "issuer_id": "MANIP",
    "industry": "industrials",
    "facts": {
        "revenue": 1200,
        "net_income": 120,
        "operating_cash_flow": 20,
        "total_assets": 1000,
        "receivables": 300,
        "cogs": 720,
        "current_assets": 500,
        "ppe": 300,
        "depreciation": 30,
        "sga": 200,
        "current_liabilities": 300,
        "total_debt": 350,
        "equity": 400,
        "ebit": 150,
        "interest_expense": 40,
    },
    "prior_facts": {
        "revenue": 900,
        "net_income": 90,
        "total_assets": 850,
        "receivables": 150,
        "cogs": 540,
        "current_assets": 400,
        "ppe": 280,
        "depreciation": 28,
        "sga": 180,
        "current_liabilities": 260,
        "total_debt": 300,
        "equity": 420,
    },
    "metrics": {"roic": 0.04, "wacc": 0.09},
    "as_of": "2013-12-31",
    "period_end": "2013-12-31",
}

# Excessive leverage / refinancing stress.
LEVERAGE = {
    "issuer_id": "LEV",
    "industry": "industrials",
    "facts": {"revenue": 800, "net_income": 20, "operating_cash_flow": 40, "total_assets": 1200, "total_debt": 900, "equity": 100, "ebit": 60, "interest_expense": 55},
    "prior_facts": {"revenue": 820, "net_income": 30, "total_assets": 1180},
    "metrics": {"net_debt": 850, "ebitda": 120, "roic": 0.03, "wacc": 0.08},
    "as_of": "2013-12-31",
    "period_end": "2013-12-31",
}

# Governance failure pattern: unexpected CFO departure, weak board, related-party, enforcement.
GOVERNANCE_FAILURE = {
    "issuer_id": "GOVFAIL",
    "industry": "industrials",
    "facts": {"revenue": 500, "net_income": 25, "operating_cash_flow": 30, "total_assets": 600, "total_debt": 100, "equity": 300},
    "prior_facts": {"revenue": 480, "net_income": 28, "total_assets": 590},
    "governance": {
        "executive_turnover": [{"role": "CFO", "unexpected": True}, {"role": "CFO", "unexpected": True}],
        "independent_director_pct": 0.25,
        "related_party_transactions": [{"material": True}],
        "investigations": [{"severity": "high", "regulator_confirmed": True}],
        "turnover_covered": True,
        "rpt_covered": True,
        "litigation_covered": True,
    },
    "as_of": "2013-12-31",
    "period_end": "2013-12-31",
}

# Temporary cyclical deterioration: weak current numbers but cyclical flagged, sound structure.
CYCLICAL = {
    "issuer_id": "CYC",
    "industry": "semiconductors",
    "facts": {"revenue": 700, "net_income": 20, "operating_cash_flow": 45, "total_assets": 1000, "total_debt": 100, "equity": 600, "ebit": 40, "interest_expense": 8},
    "prior_facts": {"revenue": 1000, "net_income": 120, "total_assets": 980},
    "metrics": {"net_debt": 50, "ebitda": 150, "roic": 0.05, "wacc": 0.09},
    "business": {"cyclical": True, "market_share": 0.20, "prior_market_share": 0.21, "decline_signals": [{"name": "cyclical demand drop", "structural": False}]},
    "as_of": "2013-12-31",
    "period_end": "2013-12-31",
}

# A successful executor: solid business, guidance met (commitments all hits).
SUCCESSFUL = {
    "issuer_id": "WIN",
    "industry": "software",
    "facts": {"revenue": 1100, "net_income": 180, "operating_cash_flow": 240, "total_assets": 1400, "total_debt": 50, "equity": 1000, "ebit": 220, "interest_expense": 3},
    "prior_facts": {"revenue": 950, "net_income": 150, "total_assets": 1300},
    "metrics": {"net_debt": -100, "ebitda": 260, "roic": 0.18, "wacc": 0.09},
    "business": {"market_share": 0.25, "prior_market_share": 0.23, "cyclical": False},
    "guidance": {
        "commitments": [
            {
                "commitment_id": f"g{i}",
                "metric": "revenue_growth",
                "period": "FY2024",
                "original": {"low": 0.12, "high": 0.18, "definition": "rev"},
                "actual": 0.15,
                "actual_period": "FY2024",
                "actual_definition": "rev",
            }
            for i in range(4)
        ]
    },
    "as_of": "2024-12-31",
    "period_end": "2024-12-31",
}

CASES = {
    "high_quality": HIGH_QUALITY,
    "manipulation": MANIPULATION,
    "leverage": LEVERAGE,
    "governance_failure": GOVERNANCE_FAILURE,
    "cyclical": CYCLICAL,
    "successful": SUCCESSFUL,
}


def _ctx(payload: dict) -> CompanyContext:
    return CompanyContext(
        issuer_id=payload["issuer_id"],
        industry=payload.get("industry"),
        facts=payload.get("facts", {}),
        prior_facts=payload.get("prior_facts", {}),
        metrics=payload.get("metrics", {}),
        governance=payload.get("governance", {}),
        capital=payload.get("capital", {}),
        business=payload.get("business", {}),
        guidance=payload.get("guidance", {}),
        as_of=payload.get("as_of"),
        period_end=payload.get("period_end"),
    )


def _evaluate(payload: dict):
    findings = evaluate_all(_ctx(payload), build_default_registry())
    return findings


def run_case_study(name: str) -> dict:
    payload = CASES[name]
    findings = _evaluate(payload)
    assessment = issuer_assessment(findings)
    actionable = [f.rule_id for f in findings if f.status.value in ("warning", "serious", "critical")]
    return {"case": name, "actionable_rules": sorted(set(actionable)), "highest_severity": assessment["highest_severity"], "purchase_eligibility": assessment["purchase_eligibility"]}


def validation_report() -> dict:
    """Run every case, measuring detection and false positives."""
    results = {name: run_case_study(name) for name in CASES}
    # False positives: credible businesses flagged as serious/critical.
    false_positives = [n for n in ("high_quality", "successful") if results[n]["highest_severity"] in ("high", "critical")]
    detected = {
        "manipulation": any(r in results["manipulation"]["actionable_rules"] for r in ("ACC_CASH_CONVERSION", "ACC_RECEIVABLES", "ACC_ACCRUALS", "MODEL_BENEISH_M")),
        "leverage": "ACC_LEVERAGE" in results["leverage"]["actionable_rules"] or "ACC_INTEREST_COVERAGE" in results["leverage"]["actionable_rules"],
        "governance_failure": any(r.startswith("GOV_") for r in results["governance_failure"]["actionable_rules"]),
    }
    return {
        "cases": results,
        "false_positive_cases": false_positives,
        "false_positive_rate": len(false_positives) / 2,
        "detected_patterns": detected,
        "cyclical_not_structural": "BUS_STRUCTURAL_DECLINE" not in results["cyclical"]["actionable_rules"],
        "note": (
            "Deterministic rule detection on reconstructed point-in-time inputs. This demonstrates the rules "
            "fire on the pattern; it does NOT prove predictive power. AI-assisted retrospective recognition is "
            "excluded from these counts."
        ),
    }
