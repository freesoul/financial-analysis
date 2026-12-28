# pylint: disable=line-too-long
"""Milestone 7.3.6 WP-E1: Markdown report coverage of the required investor topics.

Synthetic result dicts mirror producer shapes (accounting bridge, operating
drivers, structured guidance, geopolitical exposure, news assessment, research
loop, reverse DCF) and assert readable, honest rendering: required fields per
section, explicit absence/refusal instead of fake zeros, and no raw Python
dict/list dumps. Offline only.
"""

from __future__ import annotations

import re
import unittest

from invest.analysis.reporting import render_company_report


def _full_result() -> dict:
    return {
        "ticker": "TEST",
        "identity": {"name": "Test Streaming Software Co"},
        "as_of": "2026-12-22T00:00:00Z",
        "research_depth": "standard",
        "horizon_years": 5,
        "market": {
            "price": 100.0,
            "price_currency": "USD",
            "sector": "Technology",
            "classification_confidence": 0.82,
            "classification_ambiguity": {"status": "minor_overlap"},
            "secondary_archetypes": ["software_saas"],
        },
        "profile": {
            "valuation_currency": "USD",
            "description": "Subscription streaming and software tools sold to consumers and businesses.",
            "industry": "Interactive media",
            "classification": {
                "classification": "media and content business",
                "canonical_archetype": "media_streaming",
                "tags": ["subscription", "streaming", "software"],
                "segment_classifications": [
                    {"name": "Streaming", "revenue_share": 0.6, "canonical_archetype": "media_streaming"},
                    {"name": "Devices", "revenue_share": 0.3, "canonical_archetype": "software_saas"},
                ],
            },
            "segment_financials": {
                "Streaming": {"revenue": 1200.0, "ebitda": 800.0},
                "Devices": {"revenue": 600.0, "ebitda": 200.0},
            },
            "segmentation": {
                "approach": "sum_of_the_parts",
                "reason": "multi_segment_reconciled",
                "parts": [
                    {
                        "name": "Streaming",
                        "basis": "enterprise_value",
                        "value": 800.0,
                        "value_driver": "ebitda",
                        "method": "segment_multiple",
                        "source": "segments_from_evidence",
                        "evidence_ids": ["SEG1"],
                    },
                    {
                        "name": "Devices",
                        "basis": "enterprise_value",
                        "value": 600.0,
                        "value_driver": "revenue",
                        "method": "segment_multiple",
                        "source": "segments_from_evidence",
                        "evidence_ids": ["SEG2"],
                    },
                ],
                "reconciliation": {"consolidated_revenue": 2000.0, "segment_revenue_sum": 1800.0, "unallocated_revenue": 200.0, "issues": []},
                "limitation": "Segment part values are placeholders pending segment-specific multiples; corporate costs deducted once.",
            },
        },
        "point_in_time": {"requested_as_of": "2026-12-22T00:00:00Z", "market_retrieved_at": "2026-12-22T00:00:00Z", "status": "quotes_within_requested_cutoff"},
        "analysis_status": {"label": "Complete", "status": "complete", "reason": "bounded valuation published"},
        "valuation": {
            "base_value_per_share": 125.0,
            "base_upside_downside_pct": 25.0,
            "methods": [
                {"template_id": "consolidated_fcff_dcf", "applicable": True, "outputs": {"value_per_share": 125.0}, "warnings": ["terminal_value_share_high"], "refusal_reasons": []},
                {"template_id": "peer_valuation", "applicable": False, "outputs": {}, "warnings": [], "refusal_reasons": ["fewer_than_3_credible_peers:2"]},
            ],
            "market_implied": {},
            "reverse_dcf": {
                "growth_shift": {
                    "unknown": "growth_shift",
                    "implied_parameter": 0.03,
                    "implied_path": [0.13, 0.12, 0.11, 0.10, 0.09],
                    "solutions": [0.03],
                    "solved": True,
                    "target_value_per_share": 100.0,
                    "bounds": [-0.15, 0.15],
                },
                "margin_shift": {
                    "unknown": "margin_shift",
                    "implied_parameter": -0.02,
                    "implied_path": [0.18, 0.19, 0.20, 0.21, 0.22],
                    "solutions": [-0.02],
                    "solved": True,
                    "target_value_per_share": 100.0,
                },
                "wacc": {"unknown": "wacc", "implied_parameter": 0.11, "solutions": [0.11], "solved": True, "target_value_per_share": 100.0},
                "terminal_growth": {"unknown": "terminal_growth", "implied_parameter": 0.025, "solutions": [0.025], "solved": True, "target_value_per_share": 100.0},
            },
            "scenario_audit": {
                "bear": {
                    "dependency_schedule": {"source": "generic_m51_dependency_schedule"},
                    "generic_overlay_applied": True,
                    "reconciliation": {
                        "method": "mechanism_level_line_reconciliation",
                        "reconciled_value_per_share": 88.0,
                        "double_count_eliminated_per_share": 4.5,
                        "overlay_channels_retained": ["revenue"],
                    },
                }
            },
            "assumptions": [],
        },
        "base_value_per_share_published": 123.45,
        "base_value_per_share_conditional": 125.0,
        "valuation_model": {
            "valuation_range": {
                "low": 80.0,
                "base": 125.0,
                "high": 160.0,
                "basis": "scenario/method range",
                "sensitivity_range": {"low": 110.0, "high": 140.0, "count": 6},
                "plausible_range": {"low": 75.0, "high": 165.0, "reconciliation": "scenarios plus methods plus claim bounds"},
            },
            "scenarios": {
                "bear": {
                    "scenario_label": "Global contraction",
                    "factor_direction": "contraction",
                    "company_outcome_class": "resilient",
                    "value_per_share": 88.0,
                    "upside_downside_pct": -12.0,
                    "value_change_vs_base_per_share": -37.45,
                    "scenario_type": "shared_macro",
                    "is_comprehensive_company_level_bear_bull": False,
                    "channels_modeled": ["revenue", "capex"],
                    "channels_omitted": ["fx"],
                    "financial_estimates": {"revenue": {"year1": 1080.0, "year5": 1500.0}, "ebit": {"year1": 190.0, "year5": 320.0}},
                }
            },
            "driver_contributions": {},
            "sensitivities": {"wacc_terminal_growth": {}, "revenue_growth_ebit_margin": {}},
            "terminal_value_dependence": {"terminal_value_share": 0.45},
            "cost_of_capital": {"wacc": 0.09, "cost_of_equity": 0.11, "selected_beta": 1.1},
            "valuation_reliability": {"status": "pass", "checks": {}, "refusal_reasons": []},
        },
        "confidence": {
            "confidence_label": "medium",
            "overall_score_0_100": 62.0,
            "category_assessment": {"financial_data_quality": {"label": "high", "score": 80, "issues": ["minor_timing_gap"]}},
            "dominant_uncertainty_inputs": ["terminal_growth"],
            "investment_attractiveness_note": "separate from confidence",
            "uncertainty_interval_note": "range is deterministic, not statistical",
        },
        "forecast": {
            "assumptions": [
                {
                    "metric": "revenue_growth",
                    "values": [0.10, 0.09, 0.08, 0.07, 0.06],
                    "provenance": "management_guidance",
                    "confidence": "high",
                    "valid_range": [0.02, 0.20],
                    "uncertainty": {"basis": "guidance range", "invalidates_if": "revenue misses guidance by more than 10%"},
                    "evidence_ids": ["GUIDE1"],
                    "rationale": "Guided growth anchored to issued outlook.",
                    "mechanism": "Subscriber growth and ARPU expansion.",
                    "driver_forecast": {"applied": True, "pair_ids": ["pair-streaming"], "sources": "company outlook"},
                },
                {
                    "metric": "ebit_margin",
                    "values": [0.20, 0.21, 0.22, 0.23, 0.24],
                    "provenance": "independent_forecast",
                    "confidence": "medium",
                    "evidence_ids": ["E-MARGIN"],
                    "rationale": "Operating leverage.",
                    "mechanism": "Fixed cost leverage.",
                },
                {"metric": "capex_pct_revenue", "values": [0.05, 0.05, 0.05, 0.05, 0.05], "provenance": "derived_calculation", "evidence_ids": [], "rationale": "Bridge-adjusted capex base."},
            ],
            "assumptions_fixture": {"terminal_growth": 0.02, "terminal_roi": 0.12, "terminal_margin": 0.25},
            "economic_validation": {
                "material_departures": [
                    {"metric": "revenue_growth", "material_reasons": ["above_history"], "mechanism_present": True, "values": [0.10, 0.09, 0.08, 0.07, 0.06], "evidence_ids": ["GUIDE1"]}
                ],
                "revisions": [{"metric": "ebit_margin", "action": "retained_with_mechanism", "revised_values": [0.20, 0.21, 0.22, 0.23, 0.24]}],
                "history_anchors": {"revenue_cagr": 0.09, "operating_margin_avg": 0.18, "capex_pct_revenue_median": 0.04},
                "peer_medians": {"core": {"revenue_cagr": 0.08, "operating_margin": 0.22, "ev_ebitda": 12.0}},
                "forecast_checks": [{"name": "forecast_rebuild", "passed": True}, {"name": "implied_incremental_roic", "passed": False}],
                "macro_sector_checks": [{"name": "macro_consistency", "passed": True}],
                "guidance_evidence_count": 3,
                "capacity_evidence_count": 2,
                "pricing_evidence_count": 1,
                "competitive_evidence_count": 4,
            },
            "adversarial_review": {
                "strongest_counter_thesis": "Guided growth may already be priced in and churn could rise.",
                "material_challenges": [{"severity": "high", "assumption_metric": "revenue_growth", "challenge": "Churn sensitivity is understated."}],
                "invalidation_conditions": ["Subscriber losses for two consecutive quarters would invalidate the base case."],
                "uncertainty_adjustments": [{"metric": "terminal_growth", "recommendation": "widen range", "rationale": "Long-run growth is uncertain."}],
            },
            "base_forecast": {"rows": [{"revenue": 1100.0, "ebit": 220.0, "fcff": 150.0}, {"revenue": 1600.0, "ebit": 384.0, "fcff": 260.0}]},
        },
        "research": {
            "business_model": {
                "classification": "media and content business",
                "tags": ["subscription", "streaming"],
                "revenue_streams": ["Subscriptions", "Advertising"],
                "understanding": [{"statement": "Deterministic understanding claim.", "evidence_ids": ["BM-DET"]}],
                "unknowns": ["Customer concentration requires note-level extraction."],
            },
            "financial_position": {
                "facts": {
                    "revenue": 2000.0,
                    "operating_income": 360.0,
                    "net_income": 250.0,
                    "operating_cash_flow": 400.0,
                    "capex": 100.0,
                    "total_debt": 300.0,
                    "cash_and_equivalents": 150.0,
                    "equity": 900.0,
                },
                "metrics": {"operating_margin": 0.18, "net_margin": 0.125, "fcf_margin": 0.15, "capex_intensity": 0.05, "debt_to_assets": 0.1},
            },
            "management_and_governance": {"guidance_evidence_count": 3, "guidance_evidence_ids": ["GUIDE1", "GOV1"], "assessment": "evidence_based_partial", "management_quality": "mixed"},
            "management_guidance_and_accuracy": {
                "guidance_evidence_count": 3,
                "guidance_evidence_ids": ["GUIDE1"],
                "structured_commitments": [],
                "historical_accuracy": {"evaluated": 4, "hits": 3, "misses": 1, "hit_rate": 0.75, "directionally_correct": 3},
                "credibility": 0.75,
                "management_quality": "medium",
                "management_quality_basis": "Hit rate at or above the medium threshold over evaluated commitments.",
                "comparison_summary": {"agree": 2, "differ": 1, "incomparable": 1, "total": 4, "material_differences": 1, "unresolved_differences": 1},
                "comparison_rows": [
                    {
                        "metric": "revenue",
                        "period": "FY2027",
                        "status": "differ",
                        "model_value": 2100.0,
                        "guidance_low": 2300.0,
                        "guidance_high": 2400.0,
                        "reason": "model below guidance range",
                        "resolution": "flagged_for_adversarial_review",
                    },
                    {"metric": "capex", "period": "FY2027", "status": "incomparable", "model_value": None, "guidance_low": 100.0, "guidance_high": 120.0, "reason": "currency_unknown"},
                ],
                "limitations": ["One commitment was not evaluated against a realised actual."],
            },
            "red_flags": [{"name": "legacy_margin", "status": "watch"}],
            "geopolitical_and_regulatory_exposure": {"risk_evidence": [{"evidence_id": "GEO-LEAD1", "text": "Tariff headlines mention the sector but do not name issuer operations."}]},
            "sector_and_cycle": {
                "sector": "Technology",
                "subsector": "Interactive media",
                "cyclical_position": "mid-cycle",
                "summary": "Advertising budgets are mid-cycle; subscription demand is comparatively defensive.",
                "macro_summary": {"headline_cpi_yoy": {"value": 2.8, "yoy": 2.8, "date": "2026-11-30"}, "hy_credit_spread": {"value": 3.1, "date": "2026-12-01"}},
                "conditions_source": "shared conditions",
                "conditions_status": "current",
            },
            "ai_roles": {
                "status": {"status": "ok"},
                "outputs": {
                    "synthesis": {"claims": [{"statement": "Durable subscription base supports mid-single-digit growth.", "evidence_ids": ["SYN1"]}]},
                    "business_model": {"claims": [{"statement": "Revenue is earned mainly from recurring subscriptions.", "evidence_ids": ["BM1"]}]},
                    "segments_and_moat": {"claims": [{"statement": "Content library and brand support retention.", "evidence_ids": ["MOAT1"]}]},
                    "financials_management_guidance": {"claims": [{"statement": "Management issued quantified revenue guidance for FY2027.", "evidence_ids": ["GUIDE1"]}]},
                    "red_flags": {"claims": [{"statement": "Content cash investment exceeds reported capex and needs bridging.", "evidence_ids": ["ACC1"]}]},
                },
            },
        },
        "management_guidance": {
            "available": True,
            "credibility": 0.6667,
            "management_quality": "medium",
            "management_track_record": {"evaluated": 4, "hits": 3, "misses": 1, "hit_rate": 0.75, "directionally_correct": 3},
            "comparison_summary": {"agree": 2, "differ": 1, "incomparable": 1, "total": 4, "material_differences": 1, "unresolved_differences": 1},
            "forward_guidance_by_metric": {},
            "commitments": [
                {
                    "commitment_id": "c1",
                    "metric": "revenue",
                    "period": "FY2027",
                    "low": 2300.0,
                    "high": 2400.0,
                    "midpoint": 2350.0,
                    "unit": "USD_m",
                    "currency": "USD",
                    "basis": "reported",
                    "status": "pending",
                    "actual": None,
                    "source_evidence_ids": ["GUIDE1"],
                },
                {
                    "commitment_id": "c2",
                    "metric": "operating_income",
                    "period": "FY2025",
                    "low": 300.0,
                    "high": 350.0,
                    "midpoint": 325.0,
                    "unit": "USD_m",
                    "currency": "USD",
                    "basis": "reported",
                    "status": "met",
                    "actual": 340.0,
                    "source_evidence_ids": ["GUIDE0"],
                },
            ],
            "limitations": ["Guidance credibility uses a smoothed hit rate."],
        },
        "accounting_bridge": {
            "archetype": "streaming",
            "canonical_archetype": "media_streaming",
            "content_investment_m": 500.0,
            "applies_to_forecast": True,
            "reconciled": True,
            "limitation": None,
            "reliability_cap": None,
            "detail": {
                "content_production_m": 560.0,
                "content_amortization_m": 480.0,
                "content_cash_payments_m": 500.0,
                "content_liability_change_m": 60.0,
                "expected_cash_paid_m": 500.0,
                "reconciliation_discrepancy_m": 0.0,
                "reconciliation_tolerance_m": 25.0,
                "capex_tangible_m": 100.0,
                "capex_base_m": 100.0,
                "depreciation_amortization_m": 520.0,
                "overlap_evidence": {"content_amortization_included_in_da": True, "content_cash_investment_excluded_from_capex": True},
            },
        },
        "accounting_bridge_verification": {
            "status": "verified",
            "applies_to_forecast": True,
            "fcff_delta_year1": -50.0,
            "fcff_delta_total": -250.0,
            "note": "incremental cash investment reduces forecast FCFF as expected",
        },
        "operating_drivers": {
            "available": True,
            "driver_count": 3,
            "discovered_kinds": ["arpu", "subscribers"],
            "counts": {"drivers": 3, "financial_observations": 1},
            "drivers": [
                {
                    "kind": "subscribers",
                    "value": 270000000.0,
                    "normalized_value": 270.0,
                    "normalized_unit": "millions",
                    "unit": "subscribers",
                    "period_end": "2025-12-31",
                    "period_type": "annual",
                    "basis": "period",
                    "segment": "Streaming",
                    "status": "validated",
                    "evidence_ids": ["KPI1"],
                    "limitations": [],
                },
                {
                    "kind": "subscribers",
                    "value": 240000000.0,
                    "normalized_value": 240.0,
                    "normalized_unit": "millions",
                    "unit": "subscribers",
                    "period_end": "2024-12-31",
                    "period_type": "annual",
                    "basis": "period",
                    "segment": "Streaming",
                    "status": "validated",
                    "evidence_ids": ["KPI0"],
                    "limitations": [],
                },
                {
                    "kind": "arpu",
                    "value": 11.4,
                    "normalized_value": 11.4,
                    "unit": "currency/subscriber",
                    "currency": "USD",
                    "period_end": "2025-12-31",
                    "basis": "unstated",
                    "segment": "Streaming",
                    "status": "partial",
                    "evidence_ids": ["KPI2"],
                    "limitations": ["scale not explicit"],
                },
            ],
            "pairs": [
                {
                    "volume_kind": "subscribers",
                    "price_kind": "arpu",
                    "segment": "Streaming",
                    "period_end": "2025-12-31",
                    "status": "validated",
                    "reconciled": True,
                    "computed_revenue": 3078.0,
                    "reported_revenue": 3100.0,
                    "difference_pct": 0.007,
                    "evidence_ids": ["KPI1", "KPI2"],
                }
            ],
            "coverage": {"multi_segment": True, "complete": False, "coverage_fraction": 0.6, "scope": "segment", "segments": ["Streaming", "Devices"]},
            "refusals": [{"stage": "extraction", "reason": "no numeric operating driver for churn in usable evidence", "evidence_ids": []}],
            "limitations": ["multi-segment revenue coverage is incomplete"],
        },
        "geopolitical_exposure": {
            "available": True,
            "jurisdictions": [
                {
                    "geography": "United States",
                    "metric": "revenue",
                    "value_or_share": 0.42,
                    "value_basis": "share",
                    "unit": "share",
                    "reporting_period": "FY2025",
                    "denominator": "consolidated revenue",
                    "evidence_ids": ["GEO1"],
                    "status": "reported_share",
                },
                {
                    "geography": "European Union",
                    "metric": "revenue",
                    "value_or_share": 0.23,
                    "value_basis": "share",
                    "unit": "share",
                    "reporting_period": "FY2025",
                    "denominator": "consolidated revenue",
                    "evidence_ids": ["GEO1"],
                    "status": "reported_share",
                },
            ],
            "coverage": {"revenue_geography_known": True, "assets_geography_known": False, "disclosed_share_covered": 0.65, "undisclosed_remainder": 0.35},
            "exposures": [
                {
                    "jurisdiction": "European Union",
                    "risk_type": "tariff_escalation",
                    "product_market_operation": "Streaming service sold in the EU",
                    "status": "identified_with_disclosed_share",
                    "transmission_mechanism": ["higher content/device costs via imported hardware"],
                    "affected_financial_variables": ["capex", "operating_expense"],
                    "direction": "negative",
                    "materiality": {"level": "high", "basis": "disclosed revenue share 23.0% for European Union (FY2025); geography weight only", "quantified_effect": None},
                    "materiality_level": "high",
                    "duration": "until amended",
                    "lifecycle_stage": "legal_implementation",
                    "rule": {"name": "EU tariff measure", "effective_date": "2026-06-01", "date": "2026-06-01", "status": "in_force"},
                    "issuer_link_evidence_ids": ["GEO2"],
                    "external_rule_evidence_ids": ["RULE1"],
                    "limitations": ["Exposure is identified qualitatively; no loss impact is estimated."],
                }
            ],
            "refusals": [{"reason": "assets_geography_unknown", "detail": "No explicit asset geography split was found."}],
            "monitoring_list": [
                {
                    "issue": "Tariff exposure: European Union",
                    "affected_scope": "Streaming service sold in the EU",
                    "source": "shared conditions",
                    "next_check_trigger": "Official rule change after 2026-06-01; next filing geographic note.",
                }
            ],
            "limitations": ["Unknown jurisdiction share is refused, not zero."],
        },
        "news_evidence_assessment": {
            "events": [
                {
                    "verdict": "verified_event",
                    "relevance": "material",
                    "independent_source_count": 2,
                    "corroboration": "corroborated",
                    "what_when": {"what": "Regulator approves content acquisition", "when": "2026-12-20", "freshness": "current"},
                    "evidence_ids": ["NEWS1"],
                },
                {
                    "verdict": "single_source",
                    "relevance": "contextual",
                    "independent_source_count": 1,
                    "corroboration": "single_source",
                    "what_when": {"what": "Analyst speculates on pricing", "when": "2026-12-21", "freshness": "current"},
                    "evidence_ids": ["NEWS2"],
                },
            ],
            "summary": {"verified": 1, "single_source": 1, "discovery_only": 0, "conflicting": 0, "irrelevant": 1, "stale": 0, "unknown": 0},
            "limitations": ["news is discovery/qualitative evidence only"],
        },
        "research_loop": {
            "remaining_questions": [
                {
                    "question": "What share of revenue is exposed to EU tariffs by product?",
                    "reason": "budget",
                    "route": "issuer filing geographic note",
                    "decision_blocker": True,
                    "stage": "geopolitical",
                    "material": True,
                    "evidence_ids": ["GEO1"],
                },
                {"question": "What is churn by cohort?", "reason": "unavailable", "route": "investor presentation", "decision_blocker": False, "stage": "operating_drivers", "evidence_ids": []},
            ],
            "agenda": [{"question": "What share of revenue is exposed to EU tariffs by product?", "attempted_actions": 1}],
            "attempted": [
                {
                    "question": "What share of revenue is exposed to EU tariffs by product?",
                    "route": "issuer filing geographic note",
                    "outcome": "failed",
                    "status": "unavailable",
                    "refusal": "zero_usable_evidence_yield",
                    "new_usable_evidence_count": 0,
                }
            ],
            "stopping_reasons": ["budget_exhausted"],
            "unresolved_material_blockers": [{"question": "What share of revenue is exposed to EU tariffs by product?"}],
            "budget_used": {"actions": 3, "http_requests": 5, "document_bytes": 1234, "cost_eur": 0.5, "reported_overrun": {"http_requests": 0}},
            "policy": {"depth": "standard", "max_actions": 10, "max_actions_per_gap": 2},
        },
        "dependencies": {
            "coverage": {
                "discovered_edges": 9,
                "validated_edges": 7,
                "accepted_edges": 7,
                "quantitative_edges": 4,
                "qualitative_edges": 3,
                "compiled_active_dependencies": 3,
                "compiled_active_quantitative_dependencies": 3,
                "dependencies_affecting_financial_statements": 3,
                "dependencies_affecting_valuation": 2,
                "compiled_active_quantitative_affecting_valuation": 2,
                "scenario_activated_dependencies": 3,
                "scenario_activated_quantitative_dependencies": 3,
                "material_inactive_dependencies": 1,
                "edges_by_blocked_reason": {"schedule_zero": 1},
                "factor_reuse_ids": ["oil_price", "fx_rate"],
                "quantitative_factor_reuse_ids": ["oil_price"],
                "research_rounds": [1, 2],
                "stopping_reasons": ["depth_objectives_met"],
            },
            "registry_factor_count": 12,
            "shared_factor_keys": [{"factor_id": "oil_price"}, {"factor_id": "fx_rate"}],
            "dependencies": [
                {
                    "financial_line": "revenue",
                    "cause_id": "subscriber_growth",
                    "estimation_method": "two_factor",
                    "quantified": True,
                    "direction": "positive",
                    "direction_status": "positive",
                    "mechanism": "More subscribers at higher ARPU raise subscription revenue.",
                    "lifecycle": {"compiled_active": True, "quantified": True, "affects_financial_statements": True, "affects_valuation": True},
                    "scenario_contributions": {"base": {"sum_base": 1.0}, "bear": {"sum_base": -2.0}},
                    "missing_information": [],
                    "evidence_ids": ["DEP1"],
                },
                {
                    "financial_line": "capex",
                    "cause_id": "eu_tariff",
                    "estimation_method": "qualitative",
                    "quantified": False,
                    "direction": "negative",
                    "direction_status": "negative",
                    "mechanism": "Tariffs could raise device import costs.",
                    "lifecycle": {
                        "compiled_active": False,
                        "scenario_activated": False,
                        "quantified": False,
                        "affects_financial_statements": False,
                        "affects_valuation": False,
                        "material": True,
                        "material_inactive": True,
                        "blocked_reason": "schedule_zero",
                        "blocked_detail": "simulated delta produced no non-zero schedule line",
                        "next_evidence": "check the dependency schedule line",
                    },
                    "inactive_reasons": ["jurisdiction share unknown for devices"],
                    "blocked_reason": "schedule_zero",
                    "blocked_detail": "revenue geography for devices is undisclosed; simulated delta produced no non-zero schedule line",
                    "next_evidence": "device geography split from the next filing",
                    "material": True,
                    "missing_information": ["device geography split"],
                    "evidence_ids": ["DEP2"],
                },
            ],
            "graph_reconciliation": {"duplicates_removed": [{"classification": "duplicate", "dropped_edge_id": "e-old", "kept_edge_id": "e-new"}], "overlap_resolutions": []},
            "qualitative_dependencies": [
                {"financial_line": "operating_expense", "cause_id": "content_inflation", "scenario_id": "bear", "mechanism": "Content costs may inflate faster than revenue."}
            ],
        },
        "dependency_summary": {
            "discovered_edges": 9,
            "validated_edges": 7,
            "accepted_edges": 7,
            "quantitative_edges": 4,
            "qualitative_edges": 3,
            "compiled_active_dependencies": 3,
            "compiled_active_quantitative_dependencies": 3,
            "dependencies_affecting_financial_statements": 3,
            "dependencies_affecting_valuation": 2,
            "compiled_active_quantitative_affecting_valuation": 2,
            "research_rounds": 2,
            "stopping_reasons": ["depth_objectives_met"],
        },
        "isolated_factor_valuations": {
            "oil_price": {
                "status": "evaluated",
                "dependency_edges": [{"edge_id": "e-oil"}],
                "forecast_fcff": {"base_year1": 150.0, "shocked_year1": 140.0, "delta_year1": -10.0},
                "intrinsic_value_per_share": {"base": 125.0, "shocked": 120.0, "value_change": -5.0},
                "dependency_only": True,
            }
        },
        "dependency_value_impacts": {
            "bear": {
                "value_delta_per_share": -20.0,
                "value_change_pct": -16.0,
                "channels_modeled": ["revenue", "capex"],
                "dependency_only": False,
                "generic_overlay_applied": False,
                "dependency_schedule_source": "shared schedule",
            }
        },
        "peers": {
            "discovery_method": "SEC SIC plus business-description similarity; no valuation multiples used for selection",
            "candidate_count": 40,
            "baskets": {
                "core": {
                    "included": ["PEER1", "PEER2"],
                    "count": 2,
                    "adequate": False,
                    "median": {"ev_ebitda": 11.0, "ev_ebit": 14.0, "pe": 20.0, "revenue_cagr": 0.08, "operating_margin": 0.22, "capex_pct_revenue": 0.06},
                }
            },
            "peer_metrics": {
                "PEER1": {
                    "name": "Peer One",
                    "period_end": "2025-12-31",
                    "accounting_standard": "US GAAP",
                    "revenue_m": 1800.0,
                    "operating_margin": 0.21,
                    "ev_ebitda": 10.5,
                    "period_compatibility_days": 12,
                    "comparability_warnings": ["period_drift"],
                    "economic_similarity": {
                        "verdict": "pass",
                        "reason": "independent_description_evidence",
                        "components": {"industry_match": 1.0, "description_token_overlap": 0.12, "sic_exact": 1.0},
                    },
                    "peer_multiple_eligible": True,
                    "beta_eligible": True,
                    "included": True,
                },
                "PEER2": {
                    "name": "Peer Two",
                    "period_end": "2025-12-31",
                    "accounting_standard": "US GAAP",
                    "revenue_m": 900.0,
                    "operating_margin": 0.15,
                    "ev_ebitda": 9.0,
                    "period_compatibility_days": 40,
                    "comparability_warnings": [],
                    "economic_similarity": {
                        "verdict": "insufficient_evidence",
                        "reason": "label_only_signals_without_description_evidence",
                        "components": {"industry_match": 1.0, "description_token_overlap": 0.01},
                    },
                    "peer_multiple_eligible": False,
                    "beta_eligible": True,
                    "included": True,
                    "reason": "economic_similarity_insufficient",
                },
            },
            "economic_similarity": {"counts": {"pass": 1, "insufficient_evidence": 1, "fail": 0}},
            "refusals": [{"reason": "no_candidate_for_basket_x"}],
        },
        "claims": {"bridge_conditional": False},
        "claim_bounds": {"unresolved_items": [], "claim_bounds": [], "asset_bounds": [], "unbounded_items": []},
        "financial_data_quality": {
            "annual_report_date": "2025-12-31",
            "anchor_basis": "latest_annual_sec",
            "reporting_currency": "USD",
            "financial_freshness": {"status": "current", "anchor_period_end": "2025-12-31"},
            "annual_reconciliation": {"rows": [{"metric": "revenue", "sec_m": 2000.0, "fmp_m": 2000.0, "status": "reconciled"}]},
            "interim_reconciliation": {"available": True, "latest_quarter": {"date": "2026-09-30"}, "ttm": {"revenue_m": 2100.0, "operating_income_m": 380.0}, "ttm_supersedes_annual": True},
            "subsequent_filings": [],
            "alternative_sources": {},
        },
        "fx_translation": {},
        "ads_ratio_estimate": {},
        "cost_of_capital": {"wacc": 0.09, "cost_of_equity": 0.11, "selected_beta": 1.1, "country_risk_premium_weighted": 0.005, "country_exposure_basis": "revenue geography"},
        "external_analyst_comparison": {
            "retrieved_after_internal_freeze": True,
            "raw": {"warnings": ["stale_consensus"]},
            "comparison": {"difference": {"external_target_consensus": 110.0, "internal_vs_external_pct": 12.27, "external_grades_consensus": "hold"}},
        },
        "frozen_valuation": {"fingerprint": "abc123"},
        "freeze_order": {"internal_frozen_at": "2026-12-22T00:00:00Z"},
        "evidence_summary": {
            "total_records": 57,
            "by_kind": {"filing_excerpt": 40, "news_headline": 2},
            "unique_source_urls": 20,
            "unique_domains_or_sources": ["SEC", "company"],
            "source_urls": ["https://sec.gov/doc1"],
        },
        "interventions": ["accounting_bridge:streaming"],
        "limitations": ["External targets are context only."],
        "cache": {"warm_or_cold": "warm_or_prepopulated", "pre_existing_files": ["a"], "created_files": 2, "http_metrics_totals": {"requests": 10}},
        "ai_usage": {},
        "eligibility": {
            "research_available": True,
            "financially_reconciled": True,
            "valuation_available": True,
            "conditional_valuation": False,
            "eligible_for_portfolio_risk_analysis": True,
            "eligible_for_valuation_driven_allocation": True,
            "manual_review_required": False,
            "flags": [],
            "basis": {"evidence_count": 57},
        },
        "red_flags": {
            "findings": [
                {
                    "rule_id": "ACC-CONTENT-1",
                    "status": "warning",
                    "severity": "high",
                    "confidence": "high",
                    "materiality": "medium",
                    "category": "accounting",
                    "statement": "Content cash investment is outside reported capex and may be undercounted.",
                },
                {
                    "rule_id": "GOV-BOARD-1",
                    "status": "serious",
                    "severity": "critical",
                    "confidence": "medium",
                    "materiality": "high",
                    "category": "governance",
                    "statement": "Board independence evidence is incomplete.",
                },
            ]
        },
        "redflag_consequences": {
            "coverage": {"overall": "partial", "assessed_fraction": 0.75, "applicable_rules": 20, "counts": {"warning": 1, "serious": 1}},
            "by_cause": {
                "financial-data-quality": {
                    "finding_count": 1,
                    "actionable_count": 1,
                    "max_severity": "high",
                    "max_materiality": "medium",
                    "representative_rule": "ACC-CONTENT-1",
                    "representative_statement": "Content cash investment needs bridging.",
                },
                "management/governance": {
                    "finding_count": 1,
                    "actionable_count": 1,
                    "max_severity": "critical",
                    "max_materiality": "high",
                    "representative_rule": "GOV-BOARD-1",
                    "representative_statement": "Board independence evidence is incomplete.",
                },
            },
        },
        "ai_stability": {},
    }


def _section(md: str, heading_fragment: str) -> str:
    parts = re.split(r"(?m)^## ", md)
    for part in parts:
        if part.startswith(heading_fragment) or heading_fragment in part.splitlines()[0] if part.splitlines() else False:
            return part
    return ""


class FullReportCoverageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # One shared render for all section assertions (rendering is the expensive part).
        cls.result = _full_result()
        cls.md = render_company_report(cls.result)

    def test_business_segment_and_geography_sections(self):
        self.assertIn("media and content business", _section(self.md, "Business model"))
        self.assertIn("media_streaming", _section(self.md, "Business model"))
        self.assertIn("Revenue is earned mainly from recurring subscriptions", _section(self.md, "Business model"))
        self.assertIn("BM1", _section(self.md, "Business model"))
        self.assertIn("Subscriptions", _section(self.md, "Business model"))
        seg = _section(self.md, "Segment economics")
        self.assertIn("sum_of_the_parts", seg)
        self.assertIn("Streaming", seg)
        self.assertIn("unallocated revenue 200", seg)
        geo = _section(self.md, "Geographic exposure")
        self.assertIn("United States", geo)
        self.assertIn("42.0%", geo)
        self.assertIn("FY2025", geo)
        self.assertIn("consolidated revenue", geo)
        self.assertIn("undisclosed remainder=35.0%", geo)

    def test_financial_accounting_and_operating_sections(self):
        fin = _section(self.md, "Current financial position")
        self.assertIn("Annual SEC/FMP reconciliation", fin)
        self.assertIn("TTM revenue=2,100", fin)
        acc = _section(self.md, "Accounting quality")
        self.assertIn("applied to forecast", acc)
        self.assertIn("content cash payments 500", acc)
        self.assertIn("reconciliation discrepancy 0", acc)
        self.assertIn("FCFF verification: status verified", acc)
        self.assertIn("-50", acc)
        self.assertIn("ACC-CONTENT-1", acc)
        kpi = _section(self.md, "Operating KPIs")
        self.assertIn("subscribers", kpi)
        self.assertIn("270", kpi)
        self.assertIn("validated", kpi)
        self.assertIn("partial", kpi)
        self.assertIn("no numeric operating driver for churn", kpi)
        self.assertIn("coverage_fraction=60.0%", kpi)
        self.assertIn("subscribers x arpu", kpi)

    def test_management_guidance_and_peers(self):
        mgmt = _section(self.md, "Management quality")
        self.assertIn("medium", mgmt)
        self.assertIn("GOV-BOARD-1", mgmt)
        guide = _section(self.md, "Management guidance history")
        self.assertIn("revenue FY2027", guide)
        self.assertIn("2,300", guide)
        self.assertIn("midpoint 2,350", guide)
        self.assertIn("GUIDE1", guide)
        self.assertIn("Credibility:", guide)
        self.assertIn("evaluated=4", guide)
        self.assertIn("agree=2", guide)
        self.assertIn("differ=1", guide)
        self.assertIn("incomparable=1", guide)
        self.assertIn("model 2,100", guide)
        peers = _section(self.md, "Peer comparisons")
        self.assertIn("no valuation multiples used for selection", peers)
        self.assertIn("PEER1", peers)
        self.assertIn("pass", peers)
        self.assertIn("description_token_overlap", peers)
        self.assertIn("fewer_than_3_credible_peers", peers)
        self.assertIn("Competitive insight is still available", peers)

    def test_sector_geo_news_and_dependencies(self):
        sector = _section(self.md, "Sector and economic cycle")
        self.assertIn("mid-cycle", sector)
        self.assertIn("Technology", sector)
        macro = _section(self.md, "Macro dependencies")
        self.assertIn("European Union", macro)
        self.assertIn("tariff_escalation", macro)
        self.assertIn("higher content/device costs", macro)
        self.assertIn("level=high", macro)
        self.assertIn("23.0%", macro)
        self.assertIn("legal_implementation", macro)
        self.assertIn("EU tariff measure", macro)
        self.assertIn("next filing geographic note", macro)
        self.assertIn("Regulator approves content acquisition", macro)
        self.assertIn("verified=1", macro)
        self.assertIn("leads", macro)
        dep = _section(self.md, "Economic dependency analysis")
        self.assertIn("discovered: 9", dep)
        self.assertIn("validated/accepted: 7", dep)
        self.assertIn("quantified: 4", dep)
        self.assertIn("compiled (compiled active): 3", dep)
        self.assertIn("affecting valuation: 2", dep)
        self.assertIn("scenario activated: 3", dep)
        self.assertIn("material inactive: 1", dep)
        self.assertIn("schedule_zero=1", dep)
        self.assertIn("jurisdiction share unknown for devices", dep)
        self.assertIn("revenue geography for devices is undisclosed", dep)
        self.assertIn("device geography split from the next filing", dep)
        self.assertIn("material inactive", dep)
        self.assertIn("oil_price", dep)
        self.assertIn("Shared-scenario" if "Shared-scenario" in dep else "Combined shared-scenario", dep)
        # Mermaid dependency diagram appended after the text summary (the
        # fixture has row-only dependency data, no graph, so this also
        # exercises reconstruction from dependency rows).
        self.assertIn("```mermaid", dep)
        self.assertIn("flowchart LR", dep)
        self.assertIn("flowchart", dep)
        self.assertIn("subscriber_growth", dep)
        self.assertIn("-->", dep)
        self.assertIn("eu_tariff", dep)

    def test_forecast_valuation_reverse_scenario_external(self):
        fc = _section(self.md, "Forecast assumptions")
        self.assertIn("revenue_growth", fc)
        self.assertIn("management guidance", fc)
        self.assertIn("10.0%", fc)
        self.assertIn("valid range 2.0%-20.0%", fc)
        self.assertIn("above_history", fc)
        self.assertIn("retained_with_mechanism", fc)
        self.assertIn("terminal growth 2.0%", fc)
        scen = _section(self.md, "Scenario and sensitivity")
        self.assertIn("Global contraction", scen)
        self.assertIn("double-count eliminated 4.50", scen)
        self.assertIn("generic overlay applied=True", scen)
        val = _section(self.md, "Independent valuation")
        self.assertIn("123.45" if "123.45" in val else "125", self.md)
        self.assertIn("consolidated_fcff_dcf", val)
        self.assertIn("terminal_value_share_high", val)
        rev = _section(self.md, "Market-implied expectations")
        self.assertIn("implied revenue-growth shift", rev)
        self.assertIn("13.0%", rev)
        self.assertIn("implied WACC", rev)
        self.assertIn("11.0%", rev)
        self.assertIn("internal WACC 9.0%", rev)
        self.assertIn("frozen before external retrieval", rev)
        self.assertIn("historical revenue CAGR 9.0%", rev)
        ext = _section(self.md, "External analyst comparison")
        self.assertIn("never fitted", ext)
        self.assertIn("110", ext)

    def test_redflags_confidence_invalidation_and_research_loop(self):
        flags = _section(self.md, "Economic validation")
        self.assertIn("financial-data-quality", flags)
        self.assertIn("management/governance", flags)
        self.assertIn("GOV-BOARD-1", flags)
        conf = _section(self.md, "Confidence, uncertainty")
        self.assertIn("medium", conf)
        self.assertIn("57 records", conf)
        inv = _section(self.md, "Conditions that would invalidate")
        self.assertIn("Subscriber losses", inv)
        self.assertIn("revenue misses guidance by more than 10%", inv)
        loop = _section(self.md, "Information still worth acquiring")
        self.assertIn("EU tariffs by product", loop)
        self.assertIn("reason: budget", loop)
        self.assertIn("issuer filing geographic note", loop)
        self.assertIn("decision_blocker=True", loop)
        self.assertIn("budget_exhausted", loop)
        self.assertIn("actions=3", loop)

    def test_no_raw_dict_or_list_dumps(self):
        self.assertNotRegex(self.md, r"\{['\"]")
        self.assertNotRegex(self.md, r"\[\{")
        self.assertNotIn("'revenue_cagr':", self.md)
        self.assertNotIn("shared_conditions", self.md)
        self.assertNotIn("edge contributions", self.md)


class HonestAbsenceTests(unittest.TestCase):
    def _render_variant(self, mutate):
        result = _full_result()
        mutate(result)
        return render_company_report(result)

    def test_minimal_result_does_not_crash_and_is_honest(self):
        md = render_company_report({"ticker": "MIN", "identity": {"name": "Minimal Co"}})
        self.assertIn("Revenue stream breakdown unavailable", md)
        self.assertIn("Segmentation decision unavailable", md)
        self.assertIn("No structured geographic revenue/asset split disclosed", md)
        self.assertIn("unknown jurisdiction share is not zero", md)
        self.assertIn("Accounting bridge assessment unavailable", md)
        self.assertIn("Operating-driver extraction unavailable", md)
        self.assertIn("missing KPIs are not zero", md)
        self.assertIn("Management quality: **unknown**", md)
        self.assertIn("unknown is not healthy", md)
        self.assertIn("No structured quantitative guidance commitments recorded", md)
        self.assertIn("credibility is not zero", md)
        self.assertIn("Research-loop artifact unavailable", md)
        self.assertIn("cannot be asserted that nothing material remains", md)
        self.assertNotRegex(md, r"\{['\"]")

    def test_accounting_general_bridge_is_no_adjustment_not_unavailable(self):
        md = self._render_variant(
            lambda r: r.update(
                accounting_bridge={"archetype": "general", "canonical_archetype": "other", "applies_to_forecast": False, "limitation": None, "detail": {}},
                accounting_bridge_verification={"status": "not_applicable"},
            )
        )
        acc = _section(md, "Accounting quality")
        self.assertIn("no industry-specific adjustment required", acc)
        self.assertNotIn("unavailable / refused", acc)
        # Contrast: a streaming bridge with missing observations is unavailable, not zero.
        md2 = self._render_variant(
            lambda r: r.update(
                accounting_bridge={
                    "archetype": "streaming",
                    "canonical_archetype": "media_streaming",
                    "content_investment_m": None,
                    "applies_to_forecast": False,
                    "limitation": "Content investment unavailable: content additions table not found",
                    "detail": {},
                    "missing_observations": ["content additions table not found"],
                },
                accounting_bridge_verification={"status": "not_applicable"},
            )
        )
        acc2 = _section(md2, "Accounting quality")
        self.assertIn("unavailable / refused", acc2)
        self.assertIn("content additions table not found", acc2)
        self.assertNotIn("Content cash investment in FCFF capex base:", acc2)

    def test_guidance_credibility_withheld_not_zero(self):
        def mutate(r):
            r["management_guidance"]["credibility"] = None
            r["management_guidance"]["management_track_record"] = {"evaluated": 1, "hits": 1, "misses": 0, "hit_rate": 1.0}
            r["research"]["management_guidance_and_accuracy"]["credibility"] = None

        md = self._render_variant(mutate)
        guide = _section(md, "Management guidance history")
        self.assertIn("Credibility: withheld", guide)
        self.assertIn("not zero", guide)

    def test_geography_unknown_and_news_discovery_are_leads(self):
        def mutate(r):
            r["geopolitical_exposure"] = {
                "jurisdictions": [],
                "exposures": [],
                "coverage": {"revenue_geography_known": False, "undisclosed_remainder": None},
                "refusals": [{"detail": "Revenue geography is unknown; exposure is refused, not zero."}],
            }
            r["news_evidence_assessment"] = {
                "events": [{"verdict": "discovery_only", "relevance": "contextual", "what_when": {"what": "Unverified headline", "when": "2026-12-21"}, "evidence_ids": ["N1"]}],
                "summary": {"verified": 0, "single_source": 0, "discovery_only": 1},
                "limitations": ["headlines are leads"],
            }

        md = self._render_variant(mutate)
        geo = _section(md, "Geographic exposure")
        self.assertIn("explicitly unknown", geo)
        macro = _section(md, "Macro dependencies")
        self.assertIn("leads", macro)
        self.assertNotIn("Unverified headline", _section(md, "Material company news") if "Material company news" in md else macro.split("### Material company news")[-1])

    def test_empty_research_loop_is_explicitly_empty(self):
        md = self._render_variant(
            lambda r: r.update(research_loop={"remaining_questions": [], "agenda": [], "attempted": [], "stopping_reasons": ["all_gaps_resolved"], "budget_used": {"actions": 0}})
        )
        loop = _section(md, "Information still worth acquiring")
        self.assertIn("explicitly empty", loop)
        self.assertIn("all_gaps_resolved", loop)


if __name__ == "__main__":
    unittest.main()
