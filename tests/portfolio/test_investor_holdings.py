"""Tests for investor holdings / recommended-weights HTML fragments.

Covers ``invest.portfolio.investor_holdings.render_holdings`` /
``render_weights`` (body-only fragments over the canonical report dict) and
the exact-metadata assembly block added in ``integrated.py``.  All fixtures
are synthetic dicts modelled on the canonical integrated report shape; no
cache files are opened.
"""

from __future__ import annotations

import unittest

from invest.portfolio.investor_holdings import render_holdings, render_weights


def _baseline_report() -> dict:
    return {
        "as_of": "2026-12-29T00:00:00Z",
        "base_currency": "EUR",
        "summary": {"nav": 100000.0},
        "security_assessments": [
            {
                "issuer_id": "ABEC",
                "ticker": "ABEC",
                "issuer_name": "Alphabet",
                "analysis_ticker": "GOOG",
                "as_of": "2026-12-23T00:00:00Z",
                "research_eligible": True,
                "listings": [
                    {"symbol": "ABEC", "market_value_base": 4000.0},
                    {"symbol": "ABEC", "market_value_base": 2000.0},
                ],
                "components": {
                    "economic_exposure": {
                        "state": "available",
                        "accepted_edges": 4,
                        "quantitative_edges": 2,
                        "qualitative_edges": 2,
                    }
                },
            },
            {
                "issuer_id": "XEON",
                "ticker": "XEON",
                "issuer_name": "XEON",
                "research_eligible": False,
                "listings": [{"symbol": "XEON", "market_value_base": 13000.0}],
            },
        ],
        "integrated": {
            "executive_summary": {
                "nav": 100000.0,
                "counterfactual_selection": "do_nothing",
                "counterfactual_status": "withheld_insufficient_research",
                "counterfactual_reason_code": "insufficient_company_specific_research",
            },
            "research": {
                "plan": {
                    "issuers": [
                        {
                            "issuer_id": "ABEC",
                            "planned_depth": "standard",
                            "target_depth": "standard",
                            "analysis_as_of": "2026-12-23",
                        }
                    ],
                    "non_eligible": [
                        {
                            "issuer_id": "XEON",
                            "ticker": "XEON",
                            "asset_class": "equity",
                            "reason": "not_research_eligible",
                            "nav_weight": 0.13,
                        }
                    ],
                },
                "execution": {
                    "issuers": [
                        {
                            "issuer_id": "ABEC",
                            "status": "cached",
                            "achieved_depth": "standard",
                            "research_depth": "standard",
                            "analysis_as_of": "2026-12-23",
                            "actual_cost_eur": 0.0,
                            "cost_basis": "cache_hit_no_spend",
                        }
                    ]
                },
            },
            "portfolio_sources": {"holdings": [{"symbol": "XEON", "asset_class": "equity"}]},
            "recommended_portfolio": {
                "current_weights": {"issuer:ABEC": 0.06, "issuer:XEON": 0.13},
                "target_weights": [
                    {
                        "asset_id": "issuer:ABEC",
                        "symbol": "ABEC",
                        "name": "Alphabet",
                        "current_weight": 0.06,
                        "target_weight": 0.06,
                    },
                    {
                        "asset_id": "issuer:XEON",
                        "symbol": "XEON",
                        "name": "XEON",
                        "current_weight": 0.13,
                        "target_weight": 0.13,
                    },
                ],
            },
            "recommendation": {
                "selection": "do_nothing",
                "status": "withheld_insufficient_research",
                "reason_code": "insufficient_company_specific_research",
                "reason": "active recommendation withheld: company-specific research is insufficient",
            },
        },
    }


class HoldingsRenderingTests(unittest.TestCase):
    def test_baseline_holdings_weight_value_date_depth_dependencies(self) -> None:
        html = render_holdings(_baseline_report())
        self.assertIn('class="holdings-table"', html)
        self.assertIn('primary-cell', html)
        self.assertIn('class="num"', html)
        # Issuer-level repeated listings are labelled, not silently duplicated.
        self.assertIn("2 listing lots aggregated (issuer total)", html)
        # Weight/value from aggregated listings over NAV.
        self.assertIn("6.00%", html)
        self.assertIn("6,000.00", html)
        # Accepted research as-of is the artifact date, distinct from portfolio as-of,
        # and the heading does not imply a wall-clock run time.
        self.assertIn("Accepted research as-of", html)
        self.assertNotIn("Last research (as of)", html)
        self.assertIn('data-sort="2026-12-23"', html)
        self.assertIn(">2026-12-23<", html)
        self.assertIn("not used as a research date", html)
        self.assertIn("not cumulative portfolio cost", html)
        # Actual depth distinguished from planned/target.
        self.assertIn("(achieved)", html)
        self.assertIn("planned: standard", html)
        # Dependencies definition surfaced with the split.
        self.assertIn("4 found", html)
        self.assertIn("2 quantitative", html)
        self.assertIn("2 qualitative", html)
        self.assertIn("not portfolio factor exposures", html)

    def test_non_company_holding_is_conscious(self) -> None:
        html = render_holdings(_baseline_report())
        self.assertIn("no company research", html)
        self.assertIn("not research eligible", html)
        self.assertIn("No company research", html)
        self.assertIn(">n/a<", html)

    def test_unknown_asset_class_is_not_guessed_equity(self) -> None:
        html = render_holdings(_baseline_report())
        # ABEC has no asset class in this fixture's canonical fields.
        self.assertIn("Asset class unknown in report", html)

    def test_no_research_date_is_unavailable_not_portfolio_date(self) -> None:
        report = _baseline_report()
        report["security_assessments"] = [
            {
                "issuer_id": "LDO",
                "ticker": "LDO",
                "issuer_name": "LDO",
                "research_eligible": True,
                "listings": [{"symbol": "LDO", "market_value_base": 1000.0}],
            }
        ]
        report["integrated"]["research"] = {"plan": {"issuers": [], "non_eligible": []}, "execution": {"issuers": []}}
        html = render_holdings(report)
        self.assertIn("Unavailable", html)
        # The portfolio date must not appear as a date cell sort key.
        self.assertNotIn('data-sort="2026-12-29"', html)

    def test_assembly_block_spend_zero_unknown_partial(self) -> None:
        report = _baseline_report()
        report["integrated"]["investor_holdings"] = {
            "schema": "investor_holdings_v1",
            "rows": [
                {
                    "issuer_id": "ZERO",
                    "ticker": "ZERO",
                    "name": "Zero Co",
                    "asset_class": "equity",
                    "research_eligible": True,
                    "value_base": 1000.0,
                    "weight_nav": 0.01,
                    "listings_count": 1,
                    "last_research_date": "2026-12-20",
                    "actual_depth": "quick",
                    "planned_depth": "quick",
                    "target_depth": "quick",
                    "dependencies": {"found": 0, "quantitative": 0, "qualitative": 0, "state": "available"},
                    "recorded_ai_spend_usd": 0.0,
                    "recorded_ai_spend_status": "real_zero",
                    "recorded_ai_spend_basis": "analysis_ai_usage.estimated_cost_usd",
                    "research_provenance": "accepted",
                },
                {
                    "issuer_id": "PART",
                    "ticker": "PART",
                    "name": "Partial Co",
                    "asset_class": "equity",
                    "research_eligible": True,
                    "value_base": 2000.0,
                    "weight_nav": 0.02,
                    "listings_count": 1,
                    "last_research_date": "2026-12-21",
                    "actual_depth": "deep",
                    "planned_depth": "deep",
                    "target_depth": "deep",
                    "dependencies": {"found": None, "quantitative": None, "qualitative": None, "state": "unknown"},
                    "recorded_ai_spend_usd": None,
                    "recorded_ai_spend_status": "partial",
                    "cost_basis": "estimated_fallback",
                    "research_provenance": "accepted",
                },
                {
                    "issuer_id": "SPEND",
                    "ticker": "SPEND",
                    "name": "Spend Co",
                    "asset_class": "equity",
                    "research_eligible": True,
                    "value_base": 3000.0,
                    "weight_nav": 0.03,
                    "listings_count": 1,
                    "last_research_date": "2026-12-22",
                    "actual_depth": "standard",
                    "planned_depth": "standard",
                    "target_depth": "standard",
                    "dependencies": {"found": 3, "quantitative": 1, "qualitative": 2, "state": "available"},
                    "recorded_ai_spend_usd": 0.028186,
                    "recorded_ai_spend_status": "recorded",
                    "recorded_ai_spend_basis": "analysis_ai_usage.estimated_cost_usd",
                    "research_provenance": "accepted",
                },
                {
                    "issuer_id": "ACT",
                    "ticker": "ACT",
                    "name": "Actual Co",
                    "asset_class": "equity",
                    "research_eligible": True,
                    "value_base": 5000.0,
                    "weight_nav": 0.05,
                    "listings_count": 1,
                    "last_research_date": "2026-12-22",
                    "actual_depth": "standard",
                    "planned_depth": "standard",
                    "target_depth": "standard",
                    "dependencies": {"found": 1, "quantitative": 1, "qualitative": 0, "state": "available"},
                    "recorded_ai_spend_usd": 0.5,
                    "recorded_ai_spend_status": "recorded",
                    "recorded_ai_spend_basis": "actual_cost_usd",
                    "recorded_ai_spend_kind": "actual",
                    "cost_basis": "actual_ai_settled",
                    "research_provenance": "accepted",
                },
                {
                    "issuer_id": "MISS",
                    "ticker": "MISS",
                    "name": "Missing Co",
                    "asset_class": "equity",
                    "research_eligible": True,
                    "value_base": 4000.0,
                    "weight_nav": 0.04,
                    "listings_count": 1,
                    "last_research_date": None,
                    "actual_depth": None,
                    "planned_depth": "standard",
                    "target_depth": "standard",
                    "dependencies": {"found": None, "quantitative": None, "qualitative": None, "state": "unknown"},
                    "recorded_ai_spend_usd": None,
                    "recorded_ai_spend_status": "unknown",
                },
            ],
        }
        html = render_holdings(report)
        self.assertIn("$0.00", html)
        self.assertIn("real zero (recorded estimate)", html)
        self.assertIn("$0.0282", html)
        self.assertIn('data-sort="0.028186"', html)
        # Artifact USD is a recorded estimate unless the basis is actual.
        self.assertIn("recorded estimate", html)
        self.assertIn("$0.5000", html)
        self.assertIn("actual basis", html)
        self.assertIn("partial — EUR estimate only", html)
        self.assertIn("unknown — not recorded in report", html)
        # Real zero sorts as 0, unknowns do not sort as zero.
        self.assertIn('data-sort="0.0"', html)

    def test_statements_only_actual_scope_and_real_zero_fallback(self) -> None:
        report = _baseline_report()
        report["security_assessments"] = [
            {
                "issuer_id": "STMT",
                "ticker": "STMT",
                "issuer_name": "Stmt Co",
                "research_eligible": True,
                "listings": [{"symbol": "STMT", "market_value_base": 1000.0}],
            }
        ]
        report["integrated"]["research"] = {
            "plan": {
                "issuers": [{"issuer_id": "STMT", "planned_depth": "standard", "target_depth": "standard"}],
                "non_eligible": [],
            },
            "execution": {
                "issuers": [
                    {
                        "issuer_id": "STMT",
                        "status": "cached_reused",
                        "acquisition_kind": "statements_only",
                        "achieved_depth": None,
                        "research_depth": None,
                        "analysis_as_of": "2026-12-20",
                        "actual_cost_eur": 0.0,
                        "cost_basis": "cache_hit_no_spend",
                    }
                ]
            },
        }
        html = render_holdings(report)
        self.assertIn("Statements only", html)
        self.assertIn("planned: standard", html)
        self.assertIn("$0.00", html)
        self.assertIn("statements only, no AI", html)

    def test_valuation_rows_supply_actual_depth_in_frozen_reports(self) -> None:
        report = _baseline_report()
        # Older frozen shape: assessments/execution lack achieved depth, but
        # canonical valuation rows carry it.
        report["integrated"]["research"]["execution"]["issuers"][0] = {
            "issuer_id": "ABEC",
            "status": "cached",
            "analysis_as_of": "2026-12-23",
        }
        report["integrated"]["valuation"] = {
            "rows": [{"issuer_id": "ABEC", "ticker": "ABEC", "target_depth": "standard", "achieved_depth": "standard"}]
        }
        html = render_holdings(report)
        self.assertIn("(achieved)", html)
        self.assertIn("target: standard", html)

    def test_failed_research_never_publishes_date_or_achieved_depth(self) -> None:
        # Reviewer probe shape: failed execution carries planned research_depth
        # and a cache-candidate date; neither may publish as achieved/as-of.
        report = _baseline_report()
        report["security_assessments"] = [
            {
                "issuer_id": "FAIL",
                "ticker": "FAIL",
                "issuer_name": "Fail Co",
                "research_eligible": True,
                "research_outcome": "failed",
                "status": "insufficient_evidence",
                "listings": [{"symbol": "FAIL", "market_value_base": 1000.0}],
            }
        ]
        report["integrated"]["research"] = {
            "plan": {
                "issuers": [
                    {
                        "issuer_id": "FAIL",
                        "planned_depth": "deep",
                        "target_depth": "deep",
                        "analysis_as_of": "2026-12-01",
                    }
                ],
                "non_eligible": [],
            },
            "execution": {
                "issuers": [
                    {
                        "issuer_id": "FAIL",
                        "status": "failed",
                        "research_depth": "deep",
                        "analysis_as_of": "2026-12-01",
                        "actual_cost_eur": 0.0,
                        "cost_basis": "pre_acquisition_no_spend",
                    }
                ]
            },
        }
        html = render_holdings(report)
        self.assertIn("No accepted research", html)
        self.assertIn("requested: deep", html)
        self.assertNotIn("(achieved)", html)
        self.assertNotIn('data-sort="2026-12-01"', html)
        self.assertIn("Unavailable", html)

    def test_failed_statements_only_is_not_completed_scope_or_zero(self) -> None:
        report = _baseline_report()
        report["security_assessments"] = [
            {
                "issuer_id": "STMT",
                "ticker": "STMT",
                "issuer_name": "Stmt Co",
                "research_eligible": True,
                "research_outcome": "failed",
                "status": "insufficient_evidence",
                "listings": [{"symbol": "STMT", "market_value_base": 1000.0}],
            }
        ]
        report["integrated"]["research"] = {
            "plan": {
                "issuers": [{"issuer_id": "STMT", "planned_depth": "standard", "target_depth": "standard"}],
                "non_eligible": [],
            },
            "execution": {
                "issuers": [
                    {
                        "issuer_id": "STMT",
                        "status": "failed",
                        "acquisition_kind": "statements_only",
                        "research_depth": "standard",
                        "analysis_as_of": "2026-12-19",
                        "actual_cost_eur": 0.0,
                        "cost_basis": "pre_acquisition_no_spend",
                    }
                ]
            },
        }
        html = render_holdings(report)
        self.assertIn("No accepted research", html)
        self.assertNotIn("Statements only", html)
        self.assertNotIn("statements only, no AI", html)
        self.assertNotIn('data-sort="2026-12-19"', html)

    def test_refresh_artifact_date_beats_old_cache_candidate_date(self) -> None:
        report = _baseline_report()
        # Assessment as_of is the new artifact date; execution carries the older
        # cache-diagnostics candidate date from the refresh acquisition.
        report["security_assessments"][0]["as_of"] = "2026-12-28T00:00:00Z"
        report["security_assessments"][0]["research_outcome"] = "diagnostic"
        report["integrated"]["research"]["execution"]["issuers"][0].update(
            {"status": "researched", "analysis_as_of": "2026-12-01", "research_depth": "standard"}
        )
        html = render_holdings(report)
        self.assertIn('data-sort="2026-12-28"', html)
        self.assertNotIn('data-sort="2026-12-01"', html)

    def test_blocked_candidate_date_never_published_frozen_shape(self) -> None:
        # Frozen rebuild shape: blocked_identity rows carry candidate dates in
        # execution/plan while the assessment has no artifact as-of.
        report = _baseline_report()
        report["security_assessments"] = [
            {
                "issuer_id": "MC",
                "ticker": "MC",
                "issuer_name": "MC",
                "research_eligible": True,
                "research_outcome": "excluded",
                "status": "insufficient_evidence",
                "listings": [{"symbol": "MC", "market_value_base": 1000.0}],
            }
        ]
        report["integrated"]["research"] = {
            "plan": {
                "issuers": [
                    {"issuer_id": "MC", "planned_depth": "cached", "target_depth": "standard", "analysis_as_of": "2026-12-23"}
                ],
                "non_eligible": [],
            },
            "execution": {
                "issuers": [
                    {
                        "issuer_id": "MC",
                        "status": "blocked_identity",
                        "analysis_as_of": "2026-12-23",
                        "actual_cost_eur": 0.0,
                        "cost_basis": "blocked_before_research_no_spend",
                    }
                ]
            },
        }
        html = render_holdings(report)
        self.assertNotIn('data-sort="2026-12-23"', html)
        self.assertIn("No accepted research", html)

    def test_inputs_are_escaped(self) -> None:
        report = _baseline_report()
        report["security_assessments"][0]["issuer_name"] = "<script>alert(1)</script>"
        report["security_assessments"][0]["ticker"] = 'A"B'
        html = render_holdings(report)
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;script&gt;", html)
        self.assertNotIn('data-sort="alphabet a"b"', html)

    def test_body_only_and_sortable_headers(self) -> None:
        html = render_holdings(_baseline_report())
        self.assertNotIn("<!DOCTYPE", html)
        self.assertNotIn("<html", html)
        self.assertNotIn("<body", html)
        self.assertIn('class="sortable"', html)
        self.assertIn('class="sort-btn"', html)
        self.assertIn("data-sort=", html)

    def test_empty_report(self) -> None:
        html = render_holdings({})
        self.assertIn("No holdings are available", html)
        self.assertNotIn("holdings-table", html)


class WeightsRenderingTests(unittest.TestCase):
    def test_withheld_baseline_proposed_equals_current(self) -> None:
        html = render_weights(_baseline_report())
        self.assertIn('class="weights-table"', html)
        self.assertIn("Withheld — no active change proposed", html)
        self.assertIn("do_nothing", html)
        self.assertIn("withheld_insufficient_research", html)
        self.assertIn("13.00%", html)
        self.assertIn("0.00 pp", html)
        self.assertIn("percentage points", html)
        self.assertIn("not a 1% relative increase", html)
        self.assertIn("current retained", html)
        # No equal-weight (1/2 = 50.00% here) invention.
        self.assertNotIn("50.00%", html)

    def test_actionable_signed_pp_change(self) -> None:
        report = _baseline_report()
        report["integrated"]["recommendation"] = {
            "selection": "lower_turnover",
            "status": "recommended",
            "reason_code": "active_improvement_selected",
            "reason": "lower_turnover yields the largest eligible improvement",
        }
        report["integrated"]["recommended_portfolio"]["target_weights"] = [
            {
                "asset_id": "issuer:ABEC",
                "symbol": "ABEC",
                "name": "Alphabet",
                "current_weight": 0.06,
                "target_weight": 0.0725,
            },
            {
                "asset_id": "issuer:XEON",
                "symbol": "XEON",
                "name": "XEON",
                "current_weight": 0.13,
                "target_weight": 0.105,
            },
        ]
        html = render_weights(report)
        self.assertIn("Selected rebalance", html)
        self.assertIn("lower turnover", html)
        self.assertIn("7.25%", html)
        self.assertIn("+1.25 pp", html)
        self.assertIn("-2.50 pp", html)
        self.assertIn('data-sort="1.25"', html)
        self.assertIn("rebalance target", html)

    def test_actionable_selected_status_variant(self) -> None:
        report = _baseline_report()
        report["integrated"]["recommendation"] = {
            "selection": "cash_only",
            "status": "selected",
            "reason_code": "active_improvement_selected",
            "reason": "selected alternative",
        }
        html = render_weights(report)
        self.assertIn("Selected rebalance", html)

    def test_withheld_without_target_vector_retains_current(self) -> None:
        report = _baseline_report()
        report["integrated"]["recommended_portfolio"] = {
            "current_weights": {"issuer:ABEC": 0.06},
            "target_weights": [],
        }
        report["integrated"]["recommendation"] = {
            "selection": "do_nothing",
            "status": "feasible_do_nothing",
            "reason_code": "current_portfolio_preferable",
            "reason": "current portfolio is preferable",
        }
        html = render_weights(report)
        self.assertIn("Withheld", html)
        self.assertIn("6.00%", html)
        self.assertIn("0.00 pp", html)

    def test_actionable_without_target_is_unavailable_not_invented(self) -> None:
        report = _baseline_report()
        report["integrated"]["recommended_portfolio"] = {
            "current_weights": {"issuer:ABEC": 0.06},
            "target_weights": [],
        }
        report["integrated"]["recommendation"] = {
            "selection": "apply",
            "status": "recommended",
            "reason_code": "active_improvement_selected",
            "reason": "active",
        }
        report["integrated"]["risk_decision_audit"] = {
            "per_security": [{"asset_id": "issuer:ABEC", "implementable_target_weight_nav": 0.06}],
        }
        html = render_weights(report)
        self.assertIn("No proposed weights available", html)
        self.assertIn("Unavailable", html)
        self.assertIn("no rebalance target recorded", html)
        self.assertNotIn("0.00 pp", html)
        self.assertNotIn("50.00%", html)

    def test_weights_body_only_and_empty(self) -> None:
        html = render_weights(_baseline_report())
        self.assertNotIn("<!DOCTYPE", html)
        self.assertNotIn("<html", html)
        empty = render_weights({})
        self.assertIn("No weight recommendation is available", empty)

    def test_weights_escape_reason(self) -> None:
        report = _baseline_report()
        report["integrated"]["recommendation"]["reason"] = "<img src=x onerror=alert(1)>"
        html = render_weights(report)
        self.assertNotIn("<img src=x", html)
        self.assertIn("&lt;img", html)


class AssemblyBlockTests(unittest.TestCase):
    def test_investor_holdings_block_exact_metrics(self) -> None:
        try:
            from invest.portfolio.integrated import _investor_holdings_block
        except ModuleNotFoundError as exc:  # sibling investor_visuals not yet landed in-tree
            self.skipTest(f"integrated import unavailable in this tree: {exc}")
        assessments = [
            {
                "issuer_id": "ABEC",
                "ticker": "ABEC",
                "issuer_name": "Alphabet",
                "analysis_ticker": "GOOG",
                "as_of": "2026-12-23T00:00:00Z",
                "research_eligible": True,
                "achieved_depth": "standard",
                "listings": [{"symbol": "ABEC", "market_value_base": 6000.0}],
                "components": {
                    "economic_exposure": {
                        "state": "available",
                        "accepted_edges": 4,
                        "quantitative_edges": 2,
                        "qualitative_edges": 2,
                    }
                },
            },
            {
                "issuer_id": "STMT",
                "ticker": "STMT",
                "issuer_name": "Stmt Co",
                "research_eligible": True,
                "listings": [{"symbol": "STMT", "market_value_base": 1000.0}],
            },
            {
                "issuer_id": "PART",
                "ticker": "PART",
                "issuer_name": "Partial Co",
                "research_eligible": True,
                "listings": [{"symbol": "PART", "market_value_base": 500.0}],
            },
        ]
        plan = {
            "issuers": [
                {"issuer_id": "ABEC", "planned_depth": "standard", "target_depth": "standard", "analysis_as_of": "2026-12-23"},
                {"issuer_id": "STMT", "planned_depth": "standard", "target_depth": "standard"},
                {"issuer_id": "PART", "planned_depth": "deep", "target_depth": "deep"},
            ],
            "non_eligible": [],
        }
        execution = {
            "issuers": [
                {
                    "issuer_id": "ABEC",
                    "status": "cached",
                    "achieved_depth": "standard",
                    "research_depth": "standard",
                    "analysis_as_of": "2026-12-23",
                    "actual_cost_eur": 0.0,
                    "cost_basis": "cache_hit_no_spend",
                },
                {
                    "issuer_id": "STMT",
                    "status": "cached_reused",
                    "achieved_depth": None,
                    "research_depth": None,
                    "acquisition_kind": "statements_only",
                    "analysis_as_of": "2026-12-20",
                    "actual_cost_eur": 0.0,
                    "cost_basis": "cache_hit_no_spend",
                },
                {
                    "issuer_id": "PART",
                    "status": "researched",
                    "achieved_depth": "deep",
                    "research_depth": "deep",
                    "analysis_as_of": "2026-12-24",
                    "actual_cost_eur": 0.09,
                    "cost_basis": "estimated_fallback",
                    "spend_type": "estimated_fallback",
                },
            ],
            "analyses": {
                "ABEC": {
                    "as_of": "2026-12-23T00:00:00Z",
                    "research_depth": "standard",
                    "ai_usage": {"calls": 9, "estimated_cost_usd": 0.028186, "estimated_cost_eur": 0.026},
                    "dependency_summary": {
                        "accepted_edges": 5,
                        "quantitative_edges": 3,
                        "qualitative_edges": 2,
                        "compiled_active_quantitative_dependencies": 2,
                    },
                },
                "STMT": {"as_of": "2026-12-20T00:00:00Z", "mode": "statements_only"},
                "PART": {"as_of": "2026-12-24T00:00:00Z", "research_depth": "deep"},
            },
            "outcomes": {},
        }
        block = _investor_holdings_block(
            assessments,
            plan,
            execution,
            {"holdings": [{"symbol": "ABEC", "asset_class": "equity"}]},
            {"per_security": []},
            100000.0,
        )
        rows = {row["issuer_id"]: row for row in block["rows"]}
        self.assertEqual(rows["ABEC"]["last_research_date"], "2026-12-23")
        self.assertEqual(rows["ABEC"]["actual_depth"], "standard")
        self.assertEqual(rows["ABEC"]["planned_depth"], "standard")
        self.assertEqual(rows["ABEC"]["dependencies"], {"found": 5, "quantitative": 3, "qualitative": 2, "state": "available"})
        self.assertAlmostEqual(rows["ABEC"]["recorded_ai_spend_usd"], 0.028186)
        self.assertEqual(rows["ABEC"]["recorded_ai_spend_status"], "recorded")
        # Artifact ai_usage USD is a recorded estimate, not cumulative/actual.
        self.assertEqual(rows["ABEC"]["recorded_ai_spend_kind"], "estimate")
        self.assertEqual(rows["ABEC"]["research_provenance"], "accepted")
        self.assertEqual(rows["ABEC"]["asset_class"], "equity")
        self.assertEqual(rows["STMT"]["recorded_ai_spend_usd"], 0.0)
        self.assertEqual(rows["STMT"]["recorded_ai_spend_status"], "real_zero")
        self.assertEqual(rows["STMT"]["research_provenance"], "accepted")
        self.assertEqual(rows["STMT"]["last_research_date"], "2026-12-20")
        self.assertIsNone(rows["PART"]["recorded_ai_spend_usd"])
        self.assertEqual(rows["PART"]["recorded_ai_spend_status"], "partial")
        self.assertEqual(rows["PART"]["actual_depth"], "deep")
        self.assertEqual(rows["PART"]["research_provenance"], "accepted")

    def test_block_gating_failed_refresh_and_blocked_candidates(self) -> None:
        try:
            from invest.portfolio.integrated import _investor_holdings_block
        except ModuleNotFoundError as exc:
            self.skipTest(f"integrated import unavailable in this tree: {exc}")
        assessments = [
            {
                "issuer_id": "FAIL",
                "ticker": "FAIL",
                "issuer_name": "Fail Co",
                "research_eligible": True,
                "research_outcome": "failed",
                "status": "insufficient_evidence",
                "listings": [{"symbol": "FAIL", "market_value_base": 1000.0}],
            },
            {
                "issuer_id": "REFRESH",
                "ticker": "REFRESH",
                "issuer_name": "Refresh Co",
                "analysis_ticker": "REFRESH",
                "as_of": "2026-12-28T00:00:00Z",
                "research_eligible": True,
                "research_outcome": "diagnostic",
                "listings": [{"symbol": "REFRESH", "market_value_base": 2000.0}],
            },
            {
                "issuer_id": "MC",
                "ticker": "MC",
                "issuer_name": "MC",
                "research_eligible": True,
                "research_outcome": "excluded",
                "status": "insufficient_evidence",
                "listings": [{"symbol": "MC", "market_value_base": 3000.0}],
            },
        ]
        plan = {
            "issuers": [
                {"issuer_id": "FAIL", "planned_depth": "deep", "target_depth": "deep", "analysis_as_of": "2026-12-01"},
                {"issuer_id": "REFRESH", "planned_depth": "standard", "target_depth": "standard", "analysis_as_of": "2026-12-01"},
                {"issuer_id": "MC", "planned_depth": "cached", "target_depth": "standard", "analysis_as_of": "2026-12-23"},
            ],
            "non_eligible": [],
        }
        execution = {
            "issuers": [
                {
                    "issuer_id": "FAIL",
                    "status": "failed",
                    "research_depth": "deep",
                    "analysis_as_of": "2026-12-01",
                    "acquisition_kind": "statements_only",
                    "actual_cost_eur": 0.0,
                    "cost_basis": "pre_acquisition_no_spend",
                },
                {
                    "issuer_id": "REFRESH",
                    "status": "researched",
                    "achieved_depth": "standard",
                    "research_depth": "standard",
                    "analysis_as_of": "2026-12-01",
                    "actual_cost_eur": 0.04,
                    "cost_basis": "actual_ai_settled",
                },
                {
                    "issuer_id": "MC",
                    "status": "blocked_identity",
                    "analysis_as_of": "2026-12-23",
                    "actual_cost_eur": 0.0,
                    "cost_basis": "blocked_before_research_no_spend",
                },
            ],
            "analyses": {
                # Stale/rejected artifact must not leak through a failed row.
                "FAIL": {
                    "as_of": "2026-12-01T00:00:00Z",
                    "research_depth": "deep",
                    "mode": "statements_only",
                    "ai_usage": {"estimated_cost_usd": 9.99},
                },
                "REFRESH": {
                    "as_of": "2026-12-28T00:00:00Z",
                    "research_depth": "standard",
                    "ai_usage": {"estimated_cost_usd": 0.05},
                    "dependency_summary": {"accepted_edges": 2, "quantitative_edges": 1, "qualitative_edges": 1},
                },
            },
            "outcomes": {},
        }
        block = _investor_holdings_block(assessments, plan, execution, {"holdings": []}, {"per_security": []}, 100000.0)
        rows = {row["issuer_id"]: row for row in block["rows"]}
        # Failed: candidate date, requested-as-achieved depth, statements scope
        # and artifact USD are all suppressed; requested depth is kept separate.
        self.assertIsNone(rows["FAIL"]["last_research_date"])
        self.assertIsNone(rows["FAIL"]["actual_depth"])
        self.assertEqual(rows["FAIL"]["requested_depth"], "deep")
        self.assertEqual(rows["FAIL"]["research_provenance"], "failed")
        self.assertIsNone(rows["FAIL"]["acquisition_kind"])
        self.assertIsNone(rows["FAIL"]["recorded_ai_spend_usd"])
        self.assertEqual(rows["FAIL"]["recorded_ai_spend_status"], "unknown")
        self.assertEqual(rows["FAIL"]["dependencies"]["state"], "unknown")
        # Refresh: the new accepted artifact date wins over old cache diagnostics.
        self.assertEqual(rows["REFRESH"]["last_research_date"], "2026-12-28")
        self.assertEqual(rows["REFRESH"]["actual_depth"], "standard")
        self.assertEqual(rows["REFRESH"]["research_provenance"], "accepted")
        self.assertAlmostEqual(rows["REFRESH"]["recorded_ai_spend_usd"], 0.05)
        self.assertEqual(rows["REFRESH"]["recorded_ai_spend_kind"], "estimate")
        # Blocked (frozen shape): candidate date never publishes.
        self.assertIsNone(rows["MC"]["last_research_date"])
        self.assertEqual(rows["MC"]["research_provenance"], "failed")


if __name__ == "__main__":
    unittest.main()
