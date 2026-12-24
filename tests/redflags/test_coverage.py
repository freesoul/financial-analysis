"""7.2E-L regression tests: evidence-based coverage and issuer-wide eligibility.

These encode the review findings against commit a4fd399:

* a nonempty list of ``unknown`` findings must not qualify as research coverage;
* unknown-only findings must never produce purchase eligibility;
* a critical unresolved finding blocks automatic purchase eligibility;
* a serious finding requiring manual review has consistent machine-readable permissions;
* coverage is tracked per category and per applicable rule;
* "no red flag" / "adequate investigation, no concern" / "insufficient investigation" are
  distinct;
* a category-filtered view never overrides or conceals issuer-wide eligibility.
"""
# pylint: disable=missing-class-docstring, missing-function-docstring, import-outside-toplevel, unused-argument, redefined-outer-name

import unittest

from invest.redflags.context import CompanyContext
from invest.redflags.coverage import (
    FULLY_ASSESSED,
    INSUFFICIENT_EVIDENCE,
    NOT_APPLICABLE,
    PARTIALLY_ASSESSED,
    UNASSESSED,
    assess_coverage,
)
from invest.redflags.registry import build_default_registry
from invest.redflags.service import run_portfolio_red_flags, run_red_flags


def _rich_payload(**kw):
    """A payload with enough evidence to fully assess the accounting rules and governance."""
    base = {
        "issuer_id": "ACME",
        "industry": "industrials",
        "as_of": "2024-12-31",
        "period_end": "2024-12-31",
        "facts": {
            "revenue": 1000.0,
            "net_income": 90.0,
            "operating_cash_flow": 120.0,
            "capex": 30.0,
            "total_assets": 800.0,
            "total_debt": 150.0,
            "equity": 400.0,
            "receivables": 100.0,
            "ebit": 120.0,
            "interest_expense": 10.0,
            "goodwill_and_intangibles": 100.0,
            "sbc": 10.0,
            "diluted_shares": 100.0,
            "dividends_paid": -20.0,
            "working_capital": 120.0,
            "retained_earnings": 250.0,
            "total_liabilities": 400.0,
        },
        "prior_facts": {"revenue": 900.0, "net_income": 80.0, "total_assets": 780.0, "receivables": 95.0, "diluted_shares": 101.0, "total_debt": 140.0, "total_liabilities": 390.0},
        "metrics": {
            "net_debt": 100.0,
            "ebitda": 160.0,
            "roic": 0.14,
            "wacc": 0.09,
            "gross_margin": 0.42,
            "prior_gross_margin": 0.41,
            "operating_margin": 0.12,
            "prior_operating_margin": 0.11,
            "dso": 35.0,
            "dio": 40.0,
            "dpo": 30.0,
        },
        "governance": {
            "executive_turnover": [],
            "turnover_covered": True,
            "independent_director_pct": 0.8,
            "voting_structure": {"dual_class": False},
            "compensation": {"ceo_total_comp": 5_000_000, "tsr_3y": 0.20, "pay_vs_peer_median": 1.1},
            "insider_transactions": [],
            "insider_covered": True,
            "insider_pledged_pct": 0.0,
            "pledging_covered": True,
            "related_party_transactions": [],
            "rpt_covered": True,
            "litigation": [],
            "litigation_covered": True,
        },
        "capital": {"net_share_reduction": 0.01, "buyback_spend": 12.0, "debt_increase_same_period": 0.0, "acquisitions": [], "acquisitions_covered": True},
        "business": {
            "market_share": 0.10,
            "prior_market_share": 0.10,
            "pricing_change": 0.03,
            "volume_change": 0.02,
            "top_customer_share": 0.12,
            "decline_signals": [],
            "industry_template_result": {"template": "industrials", "flagged": False, "detail": "stable"},
        },
        "dependencies": {"cyclical": False},
        "extra": {"governance_filings": {"annual_reports_retrieved": True, "proxy_retrieved": True, "insider_forms_retrieved": True, "internal_control_retrieved": True}, "filings_complete": True},
    }
    base.update(kw)
    return base


class MissingEvidenceEligibilityTests(unittest.TestCase):
    def test_unknown_only_findings_are_unassessed(self):
        # A payload with no facts and no governance: every applicable rule returns UNKNOWN.
        r = run_red_flags({"issuer_id": "EMPTY", "as_of": "2024-12-31", "facts": {}, "metrics": {}})
        statuses = {f.status.value for f in r["all_findings"]}
        self.assertIn("unknown", statuses)
        self.assertEqual(r["coverage"]["overall"], UNASSESSED)
        self.assertEqual(r["assessment"]["purchase_eligibility"], "unassessed")
        self.assertTrue(r["assessment"]["unassessed"])

    def test_nonempty_unknown_list_is_not_coverage(self):
        # Directly exercise the review bug: findings exist but all are UNKNOWN.
        r = run_red_flags({"issuer_id": "EMPTY", "as_of": "2024-12-31", "facts": {}, "metrics": {}})
        self.assertGreater(r["summary"]["total"], 0)
        self.assertNotEqual(r["assessment"]["purchase_eligibility"], "allowed")
        self.assertFalse(r["assessment"]["covered"])

    def test_fully_assessed_clean_issuer_is_allowed(self):
        r = run_red_flags(_rich_payload())
        # Governance is fully evidenced and clean. Accounting is mostly assessed but a few
        # deterministic models cannot be computed from this flat fact dict (correctly recorded
        # as insufficient evidence for *those rules*, not silently cleared).
        acc = r["coverage"]["categories"]["accounting_and_financial_quality"]
        self.assertIn(acc["state"], (FULLY_ASSESSED, PARTIALLY_ASSESSED))
        self.assertGreater(acc["assessed_fraction"], 0.75)
        gov = r["coverage"]["categories"]["management_and_governance"]
        self.assertEqual(gov["state"], FULLY_ASSESSED)
        # No actionable finding: every diagnostic category has usable evidence, so the issuer is
        # fully assessed with no identified concern and automatic purchase is allowed.
        self.assertEqual(r["assessment"]["purchase_eligibility"], "allowed")
        self.assertFalse(r["assessment"]["unassessed"])

    def test_insufficient_investigation_is_distinct_from_no_red_flag(self):
        # Only governance evidence is present: accounting rules remain unassessed.
        r = run_red_flags(
            {
                "issuer_id": "PARTIAL",
                "industry": "industrials",
                "as_of": "2024-12-31",
                "governance": {
                    "executive_turnover": [],
                    "turnover_covered": True,
                    "independent_director_pct": 0.7,
                    "voting_structure": {"dual_class": False},
                    "compensation": {"ceo_total_comp": 1.0, "tsr_3y": 0.1, "pay_vs_peer_median": 1.0},
                    "insider_transactions": [],
                    "insider_covered": True,
                    "insider_pledged_pct": 0.0,
                    "pledging_covered": True,
                    "related_party_transactions": [],
                    "rpt_covered": True,
                    "litigation": [],
                    "litigation_covered": True,
                },
                "extra": {"governance_filings": {"annual_reports_retrieved": True}},
            }
        )
        # The issuer is not "unassessed" (some coverage) but eligibility is not "allowed".
        self.assertIn(r["assessment"]["purchase_eligibility"], ("partial_coverage", "manual_review", "insufficient_evidence"))
        acc_state = r["coverage"]["categories"]["accounting_and_financial_quality"]["state"]
        self.assertIn(acc_state, (UNASSESSED, INSUFFICIENT_EVIDENCE))

    def test_critical_unresolved_blocks_purchase(self):
        r = run_red_flags(
            _rich_payload(extra={"governance_filings": {"annual_reports_retrieved": True}, "filings_complete": True, "restatements": [{"summary": "revenue restated", "material": True}]})
        )
        self.assertEqual(r["assessment"]["purchase_eligibility"], "blocked")
        pe = r["assessment"]["consequence"]["purchase_eligibility"]
        self.assertFalse(pe["automatic_purchase_allowed"])
        self.assertIn("never", pe["note"])

    def test_serious_requires_manual_review_consistently(self):
        # Material related-party transaction -> SERIOUS/HIGH -> manual review.
        gov = dict(_rich_payload()["governance"])
        gov["related_party_transactions"] = [{"material": True, "summary": "lease to chairman family trust"}]
        r = run_red_flags(_rich_payload(governance=gov))
        self.assertEqual(r["assessment"]["purchase_eligibility"], "manual_review")
        self.assertTrue(r["assessment"]["consequence"]["purchase_eligibility"]["requires_manual_review"])

    def test_not_applicable_industry_rules(self):
        r = run_red_flags(_rich_payload(industry="bank"))
        # Beneish/Altman/Piotroski excluded for banks.
        per_rule = r["coverage"]["per_rule"]
        for rid in ("MODEL_BENEISH_M", "MODEL_ALTMAN_Z", "MODEL_PIOTROSKI_F"):
            self.assertEqual(per_rule[rid]["state"], NOT_APPLICABLE)


class CoverageTrackingTests(unittest.TestCase):
    def test_coverage_is_per_rule_and_per_category(self):
        r = run_red_flags(_rich_payload())
        cov = r["coverage"]
        self.assertIn("per_rule", cov)
        self.assertIn("categories", cov)
        self.assertEqual(cov["per_rule"]["GOV_BOARD_INDEPENDENCE"]["state"], FULLY_ASSESSED)
        self.assertGreater(cov["applicable_rules"], 0)
        total = sum(cov["counts"].values())
        self.assertEqual(total, len(cov["per_rule"]))

    def test_category_partial(self):
        r = run_red_flags(_rich_payload(capital={"net_share_reduction": 0.01}))
        cap = r["coverage"]["categories"]["capital_allocation"]
        # Only dilution is evidenced; buybacks/debt/acquisitions are not.
        self.assertIn(cap["state"], (PARTIALLY_ASSESSED, INSUFFICIENT_EVIDENCE))
        self.assertGreater(len(cap["unassessed_rules"]), 0)

    def test_direct_coverage_api(self):
        from invest.redflags.engine import evaluate_all

        ctx = CompanyContext(issuer_id="X", facts={"net_income": 1.0, "operating_cash_flow": 1.0}, metrics={})
        registry = build_default_registry()
        cov = assess_coverage(evaluate_all(ctx, registry), ctx, registry)
        self.assertEqual(cov["per_rule"]["ACC_CASH_CONVERSION"]["state"], FULLY_ASSESSED)
        self.assertIn("fact:operating_cash_flow", cov["per_rule"]["ACC_CASH_CONVERSION"]["present"])


class CategoryFilterEligibilityTests(unittest.TestCase):
    def _blocked_payload(self):
        return _rich_payload(
            extra={
                "governance_filings": {"annual_reports_retrieved": True},
                "filings_complete": True,
                "restatements": [{"summary": "the company restated its financial statements", "filed": "2026-11-01", "material": True}],
            }
        )

    def test_filter_does_not_override_issuer_wide_eligibility(self):
        full = run_red_flags(self._blocked_payload())
        filtered = run_red_flags(self._blocked_payload(), category_filter="capital_allocation")
        self.assertEqual(full["assessment"]["purchase_eligibility"], "blocked")
        # The filtered view only contains capital findings, but issuer-wide eligibility stays blocked.
        self.assertTrue(all(f.category == "capital_allocation" for f in filtered["findings"]))
        self.assertEqual(filtered["assessment"]["purchase_eligibility"], "blocked")
        self.assertEqual(filtered["view"]["issuer_wide_purchase_eligibility"], "blocked")
        self.assertTrue(filtered["view"]["issuer_wide_restrictions_hidden_if_read_alone"])

    def test_filter_clear_view_still_not_allowed_when_blocked(self):
        filtered = run_red_flags(self._blocked_payload(), category_filter="business_and_competitive")
        # Nothing actionable in this category, but the issuer remains blocked.
        self.assertNotEqual(filtered["assessment"]["purchase_eligibility"], "allowed")


class PortfolioEligibilityTests(unittest.TestCase):
    def test_duplicate_issuer_not_double_counted_and_unknown_is_unassessed(self):
        holdings = [
            {"issuer_id": "A", "nav": 100.0, "facts": {"net_income": 50, "operating_cash_flow": 10, "total_assets": 500}, "prior_facts": {"net_income": 60}, "governance": {}},
            {"issuer_id": "A", "nav": 100.0, "facts": {"net_income": 50, "operating_cash_flow": 10, "total_assets": 500}, "prior_facts": {"net_income": 60}, "governance": {}},
            {"issuer_id": "B", "nav": 50.0, "facts": {}},
        ]
        s = run_portfolio_red_flags(holdings)
        self.assertEqual(s["issuer_count"], 2)
        self.assertEqual(s["total_nav"], 250.0)
        # B has no evidence -> unassessed, never healthy.
        unassessed_ids = {row["issuer_id"] for row in s["unassessed"]}
        self.assertIn("B", unassessed_ids)

    def test_research_eligible_nav_separate_from_total(self):
        holdings = [
            {"issuer_id": "A", "nav": 100.0, "facts": {"net_income": 50, "operating_cash_flow": 10, "total_assets": 500}, "prior_facts": {"net_income": 60}, "governance": {}},
            {"issuer_id": "CASH", "nav": 900.0, "facts": {}, "research_eligible": False},
        ]
        s = run_portfolio_red_flags(holdings)
        self.assertEqual(s["total_nav"], 1000.0)
        self.assertEqual(s["research_eligible_nav"], 100.0)
        self.assertEqual(s["non_research_eligible_nav"], 900.0)


if __name__ == "__main__":
    unittest.main()


class ExternalGateTests(unittest.TestCase):
    def test_upstream_allowed_does_not_override_missing_evidence(self):
        # An upstream "allowed" must never turn an unassessed issuer into allowed.
        r = run_red_flags({"issuer_id": "EMPTY", "facts": {}}, external_gate={"purchase_eligibility": "allowed"})
        self.assertNotEqual(r["assessment"]["purchase_eligibility"], "allowed")

    def test_upstream_allowed_does_not_override_partial_coverage(self):
        r = run_red_flags({"issuer_id": "P", "facts": {}, "governance": {}}, external_gate={"purchase_eligibility": "allowed"})
        self.assertIn(r["assessment"]["purchase_eligibility"], ("partial_coverage", "insufficient_evidence", "unassessed", "manual_review", "blocked"))

    def test_upstream_blocked_wins_over_allowed(self):
        r = run_red_flags(_rich_payload(), external_gate={"purchase_eligibility": "blocked"})
        self.assertEqual(r["assessment"]["purchase_eligibility"], "blocked")
