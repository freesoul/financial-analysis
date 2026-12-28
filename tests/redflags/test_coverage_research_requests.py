"""WP9 tests: critical-rule coverage and deterministic research requests.

Covers the separation of critical coverage from the aggregate assessed fraction, the
``build_research_requests`` contract (reason/source/diagnostic for every gap, none for
fully-assessed or not-applicable rules), backwards-compatible ``coverage_gaps`` rows,
text/markdown rendering, and the invariant that missing evidence is never reclassified
as assessed/clear.
"""
# pylint: disable=missing-class-docstring, missing-function-docstring, import-outside-toplevel, unused-argument, redefined-outer-name

import unittest

from invest.redflags.context import CompanyContext
from invest.redflags.coverage import (
    COVERAGE_DIAGNOSTICS,
    CRITICAL_RULES,
    FULLY_ASSESSED,
    INSUFFICIENT_EVIDENCE,
    NOT_APPLICABLE,
    PARTIALLY_ASSESSED,
    UNASSESSED,
    assess_coverage,
    build_research_requests,
    coverage_gaps,
    critical_rules,
    is_critical_rule,
    rule_materiality,
)
from invest.redflags.registry import build_default_registry
from invest.redflags.service import render_markdown, render_text, run_portfolio_red_flags, run_red_flags


def _rich_payload(**kw):
    """Same shape as tests/redflags/test_coverage.py's rich payload (fully evidenced governance)."""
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


def _by_rule(requests):
    return {r["rule_id"]: r for r in requests}


class CriticalCoverageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.empty = run_red_flags({"issuer_id": "EMPTY", "as_of": "2024-12-31", "facts": {}, "metrics": {}})
        cls.rich = run_red_flags(_rich_payload())

    def test_critical_set_is_exposed_and_generic(self):
        self.assertEqual(critical_rules, CRITICAL_RULES)
        for rid in (
            "ACC_RESTATEMENT",
            "ACC_MATERIAL_WEAKNESS",
            "ACC_AUDITOR_CHANGE",
            "ACC_CASH_CONVERSION",
            "ACC_RECEIVABLES",
            "GOV_BOARD_INDEPENDENCE",
            "GOV_INSIDER_TXN",
            "GOV_RELATED_PARTY",
            "GOV_LITIGATION",
            "GOV_VOTING_STRUCTURE",
            "GOV_COMPENSATION",
            "CAP_ACQUISITIONS",
            "IND_SOFTWARE_NRR",
            "IND_SOFTWARE_RPO",
        ):
            self.assertTrue(is_critical_rule(rid), rid)
            self.assertEqual(rule_materiality(rid), "critical", rid)
        self.assertEqual(rule_materiality("ACC_FCF_CONVERSION"), "high")
        self.assertEqual(rule_materiality("BUS_MARKET_SHARE"), "medium")

    def test_critical_coverage_separates_from_aggregate(self):
        cov = self.rich["coverage"]
        crit = cov["critical_coverage"]
        # Existing aggregate keys are preserved unchanged.
        for key in ("overall", "assessed_fraction", "counts", "categories", "per_rule", "eligibility", "evidence_sources"):
            self.assertIn(key, cov)
        self.assertIn("critical_rules", cov)
        # Critical fraction is its own computation over applicable critical rules only.
        self.assertNotEqual(crit["assessed_fraction"], cov["assessed_fraction"])
        self.assertEqual(sum(crit["counts"].values()), crit["applicable_rules"])
        self.assertEqual(crit["total_applicable"], crit["applicable_rules"])
        assessed = crit["counts"][FULLY_ASSESSED] + crit["counts"][PARTIALLY_ASSESSED]
        expected = round(assessed / crit["applicable_rules"], 4) if crit["applicable_rules"] else 0.0
        self.assertEqual(crit["assessed_fraction"], expected)
        self.assertEqual(crit["unassessed_rules"], crit["not_fully_assessed_rules"])
        self.assertEqual(sorted(crit["unassessed_rules"]), crit["unassessed_rules"])
        # Per-rule rows expose the critical flag without changing their state semantics.
        self.assertTrue(cov["per_rule"]["ACC_RESTATEMENT"]["critical"])
        self.assertEqual(cov["per_rule"]["ACC_RESTATEMENT"]["materiality"], "critical")

    def test_empty_payload_all_applicable_critical_unassessed(self):
        crit = self.empty["coverage"]["critical_coverage"]
        self.assertGreater(crit["applicable_rules"], 0)
        self.assertEqual(crit["counts"][UNASSESSED], crit["applicable_rules"])
        self.assertEqual(crit["assessed_fraction"], 0.0)
        self.assertEqual(crit["unassessed_rules"], crit["applicable_critical_rules"])
        # Software rules are not applicable to a non-software issuer and are not gaps.
        self.assertIn("IND_SOFTWARE_NRR", crit["not_applicable_rules"])
        self.assertNotIn("IND_SOFTWARE_NRR", crit["applicable_critical_rules"])

    def test_software_critical_rules_only_when_applicable(self):
        sw = run_red_flags({"issuer_id": "SW", "industry": "software", "as_of": "2024-12-31", "facts": {}})
        crit = sw["coverage"]["critical_coverage"]
        self.assertIn("IND_SOFTWARE_NRR", crit["applicable_critical_rules"])
        self.assertIn("IND_SOFTWARE_RPO", crit["applicable_critical_rules"])
        self.assertEqual(crit["applicable_rules"], self.empty["coverage"]["critical_coverage"]["applicable_rules"] + 2)

    def test_custom_critical_rules_configuration(self):
        ctx = CompanyContext(issuer_id="X", facts={}, metrics={})
        cov = assess_coverage([], ctx, build_default_registry(), critical_rules=frozenset({"ACC_CASH_CONVERSION"}))
        crit = cov["critical_coverage"]
        self.assertEqual(crit["applicable_rules"], 1)
        self.assertEqual(crit["applicable_critical_rules"], ["ACC_CASH_CONVERSION"])
        self.assertEqual(crit["configured_critical_rules"], ["ACC_CASH_CONVERSION"])
        requests = _by_rule(build_research_requests(cov, ctx))
        self.assertEqual(requests["ACC_CASH_CONVERSION"]["materiality"], "critical")
        self.assertEqual(requests["ACC_FCF_CONVERSION"]["materiality"], "high")

    def test_existing_unknowns_are_not_reclassified(self):
        self.assertIn("unknown", {f.status.value for f in self.empty["all_findings"]})
        self.assertEqual(self.empty["coverage"]["overall"], UNASSESSED)
        self.assertEqual(self.empty["assessment"]["purchase_eligibility"], "unassessed")
        for rid in self.empty["coverage"]["critical_coverage"]["applicable_critical_rules"]:
            self.assertNotEqual(self.empty["coverage"]["per_rule"][rid]["state"], FULLY_ASSESSED, rid)
        # Rich payload: an evaluator-unknown critical rule stays insufficient (and gets a
        # request) even though overall eligibility is allowed — semantics are unchanged.
        self.assertEqual(self.rich["assessment"]["purchase_eligibility"], "allowed")
        self.assertEqual(self.rich["coverage"]["per_rule"]["ACC_AUDITOR_CHANGE"]["state"], INSUFFICIENT_EVIDENCE)
        self.assertIn("ACC_AUDITOR_CHANGE", _by_rule(self.rich["research_requests"]))


class ResearchRequestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.empty = run_red_flags({"issuer_id": "EMPTY", "as_of": "2024-12-31", "facts": {}, "metrics": {}})
        cls.rich = run_red_flags(_rich_payload())

    def test_unassessed_critical_rules_have_reason_source_and_question(self):
        requests = _by_rule(self.empty["research_requests"])
        for rid in self.empty["coverage"]["critical_coverage"]["applicable_critical_rules"]:
            self.assertIn(rid, requests, rid)
            req = requests[rid]
            self.assertEqual(req["materiality"], "critical", rid)
            self.assertTrue(req["reason"].strip(), rid)
            self.assertTrue(req["research_question"].strip(), rid)
            self.assertTrue(req["label"], rid)
            self.assertTrue(req["category"], rid)
            self.assertTrue(req["required_evidence"], rid)
            self.assertTrue(all(str(x).strip() for x in req["required_evidence"]), rid)
            self.assertTrue(req["likely_authoritative_source"].strip(), rid)
            self.assertIn("evidence_ids", req)
            self.assertIn(req["diagnostic"], COVERAGE_DIAGNOSTICS, rid)
        # Source mapping points at the right authoritative family per rule.
        self.assertIn("proxy", requests["GOV_BOARD_INDEPENDENCE"]["likely_authoritative_source"].lower())
        self.assertIn("form 3/4", requests["GOV_INSIDER_TXN"]["likely_authoritative_source"].lower())
        self.assertIn("8-k", requests["ACC_RESTATEMENT"]["likely_authoritative_source"].lower())
        self.assertIn("acquisition", requests["CAP_ACQUISITIONS"]["likely_authoritative_source"].lower())
        # Nothing was retrieved for the empty issuer: missing source, explicitly not acquired.
        self.assertFalse(requests["GOV_BOARD_INDEPENDENCE"]["source_acquired"])
        self.assertEqual(requests["GOV_BOARD_INDEPENDENCE"]["diagnostic"], "missing_source")
        self.assertEqual(requests["ACC_CASH_CONVERSION"]["diagnostic"], "missing_source")

    def test_fully_assessed_and_not_applicable_produce_no_requests(self):
        for result in (self.empty, self.rich):
            states = {rid: row["state"] for rid, row in result["coverage"]["per_rule"].items()}
            for req in result["research_requests"]:
                self.assertNotIn(states[req["rule_id"]], (FULLY_ASSESSED, NOT_APPLICABLE), req["rule_id"])
                self.assertIn(req["state"], (UNASSESSED, INSUFFICIENT_EVIDENCE, PARTIALLY_ASSESSED))
        rich_states = {rid: row["state"] for rid, row in self.rich["coverage"]["per_rule"].items()}
        self.assertEqual(rich_states["GOV_BOARD_INDEPENDENCE"], FULLY_ASSESSED)
        self.assertNotIn("GOV_BOARD_INDEPENDENCE", _by_rule(self.rich["research_requests"]))
        self.assertEqual(rich_states["IND_SOFTWARE_NRR"], NOT_APPLICABLE)
        self.assertNotIn("IND_SOFTWARE_NRR", _by_rule(self.rich["research_requests"]))

    def test_no_empty_reason_question_or_evidence_across_payloads(self):
        software = run_red_flags(
            {
                "issuer_id": "SW",
                "industry": "software",
                "as_of": "2024-12-31",
                "facts": {},
                "extra": {"governance_filings": {"annual_reports_retrieved": True}, "filings_complete": True},
            }
        )
        for result in (self.empty, self.rich, software):
            self.assertGreater(len(result["research_requests"]), 0)
            for req in result["research_requests"]:
                self.assertTrue(req["reason"].strip(), req["rule_id"])
                self.assertTrue(req["research_question"].strip(), req["rule_id"])
                self.assertIn(req["materiality"], ("critical", "high", "medium"))
                self.assertTrue(req["likely_authoritative_source"].strip(), req["rule_id"])

    def test_diagnostic_extraction_failed_when_source_retrieved(self):
        result = run_red_flags(
            {
                "issuer_id": "G",
                "industry": "industrials",
                "as_of": "2024-12-31",
                "facts": {},
                "extra": {"governance_filings": {"proxy_retrieved": True, "annual_reports_retrieved": True}},
            }
        )
        req = _by_rule(result["research_requests"])["GOV_BOARD_INDEPENDENCE"]
        self.assertTrue(req["source_acquired"])
        self.assertEqual(req["diagnostic"], "extraction_failed")
        self.assertIn("independent_director_pct", "; ".join(req["required_evidence"]))

    def test_diagnostic_stale_or_insufficient_for_insufficient_evidence(self):
        req = _by_rule(self.rich["research_requests"])["ACC_AUDITOR_CHANGE"]
        self.assertEqual(req["state"], INSUFFICIENT_EVIDENCE)
        self.assertEqual(req["diagnostic"], "stale_or_insufficient")
        self.assertTrue(req["source_acquired"])

    def test_diagnostic_likely_undisclosed_for_voluntary_software_metrics(self):
        result = run_red_flags(
            {
                "issuer_id": "SW",
                "industry": "software",
                "as_of": "2024-12-31",
                "facts": {},
                "extra": {"governance_filings": {"annual_reports_retrieved": True}, "filings_complete": True},
            }
        )
        requests = _by_rule(result["research_requests"])
        for rid in ("IND_SOFTWARE_NRR", "IND_SOFTWARE_RPO"):
            self.assertEqual(requests[rid]["diagnostic"], "likely_undisclosed", rid)
            self.assertFalse(requests[rid]["source_acquired"], rid)
            self.assertIn("operating disclosure", requests[rid]["likely_authoritative_source"].lower(), rid)

    def test_manual_partial_and_insufficient_coverage_requests(self):
        coverage = {
            "evidence_sources": {"annual_reports_retrieved": True, "proxy_retrieved": True},
            "per_rule": {
                "ACC_CASH_CONVERSION": {
                    "state": PARTIALLY_ASSESSED,
                    "category": "accounting_and_financial_quality",
                    "label": "OCF vs net income",
                    "missing": ["fact:operating_cash_flow"],
                    "present": ["fact:net_income"],
                    "required": ["fact:net_income", "fact:operating_cash_flow"],
                    "ratio": 0.5,
                },
                "GOV_BOARD_INDEPENDENCE": {
                    "state": INSUFFICIENT_EVIDENCE,
                    "category": "management_and_governance",
                    "label": "Board independence",
                    "missing": [],
                    "present": ["scope:independent_director_pct"],
                    "required": ["scope:independent_director_pct"],
                    "ratio": 1.0,
                    "reason": "evaluator returned unknown (inputs present but evaluation inconclusive)",
                },
                "ACC_RESTATEMENT": {
                    "state": FULLY_ASSESSED,
                    "category": "accounting_and_financial_quality",
                    "label": "Restatement",
                    "missing": [],
                    "present": ["scope:accounting_integrity"],
                    "required": ["scope:accounting_integrity"],
                    "ratio": 1.0,
                },
                "IND_SOFTWARE_NRR": {
                    "state": NOT_APPLICABLE,
                    "category": "business_and_competitive",
                    "label": "Software net revenue retention",
                    "missing": ["scope:software"],
                    "present": [],
                    "required": ["scope:software"],
                    "ratio": 0.0,
                },
            },
        }
        ctx = CompanyContext(
            issuer_id="X",
            facts={"net_income": 1.0, "_evidence_ids": {"net_income": "ev-ni-1"}},
            governance={"independent_director_pct": 0.7},
            extra={"governance_filings": {"proxy_retrieved": True, "annual_reports_retrieved": True}},
        )
        requests = build_research_requests(coverage, ctx)
        self.assertEqual([r["rule_id"] for r in requests], ["ACC_CASH_CONVERSION", "GOV_BOARD_INDEPENDENCE"])
        cash, board = requests
        self.assertEqual(cash["diagnostic"], "stale_or_insufficient")
        self.assertIn("fact:operating_cash_flow", "; ".join(cash["required_evidence"]))
        self.assertEqual(cash["evidence_ids"], ["ev-ni-1"])
        self.assertEqual(board["diagnostic"], "stale_or_insufficient")
        self.assertTrue(board["required_evidence"])  # non-empty even though missing == []
        self.assertIn("evaluator returned unknown", board["reason"])
        self.assertTrue(board["source_acquired"])

    def test_deterministic_ordering(self):
        again = run_red_flags({"issuer_id": "EMPTY", "as_of": "2024-12-31", "facts": {}, "metrics": {}})
        self.assertEqual(self.empty["research_requests"], again["research_requests"])
        rank = {"critical": 3, "high": 2, "medium": 1}
        keys = [(-rank[r["materiality"]], r["ratio"], -len(r["missing"]), r["rule_id"]) for r in self.empty["research_requests"]]
        self.assertEqual(keys, sorted(keys))
        # Direct API is pure: repeated calls on the same coverage/ctx are identical.
        ctx = CompanyContext(issuer_id="EMPTY", facts={}, metrics={})
        self.assertEqual(build_research_requests(self.empty["coverage"], ctx), build_research_requests(self.empty["coverage"], ctx))

    def test_coverage_gaps_backwards_compatible_and_extended(self):
        gaps = self.empty["coverage_gaps"]
        self.assertEqual(len(gaps), 10)  # historical default limit preserved
        for row in gaps:
            for key in ("rule_id", "category", "state", "missing", "ratio"):
                self.assertIn(key, row)
            for key in ("materiality", "label", "research_question", "required_evidence", "likely_authoritative_source", "source_acquired", "diagnostic", "reason", "evidence_ids"):
                self.assertIn(key, row)
            self.assertTrue(row["reason"].strip())
        legacy_sorted = sorted(gaps, key=lambda r: (r["ratio"], -len(r["missing"]), r["rule_id"]))
        self.assertEqual(gaps, legacy_sorted)
        # Without ctx, gaps still build from the coverage block alone.
        bare = coverage_gaps(self.empty["coverage"], limit=3)
        self.assertEqual(len(bare), 3)
        self.assertTrue(all(row["reason"].strip() for row in bare))


class ServiceRenderingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.empty = run_red_flags({"issuer_id": "EMPTY", "as_of": "2024-12-31", "facts": {}, "metrics": {}})

    def test_service_result_exposes_requests_and_critical_coverage(self):
        self.assertIn("critical_coverage", self.empty["coverage"])
        self.assertGreater(len(self.empty["research_requests"]), 0)
        self.assertEqual(self.empty["research_requests"][0]["rule_id"], self.empty["research_requests"][0]["rule_id"])

    def test_render_text_includes_critical_coverage_and_requests(self):
        txt = render_text(self.empty)
        self.assertIn("Critical-rule coverage", txt)
        self.assertIn("Research requests (top)", txt)
        top_id = self.empty["research_requests"][0]["rule_id"]
        self.assertIn(top_id, txt)
        self.assertIn("What evidence is available to assess", txt)
        self.assertIn("likely authoritative source", txt.lower())

    def test_render_markdown_includes_critical_coverage_and_requests(self):
        md = render_markdown(self.empty)
        self.assertIn("Critical-rule coverage", md)
        self.assertIn("Critical coverage and research requests", md)
        self.assertIn("Research requests", md)
        self.assertIn(self.empty["research_requests"][0]["rule_id"], md)

    def test_render_no_requests_branch(self):
        result = dict(self.empty)
        result["research_requests"] = []
        result["coverage_gaps"] = []
        self.assertIn("Research requests: none", render_text(result))
        self.assertIn("No research requests", render_markdown(result))

    def test_portfolio_consumers_still_work_with_new_fields(self):
        summary = run_portfolio_red_flags([{"issuer_id": "A", "nav": 100.0, "facts": {}}, {"issuer_id": "B", "nav": 50.0, "facts": {}}])
        self.assertEqual(summary["issuer_count"], 2)
        self.assertEqual(summary["total_nav"], 150.0)
        for issuer in ("A", "B"):
            row = summary["per_issuer"][issuer]
            self.assertIn("critical_coverage", row["coverage"])
            self.assertIn("research_requests", row)


if __name__ == "__main__":
    unittest.main()
