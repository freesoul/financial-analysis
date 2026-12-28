# pylint: disable=line-too-long
"""Equibles report/renderer sections: synthetic offline rendering tests.

Covers What changed, non-GAAP reconciliation, governance/compensation,
forward consensus + valuation multiples, debt/financing/per-share economics
and IR news. All result dicts are synthetic; no network or AI is used and
missing values must render as unavailable/unknown, never as fabricated zero.
"""

from __future__ import annotations

import copy
import re
import unittest

from invest.analysis.reporting import render_company_report


def _base_result() -> dict:
    return {
        "ticker": "TEST",
        "identity": {"name": "Test Co"},
        "as_of": "2026-12-22T00:00:00Z",
        "research_depth": "standard",
        "horizon_years": 5,
        "market": {"price": 100.0, "price_currency": "USD"},
        "profile": {"valuation_currency": "USD"},
        "base_value_per_share_published": 110.0,
        "valuation": {"base_upside_downside_pct": 10.0, "methods": []},
        "valuation_model": {},
        "confidence": {"confidence_label": "medium", "overall_score_0_100": 60},
        "financial_data_quality": {},
        "research": {},
        "management_guidance": {},
        "frozen_valuation": {"fingerprint": "abc123"},
        "freeze_order": {"internal_frozen_at": "2026-12-22T00:00:00Z"},
        "external_analyst_comparison": {
            "retrieved_after_internal_freeze": True,
            "raw": {"warnings": []},
            "comparison": {"difference": {"external_target_consensus": 105.0, "internal_vs_external_pct": 4.76, "external_grades_consensus": "hold"}},
        },
        "equibles": {},
        "capital_allocation": {},
    }


def _section(md: str, heading_fragment: str) -> str:
    for part in re.split(r"(?m)^## ", md):
        if part.splitlines() and heading_fragment in part.splitlines()[0]:
            return part
    return ""


def _what_changed_result() -> dict:
    result = _base_result()
    result["equibles"] = {
        "change_summary": {
            "available": True,
            "limitations": ["Transcript pagination is incomplete."],
            "items": [
                {
                    "kind": "guidance_revision",
                    "metric": "revenue",
                    "period": "FY2027",
                    "original_guidance": {"low": 2300, "high": 2400, "unit": "USD_m"},
                    "revised_guidance": {"low": 2200, "high": 2300, "unit": "USD_m"},
                    "change_direction": "lowered",
                    "withdrawn": False,
                    "basis": "reported",
                    "verdict": "pending",
                    "explanation": "Supplied explanation: the outlook range was revised in the release.",
                    "next_test": "Compare the next filing actual with the revised 2,200-2,300 range.",
                    "evidence_ids": ["GUIDE-REV1"],
                },
                {
                    "kind": "guidance_revision",
                    "metric": "operating_income",
                    "period": "FY2026",
                    "original_guidance": {"low": 300, "high": 350, "unit": "USD_m"},
                    "current": "withdrawn",
                    "withdrawn": True,
                    "actual": 340,
                    "actual_period": "FY2025",
                    "verdict": "prior-year met; current outlook withdrawn",
                    "basis": "reported",
                    "next_test": "Check whether guidance is reinstated in the next release.",
                    "evidence_ids": ["GUIDE-WD1"],
                },
                {
                    "kind": "commentary",
                    "previous": "retention not addressed",
                    "current": "retention addressed",
                    "quote": "Retention remained resilient through the quarter.",
                    "speaker": "Jane Doe",
                    "speaker_role": "Chief Financial Officer",
                    "call_date": "2026-10-30",
                    "period": "Q3 FY2026",
                    "interpretation": "Supplied interpretation: management emphasised retention.",
                    "next_test": "Compare next-quarter subscriber disclosures with the commentary.",
                    "evidence_ids": ["CALL1"],
                },
                {
                    "kind": "ir_news",
                    "title": "Company announces contract win",
                    "date": "2026-11-02",
                    "url": "https://example.com/ir/contract-win?token=secret-token",
                    "summary": "The issuer announced a multi-year contract.",
                    "previous": "no announcement",
                    "current": "contract announced",
                    "evidence_ids": ["IR-CHANGE1"],
                },
                {
                    "kind": "operating_kpi",
                    "metric": "subscribers",
                    "previous": 240,
                    "current": 270,
                    "explanation": "Supplied explanation: subscriber count rose in the release.",
                    "next_test": "Next quarterly subscriber disclosure.",
                    "evidence_ids": ["KPI1"],
                },
            ],
        }
    }
    return result


def _non_gaap_result() -> dict:
    result = _base_result()
    result["equibles"] = {
        "non_gaap": {
            "summary": {
                "observed_periods": ["FY2024", "FY2025"],
                "arithmetic_reconciliation_status": "reconciled",
            },
            "provenance": {"source_url": "https://example.com/filing?token=secret-token", "provider": "Equibles"},
            "limitations": ["Adjustments are issuer-defined."],
            "rows": [
                {
                    "period": "FY2024",
                    "filing_date": "2025-02-01",
                    "metric": "operating_income",
                    "gaap_value": 200,
                    "non_gaap_value": 320,
                    "adjustment_total": 120,
                    "adjustments": [
                        {"label": "stock-based compensation", "amount": 100},
                        {"label": "one-off restructuring", "amount": 20},
                    ],
                    "reconciliation_status": "reconciled",
                    "source_quote": "Adjusted operating income excludes stock-based compensation.",
                    "evidence_ids": ["DOC1"],
                },
                {
                    "period": "FY2025",
                    "filing_date": "2026-02-01",
                    "metric": "operating_income",
                    "gaap_value": 250,
                    "non_gaap_value": 580,
                    "adjustment_total": 330,
                    "adjustments": [
                        {"label": "stock-based compensation", "amount": 300},
                        {"label": "amortisation of acquired intangibles", "amount": 30},
                    ],
                    "reconciliation_status": "reconciled",
                    "evidence_ids": ["DOC2"],
                },
            ],
        }
    }
    return result


def _governance_result() -> dict:
    result = _base_result()
    result["equibles"] = {
        "governance": {
            "executive_compensation": {
                "summary": {
                    "years": [2024, 2025],
                    "total_compensation": 900,
                    "award_mix": {"salary": 200, "stock_awards": 600, "options": 100},
                },
                "rows": [
                    {
                        "year": 2025,
                        "name": "Chief Executive",
                        "total_compensation": 500,
                        "salary": 100,
                        "stock_awards": 300,
                        "options": 50,
                        "evidence_ids": ["COMP1"],
                    },
                    {"year": 2024, "name": "Chief Executive", "total_compensation": 400, "evidence_ids": ["COMP0"]},
                ],
                "limitations": ["Grant-date values as supplied."],
            },
            "insider_ownership": {
                "summary": {
                    "count": 12,
                    "total_reported_shares": 3450000,
                    "as_of": "2026-11-15",
                    "latest_transaction": {
                        "date": "2026-11-01",
                        "type": "sale",
                        "insider": "A. Holder",
                        "shares": 1000,
                        "price": 50,
                    },
                },
                "rows": [{"name": "A. Holder", "shares": 2000000, "evidence_ids": ["OWN1"]}],
            },
            "insider_transactions": {
                "insider_transactions": [
                    {"date": "2026-11-01", "type": "sale", "insider": "A. Holder", "shares": 1000, "evidence_ids": ["TXN1"]}
                ],
                "insider_covered": True,
            },
            "shareholder_votes": {
                "summary": {"meeting_count": 1, "proposal_count": 2, "withheld_total": 12345},
                "meetings": [
                    {
                        "meeting_date": "2026-05-20",
                        "proposals": [
                            {
                                "title": "Elect director",
                                "outcome": "passed",
                                "for": 1000000,
                                "against": 50000,
                                "withheld": 12345,
                                "evidence_ids": ["VOTE1"],
                            },
                            {"title": "Advisory pay vote", "outcome": "passed", "for": 800000, "against": 200000},
                        ],
                    }
                ],
            },
        }
    }
    return result


def _external_result() -> dict:
    result = _base_result()
    result["external_analyst_comparison"] = {
        "retrieved_after_internal_freeze": True,
        "raw": {
            "warnings": [],
            "equibles_estimates": {"stale": False, "row_count": 84, "consensus_row_count": 31, "as_of": "2026-12-20"},
            "equibles_valuation_multiples": {
                "as_of": "2026-12-21",
                "ev_definition": "Market value plus supplied debt minus supplied cash",
                "industry_context": "Software peers",
                "claim_unknowns": ["minority interest treatment unknown"],
                "rows": [
                    {
                        "metric": "EV/EBITDA",
                        "value": 12.4,
                        "date": "2026-12-21",
                        "ev_definition": "Market value plus supplied debt minus supplied cash",
                        "industry_context": "Software peers",
                        "claim_unknowns": ["minority interest treatment unknown"],
                    },
                    {"metric": "P/E", "value": 20.0},
                ],
                "limitations": ["Multiples are external context only."],
            },
        },
        "comparison": {
            "difference": {"external_target_consensus": 105.0, "internal_vs_external_pct": 4.76, "external_grades_consensus": "hold"},
            "forward_consensus_comparison": {
                "available": True,
                "valuation_currency": "USD",
                "captured_at": "2026-12-20",
                "age_days": 2,
                "revision_note": "Consensus revised since the prior capture",
                "analyst_count": 18,
                "limitations": ["Post-freeze comparison only."],
                "comparisons": [
                    {
                        "period": "FY2027",
                        "period_end": "2027-12-31",
                        "independent_forecast_revenue_growth": 0.12,
                        "equibles_consensus_revenue_growth": 0.10,
                        "difference": 0.02,
                        "consensus_revenue_average": 12000,
                        "consensus_low": 11000,
                        "consensus_high": 13000,
                        "analyst_count": 18,
                        "captured_at": "2026-12-20",
                    }
                ],
                "eps_comparisons": [
                    {
                        "period": "FY2027",
                        "period_end": "2027-12-31",
                        "independent_forecast_eps": 6.50,
                        "consensus_eps_average": 6.00,
                        "difference": 0.50,
                        "low": 5.50,
                        "high": 6.50,
                        "analyst_count": 18,
                        "captured_at": "2026-12-20",
                        "age_days": 2,
                        "revision_note": "EPS consensus steady",
                        "currency": "USD",
                        "basis": "GAAP",
                    }
                ],
            },
        },
    }
    return result


def _debt_result() -> dict:
    result = _base_result()
    result["equibles"] = {
        "debt_profile": {
            "provider": "Equibles",
            "as_of": "2026-12-22",
            "coverage": {
                "examined_through": "2026-09-30",
                "latest_processed_filing_date": "2026-10-01",
                "unprocessed_filing_count": 2,
                "unresolved_observation_count": 1,
                "read_limit_reached": False,
            },
            "reported_balances": [
                {"label": "Long-term debt", "amount": 5000, "currency": "USD", "as_of": "2026-09-30", "evidence_ids": ["DEBT1"]}
            ],
            "maturity_schedule": [
                {"period": "2028", "amount": 1000, "currency": "USD"},
                {"period": "2030", "amount": 2000, "currency": "USD"},
            ],
            "covenants": [
                {"name": "Lease coverage covenant", "threshold": "1.50x", "status": "reported", "evidence_ids": ["COV1"]}
            ],
            "instruments": [
                {
                    "instrument_type": "unsecured notes",
                    "status": "outstanding",
                    "maturity_date": "2030-01-01",
                    "outstanding_principal": 2000,
                    "currency": "USD",
                    "secured": False,
                }
            ],
            "limitations": ["Debt profile coverage is partial."],
        },
        "shareholder_returns": {
            "buybacks": {
                "authorized_amount": 10000,
                "authorized_unit": "USD_m",
                "remaining_authorized_amount": 6000,
                "year_to_date": {"dollars_repurchased": 500, "shares_repurchased": 10},
                "programs": [
                    {
                        "announced_date": "2026-01-10",
                        "authorized_amount": 10000,
                        "remaining_amount": 6000,
                        "authorized_shares": 1000000,
                        "remaining_shares": 600000,
                    }
                ],
                "executed_history_added": 3,
                "limitations": ["Program authorizations are not executed repurchases."],
            },
            "atm_programs": {
                "summary": {"shares_issued_total": 200000, "remaining_shares_total": 800000},
                "programs": [
                    {
                        "announced_date": "2026-01-15",
                        "authorized_amount": 2000,
                        "authorized_shares": 1000000,
                        "shares_issued": 200000,
                        "gross_proceeds": 800,
                        "remaining_amount": 1200,
                        "remaining_shares": 800000,
                    }
                ],
                "provenance": {"source_url": "https://example.com/atm"},
                "limitations": ["ATM capacity is not issuance."],
            },
            "dividends": {"trailing_12m_count": 4, "rows": [{"ex_date": "2026-01-01"}]},
            "splits": {"rows": [{"date": "2024-06-01"}]},
        },
    }
    result["capital_allocation"] = {
        "equibles_per_share_economics": {
            "available": True,
            "buybacks": 500,
            "sbc": 700,
            "buybacks_minus_sbc": -200,
            "buybacks_over_sbc": 0.71,
            "atm": {"amount": 300, "currency": "USD_m"},
            "share_evolution": {
                "first_period": "FY2023",
                "last_period": "FY2025",
                "first_shares": 1000000,
                "last_shares": 900000,
                "net_change_pct": -0.10,
                "net_reduction_pct": 0.10,
                "basis": "reported share count change",
            },
            "per_share_assessment": "Supplied assessment: buybacks were below SBC over the supplied window.",
            "observations": [{"statement": "Supplied observation: share count fell despite SBC."}],
            "limitations": ["ATM authorization differs from shares actually issued."],
        }
    }
    return result


class WhatChangedTests(unittest.TestCase):
    def test_guidance_commentary_ir_and_kpi_previous_to_current(self):
        md = render_company_report(_what_changed_result())
        section = _section(md, "What changed since last quarter")
        self.assertTrue(section)
        self.assertIn("previous 2,300.0-2,400.0", section)
        self.assertIn("-> current 2,200.0-2,300.0", section)
        self.assertIn("direction lowered", section)
        self.assertIn("withdrawn True", section)
        self.assertIn("actual 340;", section)
        self.assertIn("verdict pending", section)
        self.assertIn("Compare the next filing actual", section)
        self.assertIn("GUIDE-REV1", section)
        self.assertIn("GUIDE-WD1", section)
        self.assertIn("Retention remained resilient", section)
        self.assertIn("Jane Doe", section)
        self.assertIn("Chief Financial Officer", section)
        self.assertIn("2026-10-30", section)
        self.assertIn("Q3 FY2026", section)
        self.assertIn("CALL1", section)
        self.assertIn("Company announces contract win", section)
        self.assertIn("2026-11-02", section)
        self.assertIn("https://example.com/ir/contract-win", section)
        self.assertIn("multi-year contract", section)
        self.assertIn("IR-CHANGE1", section)
        self.assertIn("subscribers", section)
        self.assertIn("previous 240.0 -> current 270.0", section)
        self.assertIn("Transcript pagination is incomplete", section)
        self.assertNotIn("secret-token", md)

    def test_cap_and_remaining_count(self):
        result = _what_changed_result()
        items = [
            {
                "kind": "operating_kpi",
                "metric": f"Item-{index:02d}",
                "previous": index,
                "current": index + 1,
                "evidence_ids": [f"EV{index}"],
            }
            for index in range(10)
        ]
        result["equibles"]["change_summary"] = {"available": True, "items": items, "limitations": []}
        section = _section(render_company_report(result), "What changed since last quarter")
        self.assertIn("(+2 more change item(s) supplied, not shown.)", section)
        self.assertIn("Item-00", section)
        self.assertNotIn("Item-08", section)
        self.assertNotIn("Item-09", section)

    def test_unavailable_is_explicit_not_unchanged(self):
        result = _base_result()
        result["equibles"] = {"change_summary": {"available": False, "items": [], "limitations": ["No prior-quarter snapshot supplied."]}}
        section = _section(render_company_report(result), "What changed since last quarter")
        self.assertIn("Change summary unavailable", section)
        self.assertIn("does not assert that the position is unchanged", section)
        self.assertIn("No prior-quarter snapshot supplied", section)


class NonGaapTests(unittest.TestCase):
    def test_recurring_adjustments_arithmetic_and_sources(self):
        md = render_company_report(_non_gaap_result())
        section = _section(md, "Accounting quality")
        self.assertIn("Equibles non-GAAP reconciliation", section)
        self.assertIn("FY2024", section)
        self.assertIn("FY2025", section)
        self.assertIn("2025-02-01", section)
        self.assertIn("GAAP 200.0 vs non-GAAP 320.0", section)
        self.assertIn("GAAP 250.0 vs non-GAAP 580.0", section)
        self.assertIn("Total adjustments: 450.0", section)
        self.assertIn("stock-based compensation (in 2 supplied period(s))", section)
        recurring_line = next(line for line in section.splitlines() if "Recurring adjustment labels" in line)
        self.assertNotIn("one-off restructuring", recurring_line)
        self.assertIn("Arithmetic reconciliation status", section)
        self.assertIn("reconciled", section)
        self.assertIn("Adjusted operating income excludes stock-based compensation", section)
        self.assertIn("DOC1", section)
        self.assertIn("DOC2", section)
        self.assertIn("https://example.com/filing", section)
        self.assertIn("not GAAP cash economics", section)
        self.assertIn("Adjustments are issuer-defined", section)
        self.assertNotIn("secret-token", md)

    def test_row_cap(self):
        result = _non_gaap_result()
        rows = result["equibles"]["non_gaap"]["rows"]
        for index in range(5):
            extra = copy.deepcopy(rows[0])
            extra["period"] = f"FY201{index}"
            extra["adjustment_total"] = 0
            rows.append(extra)
        section = _section(render_company_report(result), "Accounting quality")
        self.assertIn("(+1 more non-GAAP reconciliation row(s) supplied, not shown.)", section)


class GovernanceTests(unittest.TestCase):
    def test_comp_ownership_and_votes_factual_rendering(self):
        md = render_company_report(_governance_result())
        section = _section(md, "Management quality and governance")
        self.assertIn("Equibles executive compensation", section)
        self.assertIn("2024", section)
        self.assertIn("2025", section)
        self.assertIn("total 900.0", section)
        self.assertIn("stock_awards 600.0", section)
        self.assertIn("COMP1", section)
        self.assertIn("Equibles insider ownership", section)
        self.assertIn("count/holders 12", section)
        self.assertIn("total reported shares 3,450,000", section)
        self.assertIn("Latest transaction context (as supplied)", section)
        self.assertIn("A. Holder", section)
        self.assertIn("2026-11-01", section)
        self.assertIn("Equibles shareholder votes", section)
        self.assertIn("2026-05-20", section)
        self.assertIn("Elect director", section)
        self.assertIn("outcome passed", section)
        self.assertIn("withheld (as supplied) 12345", section)
        self.assertIn("withheld 12345", section)
        self.assertIn("Advisory pay vote", section)
        self.assertIn("against 200000", section)
        self.assertIn("VOTE1", section)
        self.assertIn("do not by themselves support a misconduct inference", section)

    def test_missing_governance_is_unknown(self):
        section = _section(render_company_report(_base_result()), "Management quality and governance")
        self.assertIn("Equibles executive compensation: unavailable/unknown", section)
        self.assertIn("Equibles insider ownership: unavailable/unknown", section)
        self.assertIn("Equibles shareholder votes: unavailable/unknown", section)

    def test_vote_withheld_unknown_not_zero_dissent(self):
        result = _governance_result()
        result["equibles"]["governance"]["shareholder_votes"] = {"available": True, "summary": {}, "meetings": []}
        section = _section(render_company_report(result), "Management quality and governance")
        self.assertIn("withheld (as supplied) unknown", section)
        self.assertIn("none supplied (unknown, not zero dissent)", section)


class ExternalAnalystTests(unittest.TestCase):
    def test_forward_revenue_eps_and_multiples_post_freeze_context(self):
        md = render_company_report(_external_result())
        section = _section(md, "External analyst comparison")
        self.assertIn("independent 12.0% vs consensus 10.0%", section)
        self.assertIn("difference 2.0%", section)
        self.assertIn("consensus range 11,000.0-13,000.0", section)
        self.assertIn("EPS 2027-12-31: independent 6.50 vs consensus 6.00", section)
        self.assertIn("difference 0.50", section)
        self.assertIn("consensus range 5.50-6.50", section)
        self.assertIn("analysts 18", section)
        self.assertIn("2027-12-31", section)
        self.assertIn("captured 2026-12-20", section)
        self.assertIn("age 2", section)
        self.assertIn("revision Consensus revised since the prior capture", section)
        self.assertIn("EPS consensus steady", section)
        self.assertIn("basis/currency GAAP", section)
        self.assertIn("Equibles valuation multiples (post-freeze cross-check only", section)
        self.assertIn("EV/EBITDA: 12.40x", section)
        self.assertIn("as of 2026-12-21", section)
        self.assertIn("Market value plus supplied debt minus supplied cash", section)
        self.assertIn("Software peers", section)
        self.assertIn("minority interest treatment unknown", section)
        self.assertIn("Post-freeze comparison only", section)

    def test_withheld_internal_valuation_suppresses_forward_comparison(self):
        result = _external_result()
        result["publication"] = {"authoritative_valuation_fields_withheld": True}
        result["base_value_per_share_published"] = None
        md = render_company_report(result)
        section = _section(md, "External analyst comparison")
        self.assertIn("internal-vs-external valuation comparison withheld", section)
        self.assertIn("Forward revenue/EPS consensus comparison withheld", section)
        self.assertNotIn("independent 6.50 vs consensus 6.00", section)
        self.assertNotIn("independent 12.0% vs consensus 10.0%", section)
        self.assertIn("no internal comparison is shown because the internal valuation is withheld", section)

    def test_eps_basis_withheld_row_is_not_compared(self):
        result = _external_result()
        eps_row = result["external_analyst_comparison"]["comparison"]["forward_consensus_comparison"]["eps_comparisons"][0]
        eps_row["basis_withheld"] = "EPS basis conflicted"
        eps_row["comparable"] = False
        section = _section(render_company_report(result), "External analyst comparison")
        self.assertIn("EPS 2027-12-31: comparison withheld", section)
        self.assertIn("EPS basis conflicted", section)
        self.assertNotIn("independent 6.50 vs consensus 6.00", section)


class DebtAndPerShareTests(unittest.TestCase):
    def test_debt_atm_buyback_and_per_share_distinctions(self):
        md = render_company_report(_debt_result())
        section = _section(md, "Debt, financing and per-share economics")
        self.assertTrue(section)
        self.assertLess(md.index("## Current financial position"), md.index("## Debt, financing and per-share economics"))
        self.assertLess(md.index("## Debt, financing and per-share economics"), md.index("## Business model"))
        self.assertIn("examined_through 2026-09-30", section)
        self.assertIn("unprocessed_filing_count 2", section)
        self.assertIn("not evidence of no debt", section)
        self.assertIn("Long-term debt: 5,000.0 USD", section)
        self.assertIn("Maturity schedule", section)
        self.assertIn("2028: 1,000.0 USD", section)
        self.assertIn("2030: 2,000.0 USD", section)
        self.assertIn("Lease coverage covenant", section)
        self.assertIn("threshold 1.50x", section)
        self.assertIn("unsecured notes", section)
        self.assertIn("maturity_date 2030-01-01", section)
        self.assertIn("Buyback authorization (capacity, not execution)", section)
        self.assertIn("authorized 10,000.0 USD_m", section)
        self.assertIn("Executed repurchases year-to-date", section)
        self.assertIn("dollars 500.0", section)
        self.assertIn("Authorizations are not executed repurchases", section)
        self.assertIn("ATM program announced 2026-01-15", section)
        self.assertIn("shares_issued_total=200000", section)
        self.assertIn("authorization is capacity, not shares actually sold", section)
        self.assertIn("remaining shares 800,000", section)
        self.assertIn("buybacks 500.0; SBC 700.0; buybacks minus SBC -200.0; buybacks/SBC 0.71x", section)
        self.assertIn("conclusion: share count fell", section)
        self.assertIn("Supplied observation: share count fell despite SBC", section)
        self.assertIn("ATM authorization differs from shares actually issued", section)
        self.assertIn("does not alter the forecast or valuation", section)

    def test_share_count_rising_is_not_reported_as_falling(self):
        result = _debt_result()
        evolution = result["capital_allocation"]["equibles_per_share_economics"]["share_evolution"]
        evolution["last_shares"] = 1100000
        evolution["net_change_pct"] = 0.10
        evolution["net_reduction_pct"] = -0.10
        section = _section(render_company_report(result), "Debt, financing and per-share economics")
        self.assertIn("conclusion: share count did not fall (it rose)", section)
        self.assertNotIn("conclusion: share count fell.", section)

    def test_missing_covenants_and_maturity_are_unknown_not_absent(self):
        result = _debt_result()
        debt = result["equibles"]["debt_profile"]
        debt.pop("covenants", None)
        debt.pop("maturity_schedule", None)
        section = _section(render_company_report(result), "Debt, financing and per-share economics")
        self.assertIn("Maturity schedule: unavailable/not supplied (unknown, not zero maturities)", section)
        self.assertIn("Covenants: unavailable/not supplied", section)
        self.assertIn("silence is not evidence that no covenants exist", section)


class MaterialIrNewsTests(unittest.TestCase):
    def test_ir_news_compact_with_link_and_duplication_note(self):
        result = _base_result()
        result["equibles"] = {
            "ir_news": {
                "summary": {"count": 1},
                "items": [
                    {
                        "title": "Investor day announced",
                        "date": "2026-12-01",
                        "url": "https://example.com/ir/investor-day?token=secret-token",
                        "summary": "The issuer announced an investor day.",
                        "evidence_ids": ["IRNEWS1"],
                    }
                ],
                "limitations": ["Issuer material only."],
            }
        }
        md = render_company_report(result)
        macro = _section(md, "Macro dependencies")
        self.assertIn("Equibles IR news (issuer/press context only; may duplicate other evidence", macro)
        self.assertIn("Investor day announced", macro)
        self.assertIn("2026-12-01", macro)
        self.assertIn("https://example.com/ir/investor-day", macro)
        self.assertIn("announced an investor day", macro)
        self.assertIn("IRNEWS1", macro)
        self.assertNotIn("secret-token", md)


class MissingDataAndSafetyTests(unittest.TestCase):
    def test_minimal_result_says_unavailable_unknown_not_zero(self):
        md = render_company_report(_base_result())
        self.assertIn("## What changed since last quarter", md)
        self.assertIn("Change summary unavailable", md)
        self.assertIn("Equibles non-GAAP reconciliation: unavailable", _section(md, "Accounting quality"))
        self.assertIn("Equibles debt profile: unavailable", _section(md, "Debt, financing and per-share economics"))
        self.assertIn("Equibles per-share economics: unavailable/unknown", _section(md, "Debt, financing and per-share economics"))
        external = _section(md, "External analyst comparison")
        self.assertIn("Forward revenue/EPS consensus comparison: unavailable", external)
        self.assertIn("Equibles valuation multiples context: unavailable", external)
        self.assertNotRegex(md, r"\{['\"]")
        self.assertNotRegex(md, r"\[\{")

    def test_full_synthetic_report_has_no_raw_repr_and_is_deterministic(self):
        result = _debt_result()
        result["equibles"].update(_what_changed_result()["equibles"])
        result["equibles"]["governance"] = _governance_result()["equibles"]["governance"]
        result["external_analyst_comparison"] = _external_result()["external_analyst_comparison"]
        first = render_company_report(result)
        second = render_company_report(copy.deepcopy(result))
        self.assertEqual(first, second)
        self.assertNotRegex(first, r"\{['\"]")
        self.assertNotRegex(first, r"\[\{")
        self.assertNotIn("'amount':", first)
        self.assertNotIn("secret-token", first)


class ActualBuilderShapeTests(unittest.TestCase):
    """Shapes produced by the Equibles acquisition normalizers (equibles_research)."""

    def test_change_summary_actual_builder_shape(self):
        result = _base_result()
        result["equibles"] = {
            "change_summary": {
                "items": [
                    {
                        "kind": "operating_kpi_change",
                        "label": "Subscribers",
                        "metric_key": "subscribers",
                        "previous_period": "2024-12-31",
                        "previous_value": 240,
                        "current_period": "2025-12-31",
                        "current_value": 270,
                        "change": 30,
                        "change_percent": 0.125,
                        "unit": "millions",
                        "accounting_basis": "reported",
                        "evidence_ids": ["KPI-CHG1"],
                        "interpretation": "Reported Subscribers rose from 240 to 270 millions.",
                        "next_test": "Check whether Subscribers remains at the 270 millions level.",
                    },
                    {
                        "kind": "guidance_revision",
                        "metric": "revenue",
                        "period": "FY2027",
                        "basis": "reported",
                        "previous": {"filed_date": "2026-01-15", "low": 2300, "high": 2400, "midpoint": 2350},
                        "current": {"filed_date": "2026-10-20", "low": 2200, "high": 2300, "midpoint": 2250},
                        "change": -100,
                        "low_change": -100,
                        "high_change": -100,
                        "evidence_ids": ["GUIDE-CHG1"],
                        "interpretation": "Guidance was originally 2300 to 2400 and revised to 2200 to 2300.",
                        "next_test": "Compare the next reported actual against the current range.",
                    },
                    {
                        "kind": "management_commentary",
                        "period": "Q3 FY2026",
                        "call_date": "2026-10-30",
                        "speaker": "Jane Doe",
                        "speaker_role": "Chief Financial Officer",
                        "section": "Prepared remarks",
                        "excerpt": "Retention remained resilient through the quarter.",
                        "evidence_id": "CALL-X1",
                    },
                    {
                        "kind": "ir_news",
                        "published_at": "2026-11-02",
                        "title": "Contract win announced",
                        "url": "https://example.com/ir/win",
                        "summary": "The issuer announced a contract.",
                        "evidence_id": "IR-X1",
                    },
                ],
                "limitations": ["One KPI series lacked two comparable points."],
            }
        }
        section = _section(render_company_report(result), "What changed since last quarter")
        self.assertIn("previous period 2024-12-31", section)
        self.assertIn("current period 2025-12-31", section)
        self.assertIn("change percent 12.5%", section)
        self.assertIn("accounting basis reported", section)
        self.assertIn("direction lowered on supplied midpoints (change -100.0)", section)
        self.assertIn("original filed 2026-01-15", section)
        self.assertIn("current filed 2026-10-20", section)
        self.assertIn("low change -100.0", section)
        self.assertIn("section Prepared remarks", section)
        self.assertIn("CALL-X1", section)
        self.assertIn("IR-X1", section)

    def test_non_gaap_actual_builder_shape(self):
        result = _base_result()
        result["equibles"] = {
            "non_gaap": {
                "rows": [
                    {
                        "non_gaap_metric": "Adjusted operating income",
                        "gaap_metric": "Operating income",
                        "period": "FY2025",
                        "period_ended": "2025-12-31",
                        "non_gaap_value": 580,
                        "gaap_value": 250,
                        "unit": "USD_m",
                        "basis": "reported",
                        "adjustments": [{"label": "stock-based compensation", "amount": 300}],
                        "adjustment_total": 300,
                        "source_quote": "Adjusted operating income excludes stock-based compensation.",
                        "filed_date": "2026-02-01",
                        "form": "10-K",
                        "document_id": "DOC-X1",
                        "reconciliation": {"status": "reconciled", "expected_non_gaap": 550, "difference": 30},
                    },
                    {
                        "non_gaap_metric": "Adjusted operating income",
                        "period": "FY2024",
                        "period_ended": "2024-12-31",
                        "non_gaap_value": 320,
                        "gaap_value": 200,
                        "unit": "USD_m",
                        "adjustments": [{"label": "stock-based compensation", "amount": 120}],
                        "adjustment_total": 120,
                        "document_id": "DOC-X0",
                        "reconciliation": {"status": "reconciled", "expected_non_gaap": 320, "difference": 0},
                    },
                ],
                "summary": {
                    "recurring_adjustment_labels": [{"label": "stock-based compensation", "periods": ["2024-12-31", "2025-12-31"], "period_count": 2}],
                    "reconciliation_checks": [{"status": "reconciled"}, {"status": "reconciled"}],
                    "limitations": ["Adjusted results are not equated with GAAP cash economics."],
                },
                "provenance": {"source_url": "https://example.com/bridge"},
            }
        }
        section = _section(render_company_report(result), "Accounting quality")
        self.assertIn("Adjusted operating income (FY2025)", section)
        self.assertIn("reconciliation reconciled", section)
        self.assertIn("Arithmetic reconciliation status (as supplied): reconciled", section)
        self.assertIn("stock-based compensation (2)", section)
        self.assertIn("DOC-X1", section)
        self.assertIn("basis reported", section)
        self.assertIn("form 10-K", section)

    def test_debt_extended_and_atm_actual_shapes(self):
        result = _debt_result()
        result["equibles"]["debt_profile"] = {
            "provider": "Equibles",
            "as_of": "2026-12-22",
            "coverage": {"examined_through": "2026-09-30", "unprocessed_filing_count": 1},
            "instruments": [
                {
                    "instrument_type": "unsecured notes",
                    "reference": "Notes 2030",
                    "status": "outstanding",
                    "maturity_date": "2030-01-01",
                    "outstanding_principal": 2000,
                    "carrying_amount": 1950,
                    "currency": "USD",
                    "covenants": ["Fixed charge covenant at or above 1.50x"],
                    "covenant_count": 1,
                    "terms": "Unsecured senior notes",
                    "history_count": 2,
                    "history_summary": [{"date": "2026-01-01", "amount": 2000}],
                }
            ],
            "maturity_schedule": [
                {"year": 2030, "currency": "USD", "principal_total": 2000, "carrying_total": 1950, "instrument_count": 1, "references": ["Notes 2030"]}
            ],
            "instrument_count": 1,
            "active_instrument_count": 1,
            "covenant_disclosure_count": 1,
            "limitations": ["Covenant information is limited to explicitly disclosed fields."],
        }
        result["equibles"]["shareholder_returns"]["atm_programs"] = {
            "programs": [
                {
                    "announced_date": "2026-01-15",
                    "capacity_amount": 2000,
                    "capacity_shares": 1000000,
                    "currency": "USD",
                    "sold_amount": 300,
                    "sold_shares": 200000,
                    "sold_as_of": "2026-09-30",
                    "remaining_amount": 1700,
                    "remaining_shares": 800000,
                    "remaining_as_of": "2026-09-30",
                }
            ],
            "summary": {
                "program_count": 1,
                "sold_amount_total_by_currency": {"USD": 300},
                "sold_shares_total": 200000,
                "limitations": ["ATM capacity is not executed issuance."],
            },
            "provenance": {"source_url": "https://example.com/atm"},
        }
        section = _section(render_company_report(result), "Debt, financing and per-share economics")
        self.assertIn("covenant_disclosure_count 1", section)
        self.assertIn("2030: 2,000.0 USD; carrying total 1,950.0; instruments 1", section)
        self.assertIn("references Notes 2030", section)
        self.assertIn("Fixed charge covenant at or above 1.50x", section)
        self.assertIn("Notes 2030:", section)
        self.assertIn("terms Unsecured senior notes", section)
        self.assertIn("covenant_count 1.00", section)
        self.assertIn("authorized 2,000.0", section)
        self.assertIn("authorized shares 1,000,000", section)
        self.assertIn("shares sold 200,000", section)
        self.assertIn("sold as of 2026-09-30", section)
        self.assertIn("ATM sold amount total by currency (as supplied): USD 300.0", section)

    def test_governance_actual_builder_shapes(self):
        result = _base_result()
        result["equibles"] = {
            "governance": {
                "executive_compensation": {
                    "years": [
                        {
                            "fiscal_year": 2025,
                            "executives": [
                                {
                                    "name": "Chief Executive Person",
                                    "role": "Chief Executive Officer",
                                    "salary": 100,
                                    "bonus": 50,
                                    "stock_awards": 300,
                                    "option_awards": 50,
                                    "total": 500,
                                }
                            ],
                        }
                    ],
                    "summary": {
                        "years": [2025],
                        "year_count": 1,
                        "summary_by_year": [
                            {
                                "fiscal_year": 2025,
                                "executive_count": 1,
                                "reported_total_sum": 500,
                                "stock_awards_sum": 300,
                                "option_awards_sum": 50,
                                "chief_executive_total": 500,
                                "chief_executive_name": "Chief Executive Person",
                            }
                        ],
                        "newest_year_summary": {"fiscal_year": 2025, "executives": [{"name": "Chief Executive Person", "total": 500, "stock_awards": 300, "option_awards": 50}]},
                        "newest_proxy_document_id": "PROXY-X1",
                    },
                },
                "insider_ownership": {
                    "rows": [
                        {
                            "insider_name": "A. Holder",
                            "role": "Director",
                            "shares_owned": 2000000,
                            "last_transaction_type": "sale",
                            "last_transaction_date": "2026-11-01",
                        },
                        {"insider_name": "B. Holder", "role": "Officer", "shares_owned": 1450000, "last_transaction_type": "purchase", "last_transaction_date": "2026-10-01"},
                    ],
                    "summary": {
                        "row_count": 2,
                        "aggregate_reported_shares": 3450000,
                        "largest_reported_holding": {"insider_name": "A. Holder", "role": "Director", "shares_owned": 2000000},
                        "as_of": "2026-12-22",
                    },
                },
                "shareholder_votes": {
                    "meetings": [
                        {
                            "meeting_date": "2026-05-20",
                            "proposal_count": 1,
                            "passed_count": 1,
                            "failed_count": 0,
                            "filings": [
                                {
                                    "form": "8-K",
                                    "filed_date": "2026-05-22",
                                    "document_id": "VOTE-DOC1",
                                    "filing_url": "https://example.com/vote-filing",
                                    "proposals": [
                                        {
                                            "number": 1,
                                            "title": "Elect director",
                                            "votes_for": 1000000,
                                            "votes_against": 50000,
                                            "votes_abstain": 1000,
                                            "votes_withheld": 12345,
                                            "broker_non_votes": 5000,
                                            "outcome": "passed",
                                        }
                                    ],
                                }
                            ],
                        }
                    ],
                    "summary": {"meeting_count": 1, "proposal_count": 1},
                },
            }
        }
        section = _section(render_company_report(result), "Management quality and governance")
        self.assertIn("reported total sum for 2025", section)
        self.assertIn("stock_awards 300.0", section)
        self.assertIn("option_awards 50.0", section)
        self.assertIn("Newest-year chief executive (as supplied): Chief Executive Person total 500.0", section)
        self.assertIn("Chief Executive Person", section)
        self.assertIn("PROXY-X1", section)
        self.assertIn("total reported shares 3,450,000", section)
        self.assertIn("Largest reported holding (as supplied): A. Holder (Director) with 2,000,000 shares", section)
        self.assertIn("Latest transaction context (as supplied)", section)
        self.assertIn("last_transaction_type", section) if "last_transaction_type" in section else self.assertIn("type sale", section)
        self.assertIn("2026-11-01", section)
        self.assertIn("passed_count 1", section)
        self.assertIn("votes_for 1000000", section)
        self.assertIn("votes_withheld 12345", section)
        self.assertIn("VOTE-DOC1", section)

    def test_per_share_actual_builder_shape(self):
        result = _debt_result()
        result["capital_allocation"] = {
            "equibles_per_share_economics": {
                "provider": "Equibles",
                "as_of": "2026-12-22",
                "buybacks_total": 500,
                "sbc_total": 700,
                "buybacks_minus_sbc": -200,
                "buybacks_over_sbc": 0.71,
                "atm_programs": {
                    "program_count": 1,
                    "capacity_amounts": [2000],
                    "sold_amounts_disclosed": [300],
                    "sold_shares_disclosed": [200000],
                    "remaining_shares": [800000],
                },
                "share_evolution": {
                    "first_period": "FY2023",
                    "last_period": "FY2025",
                    "first_shares": 1000000,
                    "last_shares": 900000,
                    "net_change_pct": -0.10,
                    "net_reduction_pct": 0.10,
                    "basis": "reported share count change",
                },
                "observations": ["Cumulative buybacks 500 versus cumulative SBC 700."],
                "limitations": ["SBC total unavailable in some windows; missing SBC is not zero."],
                "scope": "factual per-share economics augmentation only",
            }
        }
        section = _section(render_company_report(result), "Debt, financing and per-share economics")
        self.assertIn("buybacks 500.0; SBC 700.0; buybacks minus SBC -200.0; buybacks/SBC 0.71x", section)
        self.assertIn("sold amounts disclosed 300", section)
        self.assertIn("sold shares disclosed 200000", section)
        self.assertIn("conclusion: share count fell", section)


if __name__ == "__main__":
    unittest.main()
